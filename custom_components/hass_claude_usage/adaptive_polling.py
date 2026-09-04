"""Adaptive polling decisions for Claude Usage."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class PollingProfile(StrEnum):
    """Polling speed profile."""

    IDLE = "idle"
    NORMAL = "normal"
    ACTIVE = "active"
    URGENT = "urgent"


@dataclass(frozen=True)
class PollingDecision:
    """Adaptive polling decision."""

    profile: PollingProfile
    interval_seconds: int
    idle_streak: int
    urgent_poll_count: int = 0


USAGE_KEYS = (
    "session_usage_percent",
    "week_usage_percent",
    "week_sonnet_usage_percent",
    "extra_usage_percent",
    "extra_usage_credits",
)

URGENT_THRESHOLDS = {
    "session_usage_percent": 90,
    "week_usage_percent": 95,
    "week_sonnet_usage_percent": 95,
    "extra_usage_percent": 90,
}

# The payload's limits[] buckets are keyed by kind rather than by a fixed
# name, so thresholds are picked per kind. New kinds fall back to 95.
LIMIT_PREFIX = "limit:"
LIMIT_KIND_THRESHOLDS = {
    "session": 90,
    "weekly_all": 95,
    "weekly_scoped": 95,
}
DEFAULT_LIMIT_THRESHOLD = 95

URGENT_INTERVAL = 90
ACTIVE_INTERVAL = 300
NORMAL_INTERVAL = 400
IDLE_INTERVAL = 600
IDLE_STREAK_THRESHOLD = 6
URGENT_POLL_LIMIT = 5
LARGE_GROWTH_DELTA = 5
RATE_LIMIT_DEFAULT_INTERVAL = 3600

MANUAL_INTERVALS = {
    PollingProfile.ACTIVE.value: ACTIVE_INTERVAL,
    PollingProfile.NORMAL.value: NORMAL_INTERVAL,
    PollingProfile.IDLE.value: IDLE_INTERVAL,
}


def choose_polling_profile(
    current: dict[str, Any],
    previous: dict[str, Any] | None,
    idle_streak: int,
    previous_profile: PollingProfile | None = None,
    urgent_poll_count: int = 0,
) -> PollingDecision:
    """Choose the next polling profile from usage deltas and current values."""
    has_growth = _has_usage_growth(current, previous)
    if previous_profile == PollingProfile.URGENT:
        next_urgent_poll_count = urgent_poll_count + 1
        if next_urgent_poll_count <= URGENT_POLL_LIMIT:
            return PollingDecision(
                PollingProfile.URGENT,
                URGENT_INTERVAL,
                0,
                next_urgent_poll_count,
            )

    elif _crossed_urgent_threshold(current, previous) or _has_large_growth(
        current, previous
    ):
        return PollingDecision(PollingProfile.URGENT, URGENT_INTERVAL, 0, 1)

    if has_growth:
        return PollingDecision(PollingProfile.ACTIVE, ACTIVE_INTERVAL, 0)

    next_idle_streak = idle_streak + 1
    if next_idle_streak >= IDLE_STREAK_THRESHOLD:
        return PollingDecision(PollingProfile.IDLE, IDLE_INTERVAL, next_idle_streak)

    return PollingDecision(PollingProfile.NORMAL, NORMAL_INTERVAL, next_idle_streak)


def rate_limit_interval(retry_after: str | None) -> int:
    """Return a conservative interval after an API rate-limit response."""
    try:
        requested_interval = int(retry_after) if retry_after is not None else 0
    except ValueError:
        requested_interval = 0
    return max(requested_interval, RATE_LIMIT_DEFAULT_INTERVAL)


def _usage_percents(data: dict[str, Any]) -> dict[str, float]:
    """Flatten every tracked meter of one poll into {key: percent}.

    Two sources feed this. The flat keys are the original schema; the
    limits[] buckets are the per-scope meters added in v9. On current
    accounts the flat seven_day_* keys are null placeholders, so without the
    buckets the weekly signal would be missing entirely and adaptive polling
    would only ever see the session meter move.
    """
    percents: dict[str, float] = {}

    for key in USAGE_KEYS:
        value = _as_float(data.get(key))
        if value is not None:
            percents[key] = value

    for bucket_key, bucket in (data.get("limits") or {}).items():
        if not isinstance(bucket, dict):
            continue
        value = _as_float(bucket.get("percent"))
        if value is not None:
            percents[f"{LIMIT_PREFIX}{bucket_key}"] = value

    return percents


def _threshold_for(key: str, data: dict[str, Any]) -> int | None:
    """Return the urgent threshold for one meter, or None if it has none."""
    if key in URGENT_THRESHOLDS:
        return URGENT_THRESHOLDS[key]
    if key.startswith(LIMIT_PREFIX):
        bucket = (data.get("limits") or {}).get(key[len(LIMIT_PREFIX) :]) or {}
        return LIMIT_KIND_THRESHOLDS.get(bucket.get("kind"), DEFAULT_LIMIT_THRESHOLD)
    return None


def _is_session_meter(key: str, data: dict[str, Any]) -> bool:
    """Return True when a meter tracks the 5-hour session window."""
    if key == "session_usage_percent":
        return True
    if not key.startswith(LIMIT_PREFIX):
        return False
    bucket = (data.get("limits") or {}).get(key[len(LIMIT_PREFIX) :]) or {}
    return bucket.get("kind") == "session"


def _crossed_urgent_threshold(
    current: dict[str, Any], previous: dict[str, Any] | None
) -> bool:
    """Return True when a meter newly reaches its urgent threshold.

    The first poll of a coordinator has no previous snapshot, so nothing has
    crossed anything — it only establishes the baseline. Firing urgent there
    would spend a five-poll burst on an account that may have been sitting
    still at 92% for hours.
    """
    if previous is None:
        return False

    previous_percents = _usage_percents(previous)
    for key, value in _usage_percents(current).items():
        threshold = _threshold_for(key, current)
        if threshold is None or value < threshold:
            continue
        previous_value = previous_percents.get(key)
        # A bucket that appears already above its threshold is new information.
        if previous_value is None or previous_value < threshold:
            return True
    return False


def _has_large_growth(current: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    """Return True when a session meter jumps enough to poll urgently."""
    if previous is None:
        return False

    previous_percents = _usage_percents(previous)
    for key, value in _usage_percents(current).items():
        if not _is_session_meter(key, current):
            continue
        previous_value = previous_percents.get(key)
        if previous_value is not None and value - previous_value >= LARGE_GROWTH_DELTA:
            return True
    return False


def _has_usage_growth(current: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    """Return True when any tracked usage value increased."""
    if previous is None:
        return False

    previous_percents = _usage_percents(previous)
    for key, value in _usage_percents(current).items():
        previous_value = previous_percents.get(key)
        if previous_value is not None and value > previous_value:
            return True
    return False


def _as_float(value: Any) -> float | None:
    """Convert numeric API values to float, ignoring booleans and missing data."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
