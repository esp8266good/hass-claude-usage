"""Rate-limit recovery against a real Home Assistant coordinator.

Needs Home Assistant and pytest-homeassistant-custom-component, so it runs in
its own Python 3.14 venv, not with the stub-based tests:

    uv venv -p 3.14 /tmp/hacoord/.venv
    uv pip install -p /tmp/hacoord/.venv/bin/python pytest-homeassistant-custom-component
    /tmp/hacoord/.venv/bin/python -m pytest tests/ha -o asyncio_mode=auto \
        --rootdir=tests/ha -o pythonpath=.
"""

from __future__ import annotations

import time
from datetime import timedelta

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hass_claude_usage.const import (
    CONF_ACCESS_TOKEN,
    CONF_EXPIRES_AT,
    CONF_RATE_LIMITED_UNTIL,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    USAGE_API_URL,
)

PROFILE_API_URL = "https://api.anthropic.com/api/oauth/profile"

USAGE = {"five_hour": {"utilization": 10.0, "resets_at": "2030-01-01T00:00:00+00:00"}}
SESSION = "sensor.claude_usage_session_usage"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _entry(**data) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=2,
        unique_id="acct",
        data={
            CONF_ACCESS_TOKEN: "token",
            CONF_REFRESH_TOKEN: "refresh",
            CONF_EXPIRES_AT: time.time() + 365 * 86400,
            **data,
        },
    )


async def _advance(hass, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _usage_calls(aioclient_mock) -> int:
    return sum(1 for call in aioclient_mock.mock_calls if str(call[1]) == USAGE_API_URL)


def _respond(aioclient_mock, status: int, headers: dict | None = None) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(PROFILE_API_URL, json={})
    aioclient_mock.get(USAGE_API_URL, status=status, json=USAGE, headers=headers)


async def test_resumes_by_itself_after_cooldown(hass, aioclient_mock, freezer):
    """A 429 pauses polling; once Retry-After passes, polling resumes unaided."""
    _respond(aioclient_mock, 200)
    entry = _entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SESSION).state == "10.0"

    _respond(aioclient_mock, 429, {"Retry-After": "7200"})
    await _advance(hass, freezer, 3600)
    assert _usage_calls(aioclient_mock) == 1
    assert hass.states.get(SESSION).state == "unavailable"

    # Inside the cooldown nothing is sent, however long we wait in steps.
    _respond(aioclient_mock, 200)
    for _ in range(6):
        await _advance(hass, freezer, 1000)
    assert _usage_calls(aioclient_mock) == 0

    await _advance(hass, freezer, 1300)
    assert _usage_calls(aioclient_mock) == 1
    assert hass.states.get(SESSION).state == "10.0"
    assert CONF_RATE_LIMITED_UNTIL not in entry.data


async def test_starts_during_saved_cooldown_and_resumes(hass, aioclient_mock, freezer):
    """A restart inside a saved cooldown loads the entry and waits it out."""
    _respond(aioclient_mock, 200)
    entry = _entry(**{CONF_RATE_LIMITED_UNTIL: time.time() + 1800})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state.value == "loaded"
    assert _usage_calls(aioclient_mock) == 0
    assert hass.states.get(SESSION).state == "unavailable"

    await _advance(hass, freezer, 1801)
    assert _usage_calls(aioclient_mock) == 1
    assert hass.states.get(SESSION).state == "10.0"


async def test_refresh_button_tries_now_during_cooldown(hass, aioclient_mock, freezer):
    """Pressing Refresh during a cooldown sends one request right away."""
    _respond(aioclient_mock, 200)
    entry = _entry(**{CONF_RATE_LIMITED_UNTIL: time.time() + 86400})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.claude_usage_refresh_usage"}, blocking=True
    )
    await _advance(hass, freezer, 15)  # past the request debouncer
    assert _usage_calls(aioclient_mock) == 1
    assert hass.states.get(SESSION).state == "10.0"
    assert CONF_RATE_LIMITED_UNTIL not in entry.data


async def test_refresh_into_another_429_restarts_cooldown(hass, aioclient_mock, freezer):
    """A Refresh press that is refused again waits out the new cooldown."""
    _respond(aioclient_mock, 429, {"Retry-After": "3600"})
    entry = _entry(**{CONF_RATE_LIMITED_UNTIL: time.time() + 600})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.claude_usage_refresh_usage"}, blocking=True
    )
    await _advance(hass, freezer, 15)
    assert _usage_calls(aioclient_mock) == 1

    # The old 600 s cooldown end passes without a request.
    _respond(aioclient_mock, 200)
    await _advance(hass, freezer, 1200)
    assert _usage_calls(aioclient_mock) == 0

    await _advance(hass, freezer, 2400)
    assert _usage_calls(aioclient_mock) == 1
    assert hass.states.get(SESSION).state == "10.0"


async def test_removes_old_clear_backoff_button(hass, aioclient_mock):
    """The retired Clear Rate Limit Backoff entity leaves the registry."""
    _respond(aioclient_mock, 200)
    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN, f"{entry.entry_id}_clear_rate_limit_backoff", config_entry=entry
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not registry.async_get_entity_id(
        "button", DOMAIN, f"{entry.entry_id}_clear_rate_limit_backoff"
    )
    assert hass.states.get("button.claude_usage_refresh_usage")
