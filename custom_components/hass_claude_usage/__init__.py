"""Claude Usage integration for Home Assistant."""

from __future__ import annotations

import logging
import math
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import slugify

from .adaptive_polling import (
    MANUAL_INTERVALS,
    NORMAL_INTERVAL,
    PollingProfile,
    choose_polling_profile,
    rate_limit_interval,
)
from .const import (
    API_BETA_HEADER,
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_ID,
    CONF_ADAPTIVE_POLLING,
    CONF_EXPIRES_AT,
    CONF_POLLING_MODE,
    CONF_RATE_LIMITED_UNTIL,
    CONF_REFRESH_TOKEN,
    CONF_UPDATE_INTERVAL,
    DEFAULT_ADAPTIVE_POLLING,
    DEFAULT_POLLING_MODE,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    OAUTH_CLIENT_ID,
    OAUTH_TOKEN_URL,
    PROFILE_API_URL,
    USAGE_API_URL,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BUTTON, Platform.SELECT]

type ClaudeUsageConfigEntry = ConfigEntry[ClaudeUsageCoordinator]


async def async_migrate_entry(hass: HomeAssistant, entry: ClaudeUsageConfigEntry) -> bool:
    """Migrate an old config entry to the current version.

    v1 entries were keyed by the static DOMAIN string (and, on installs created
    after multi-account support landed, by email). v2 keys each entry by a
    stable per-account identifier so the duplicate-account check works for
    installs that predate multi-account support, without requiring a reauth.

    Migration approach contributed by @thematrixdev in #9.
    """
    if entry.version > 1:
        return True

    _LOGGER.debug("Migrating Claude Usage config entry %s from v1 to v2", entry.entry_id)
    account_id = await _resolve_account_id(hass, entry)
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_ACCOUNT_ID: account_id},
        unique_id=account_id,
        version=2,
    )
    _LOGGER.info("Migrated Claude Usage config entry to v2 (account_id=%s)", account_id)
    return True


async def _resolve_account_id(hass: HomeAssistant, entry: ClaudeUsageConfigEntry) -> str:
    """Resolve a stable account id during migration.

    Tries the stored access token, refreshing once on a 401. Falls back to the
    entry_id as a sentinel when the account cannot be identified; a later reauth
    replaces the sentinel with the real account id.
    """
    session = aiohttp_client.async_get_clientsession(hass)
    access_token = entry.data.get(CONF_ACCESS_TOKEN)

    for attempt in ("current", "refreshed"):
        if not access_token:
            break
        try:
            resp = await session.get(
                PROFILE_API_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "anthropic-beta": API_BETA_HEADER,
                },
                timeout=aiohttp.ClientTimeout(total=15),
            )
            if resp.ok:
                account = (await resp.json()).get("account") or {}
                account_id = account.get("uuid") or account.get("id") or account.get("email")
                if account_id:
                    return account_id
                break
            # An expired token returns 401 — refresh once and retry.
            if resp.status == 401 and attempt == "current":
                access_token = await _refresh_token_for_migration(hass, session, entry)
                continue
            break
        except aiohttp.ClientError:
            _LOGGER.warning("Profile fetch failed during migration (attempt=%s)", attempt)
            break

    _LOGGER.warning(
        "Migration could not identify the account; using entry_id as a placeholder. "
        "Re-authenticate the entry to assign its real account id."
    )
    return entry.entry_id


async def _refresh_token_for_migration(
    hass: HomeAssistant,
    session: aiohttp.ClientSession,
    entry: ClaudeUsageConfigEntry,
) -> str | None:
    """Refresh the access token during migration; persist and return it, or None."""
    refresh_token = entry.data.get(CONF_REFRESH_TOKEN)
    if not refresh_token:
        return None
    try:
        resp = await session.post(
            OAUTH_TOKEN_URL,
            json={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": OAUTH_CLIENT_ID,
            },
            timeout=aiohttp.ClientTimeout(total=15),
        )
        if not resp.ok:
            return None
        token_data = await resp.json()
    except aiohttp.ClientError:
        _LOGGER.warning("Token refresh failed during migration")
        return None

    new_token = token_data.get("access_token")
    if not new_token:
        return None
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_ACCESS_TOKEN: new_token,
            CONF_REFRESH_TOKEN: token_data.get("refresh_token", refresh_token),
            CONF_EXPIRES_AT: time.time() + token_data.get("expires_in", 3600),
        },
    )
    return new_token


async def async_setup_entry(hass: HomeAssistant, entry: ClaudeUsageConfigEntry) -> bool:
    """Set up Claude Usage from a config entry."""
    coordinator = ClaudeUsageCoordinator(hass, entry)
    if coordinator.rate_limit_remaining() > 0:
        # Load anyway so the entities and the Refresh button exist; the first
        # scheduled poll lands when the saved cooldown ends.
        coordinator.last_update_success = False
        coordinator.update_interval = timedelta(seconds=coordinator.rate_limit_remaining())
    else:
        await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ClaudeUsageConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_shutdown()
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ClaudeUsageConfigEntry) -> None:
    """Re-apply the polling interval after a config entry update."""
    coordinator: ClaudeUsageCoordinator = entry.runtime_data
    coordinator.set_manual_polling_mode(entry.options.get(CONF_POLLING_MODE, DEFAULT_POLLING_MODE))


class ClaudeUsageCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to fetch Claude usage data."""

    config_entry: ClaudeUsageConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ClaudeUsageConfigEntry) -> None:
        """Initialize the coordinator."""
        if entry.options.get(CONF_ADAPTIVE_POLLING, DEFAULT_ADAPTIVE_POLLING):
            interval = NORMAL_INTERVAL
        else:
            interval = entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
            config_entry=entry,
            always_update=False,
        )
        self._previous_usage_data: dict[str, Any] | None = None
        self._idle_streak = 0
        self._polling_profile: PollingProfile | None = None
        self._urgent_poll_count = 0
        self._rate_limited_until = entry.data.get(CONF_RATE_LIMITED_UNTIL, 0.0)
        self._bypass_cooldown = False
        self._manual_polling_mode = entry.options.get(CONF_POLLING_MODE, DEFAULT_POLLING_MODE)

    @property
    def manual_polling_mode(self) -> str:
        """Return the selected manual polling override."""
        return self._manual_polling_mode

    def set_manual_polling_mode(self, mode: str) -> None:
        """Apply a persisted manual polling override without fetching data."""
        if mode != DEFAULT_POLLING_MODE and mode not in MANUAL_INTERVALS:
            mode = DEFAULT_POLLING_MODE
        self._manual_polling_mode = mode
        self._apply_polling_interval()

    def _apply_polling_interval(self) -> None:
        """Set the coordinator interval from the current mode and cooldown.

        An active rate-limit cooldown outranks every mode. Recording a 429
        writes the config entry, which fires the update listener; without this
        guard the listener would reset the interval back to the normal one and
        spend a wake-up that can only be refused.
        """
        cooldown_remaining = self.rate_limit_remaining()
        if cooldown_remaining > 0:
            self.update_interval = timedelta(seconds=cooldown_remaining)
        elif self._manual_polling_mode in MANUAL_INTERVALS:
            self.update_interval = timedelta(seconds=MANUAL_INTERVALS[self._manual_polling_mode])
        elif self.config_entry.options.get(CONF_ADAPTIVE_POLLING, DEFAULT_ADAPTIVE_POLLING):
            self.update_interval = timedelta(seconds=NORMAL_INTERVAL)
        else:
            interval = self.config_entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
            self.update_interval = timedelta(seconds=interval)

    def rate_limit_remaining(self) -> int:
        """Return the seconds left in the rate-limit cooldown, 0 if none."""
        return max(0, math.ceil(self._rate_limited_until - time.time()))

    async def async_refresh_now(self) -> None:
        """Poll now on the user's request, even inside a cooldown.

        A 429 here just starts a new cooldown. The debouncer still drops
        presses that come faster than its cooldown.
        """
        self._bypass_cooldown = True
        await self.async_request_refresh()

    def _end_rate_limit(self) -> None:
        """Forget a cooldown once a request has succeeded."""
        if CONF_RATE_LIMITED_UNTIL not in self.config_entry.data:
            return
        self._rate_limited_until = 0.0
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={
                key: value
                for key, value in self.config_entry.data.items()
                if key != CONF_RATE_LIMITED_UNTIL
            },
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch usage data from the API."""
        # Check the cooldown before refreshing the token: there is no reason to
        # touch the token endpoint for a poll that will not be sent.
        bypass, self._bypass_cooldown = self._bypass_cooldown, False
        rate_limit_remaining = self.rate_limit_remaining()
        if rate_limit_remaining > 0 and not bypass:
            self.update_interval = timedelta(seconds=rate_limit_remaining)
            raise UpdateFailed(
                f"Usage API rate-limit cooldown has {rate_limit_remaining} seconds remaining"
            )

        await self._ensure_valid_token()

        access_token = self.config_entry.data[CONF_ACCESS_TOKEN]
        headers = {
            "Authorization": f"Bearer {access_token}",
            "anthropic-beta": API_BETA_HEADER,
        }

        try:
            session = aiohttp_client.async_get_clientsession(self.hass)
            resp = await session.get(
                USAGE_API_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=15)
            )
            if resp.status == 401:
                raise ConfigEntryAuthFailed("Authentication failed - token may be invalid")
            if resp.status == 429:
                interval = rate_limit_interval(resp.headers.get("Retry-After"))
                self._rate_limited_until = time.time() + interval
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data={
                        **self.config_entry.data,
                        CONF_RATE_LIMITED_UNTIL: self._rate_limited_until,
                    },
                )
                self.update_interval = timedelta(seconds=interval)
                raise UpdateFailed(
                    f"Usage API rate limited; retrying no sooner than {interval} seconds"
                )
            resp.raise_for_status()
            raw = await resp.json()
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Error fetching usage data: {err}") from err

        self._end_rate_limit()
        data = _parse_usage(raw)
        self._update_polling_interval(data)
        return data

    def _update_polling_interval(self, data: dict[str, Any]) -> None:
        """Update the coordinator interval and expose the current polling state."""
        if self._manual_polling_mode in MANUAL_INTERVALS:
            interval = MANUAL_INTERVALS[self._manual_polling_mode]
            self.update_interval = timedelta(seconds=interval)
            data["polling_mode"] = self._manual_polling_mode
            data["polling_interval"] = interval
            return

        if not self.config_entry.options.get(CONF_ADAPTIVE_POLLING, DEFAULT_ADAPTIVE_POLLING):
            interval = self.config_entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
            self.update_interval = timedelta(seconds=interval)
            data["polling_mode"] = "fixed"
            data["polling_interval"] = interval
            return

        usage_data = dict(data)
        decision = choose_polling_profile(
            usage_data,
            self._previous_usage_data,
            self._idle_streak,
            self._polling_profile,
            self._urgent_poll_count,
        )
        self._previous_usage_data = usage_data
        self._idle_streak = decision.idle_streak
        self._polling_profile = decision.profile
        self._urgent_poll_count = decision.urgent_poll_count
        self.update_interval = timedelta(seconds=decision.interval_seconds)
        data["polling_mode"] = decision.profile.value
        data["polling_interval"] = decision.interval_seconds

    async def _ensure_valid_token(self) -> None:
        """Refresh the access token if expired."""
        expires_at = self.config_entry.data.get(CONF_EXPIRES_AT, 0)
        if time.time() < expires_at - 60:
            return

        refresh_token = self.config_entry.data.get(CONF_REFRESH_TOKEN)
        if not refresh_token:
            raise ConfigEntryAuthFailed("No refresh token available")

        payload = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": OAUTH_CLIENT_ID,
        }

        try:
            session = aiohttp_client.async_get_clientsession(self.hass)
            resp = await session.post(
                OAUTH_TOKEN_URL,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=15),
            )
            if not resp.ok:
                raise ConfigEntryAuthFailed(f"Token refresh failed ({resp.status})")
            token_data = await resp.json()
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Token refresh request failed: {err}") from err

        if "access_token" not in token_data:
            raise ConfigEntryAuthFailed("Token refresh response missing access_token")

        new_data = {
            **self.config_entry.data,
            CONF_ACCESS_TOKEN: token_data["access_token"],
            CONF_REFRESH_TOKEN: token_data.get("refresh_token", refresh_token),
            CONF_EXPIRES_AT: time.time() + token_data.get("expires_in", 3600),
        }
        self.hass.config_entries.async_update_entry(self.config_entry, data=new_data)


def _parse_usage(raw: dict[str, Any]) -> dict[str, Any]:
    """Parse raw API response into flat sensor data dict."""
    data: dict[str, Any] = {}

    five_hour = raw.get("five_hour")
    if five_hour:
        data["session_usage_percent"] = five_hour.get("utilization")
        data["session_reset_time"] = five_hour.get("resets_at")

    seven_day = raw.get("seven_day")
    if seven_day:
        utilization = seven_day.get("utilization")
        reset_time = seven_day.get("resets_at")
        data["week_usage_percent"] = utilization
        data["week_reset_time"] = reset_time
        if utilization is not None and reset_time:
            try:
                reset_dt = datetime.fromisoformat(reset_time)
                now = datetime.now(UTC)
                week_seconds = 7 * 24 * 60 * 60
                elapsed = week_seconds - (reset_dt - now).total_seconds()
                percent_elapsed = (elapsed / week_seconds) * 100
                data["week_usage_pace"] = round(utilization - percent_elapsed, 1)
            except (ValueError, TypeError):
                pass

    seven_day_sonnet = raw.get("seven_day_sonnet")
    if seven_day_sonnet:
        data["week_sonnet_usage_percent"] = seven_day_sonnet.get("utilization")
        data["week_sonnet_reset_time"] = seven_day_sonnet.get("resets_at")

    # Overage/extra usage. The older API exposes this under "extra_usage" with
    # credits in minor currency units; the newer API (mid-2026) moved it to a
    # top-level "spend" object. Read whichever is enabled.
    extra = raw.get("extra_usage")
    spend = raw.get("spend")
    if extra and extra.get("is_enabled"):
        divisor = 10 ** extra.get("decimal_places", 2)
        used = extra.get("used_credits")
        limit = extra.get("monthly_limit")
        data["extra_usage_enabled"] = True
        data["extra_usage_percent"] = extra.get("utilization")
        data["extra_usage_credits"] = used / divisor if used is not None else None
        data["extra_usage_limit"] = limit / divisor if limit is not None else None
    elif spend and spend.get("enabled"):
        # In the "spend" schema both "used" and "limit" are money objects of the
        # form {"amount_minor": int, "currency": str, "exponent": int}; "limit"
        # may be null when no cap is set. "percent" is already 0-100.
        used = spend.get("used") or {}
        limit = spend.get("limit") or {}
        used_divisor = 10 ** used.get("exponent", 2)
        limit_divisor = 10 ** limit.get("exponent", 2)
        amount = used.get("amount_minor")
        limit_amount = limit.get("amount_minor")
        data["extra_usage_enabled"] = True
        data["extra_usage_percent"] = spend.get("percent")
        data["extra_usage_credits"] = amount / used_divisor if amount is not None else None
        data["extra_usage_limit"] = (
            limit_amount / limit_divisor if limit_amount is not None else None
        )
    elif extra is not None or spend is not None:
        data["extra_usage_enabled"] = False

    data["limits"] = _parse_limits(raw.get("limits"))
    data["promo_credits"] = _parse_promo_credits(raw.get("promo_credits"))

    return data


def _parse_promo_credits(promos: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Parse the top-level promo_credits[] array into a dict keyed by program_id.

    Promotional credit programs (e.g. Claude Duet's weekly $500) are covered
    usage that doesn't count toward the session/weekly limits. Each entry has
    a dollar allowance, a utilization percent, and a reset time. Programs come
    and go, so they're keyed by program_id like the limits[] buckets.
    """
    parsed: dict[str, dict[str, Any]] = {}
    for entry in promos or []:
        if not isinstance(entry, dict):
            continue
        program_id = entry.get("program_id")
        if not program_id:
            continue
        key = slugify(str(program_id))
        if key in parsed:
            continue
        # ISO-8601 strings in one format sort chronologically; the latest
        # period end is when the promo itself expires.
        ends = [
            p["ends_at"]
            for p in entry.get("periods") or []
            if isinstance(p, dict) and p.get("ends_at")
        ]
        parsed[key] = {
            "label": entry.get("label") or str(program_id),
            "used_dollars": entry.get("used_dollars"),
            "limit_dollars": entry.get("limit_dollars"),
            "utilization": entry.get("utilization"),
            "resets_at": entry.get("resets_at"),
            "program_id": program_id,
            "ends_at": max(ends, default=None),
            "terms_line": entry.get("terms_line"),
        }
    return parsed


def _parse_limits(limits: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Parse the top-level limits[] array into a dict keyed by stable bucket key.

    The flat seven_day_* keys in the payload are null placeholders on every
    account tested (they even include feature-flag codenames); the live
    per-scope meters exist only in this array. Buckets are keyed by
    kind + model + surface so new models/surfaces appear automatically.
    scope.model.id is null in current payloads, so display_name is the only
    model identifier — a model rename therefore creates a new bucket (the old
    one goes unavailable; recorder history is preserved).
    """
    parsed: dict[str, dict[str, Any]] = {}
    for entry in limits or []:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("kind")
        if not kind:
            continue
        scope = entry.get("scope") or {}
        model = (scope.get("model") or {}).get("display_name")
        surface = scope.get("surface")

        key_parts = [str(kind)]
        label_parts: list[str] = []
        if kind == "session":
            label_parts.append("Session Limit")
        elif kind == "weekly_all":
            label_parts.append("Weekly All Models Limit")
        elif kind == "weekly_scoped":
            label_parts.append("Weekly")
        else:
            label_parts.append(str(kind).replace("_", " ").title())
        if model:
            key_parts.append(slugify(model))
            if kind == "weekly_scoped":
                label_parts.append(f"{model} Limit")
            else:
                label_parts.append(model)
        elif kind == "weekly_scoped":
            label_parts.append("Scoped Limit")
        if surface:
            key_parts.append(slugify(str(surface)))
            label_parts.append(f"({surface})")

        key = "_".join(key_parts)
        if key in parsed:
            # Defensive: identical bucket appearing twice — keep the first.
            continue
        parsed[key] = {
            "label": " ".join(label_parts),
            "percent": entry.get("percent"),
            "resets_at": entry.get("resets_at"),
            "severity": entry.get("severity"),
            "is_active": entry.get("is_active"),
            "kind": kind,
            "group": entry.get("group"),
            "model": model,
            "surface": surface,
        }
    return parsed
