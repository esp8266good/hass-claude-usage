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
    urgent_idle_streak: int = 0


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

URGENT_INTERVAL = 60
ACTIVE_INTERVAL = 300
NORMAL_INTERVAL = 400
IDLE_INTERVAL = 600
IDLE_STREAK_THRESHOLD = 6
URGENT_IDLE_STREAK_THRESHOLD = 5


def choose_polling_profile(
    current: dict[str, Any],
    previous: dict[str, Any] | None,
    idle_streak: int,
    previous_profile: PollingProfile | None = None,
    urgent_idle_streak: int = 0,
) -> PollingDecision:
    """Choose the next polling profile from usage deltas and current values."""
    if _has_urgent_usage(current) or _has_large_growth(current, previous):
        return PollingDecision(PollingProfile.URGENT, URGENT_INTERVAL, 0)

    if _has_usage_growth(current, previous):
        return PollingDecision(PollingProfile.ACTIVE, ACTIVE_INTERVAL, 0)

    next_urgent_idle_streak = urgent_idle_streak + 1
    if (
        previous_profile == PollingProfile.URGENT
        and next_urgent_idle_streak < URGENT_IDLE_STREAK_THRESHOLD
    ):
        return PollingDecision(
            PollingProfile.URGENT,
            URGENT_INTERVAL,
            0,
            next_urgent_idle_streak,
        )

    next_idle_streak = idle_streak + 1
    if next_idle_streak >= IDLE_STREAK_THRESHOLD:
        return PollingDecision(PollingProfile.IDLE, IDLE_INTERVAL, next_idle_streak)

    return PollingDecision(PollingProfile.NORMAL, NORMAL_INTERVAL, next_idle_streak)


def _has_urgent_usage(current: dict[str, Any]) -> bool:
    """Return True when usage is close enough to a limit to poll quickly."""
    return any(
        _as_float(current.get(key)) is not None
        and _as_float(current.get(key)) >= threshold
        for key, threshold in URGENT_THRESHOLDS.items()
    )


def _has_large_growth(current: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    """Return True when session usage jumps enough to poll urgently."""
    if previous is None:
        return False
    current_session = _as_float(current.get("session_usage_percent"))
    previous_session = _as_float(previous.get("session_usage_percent"))
    if current_session is None or previous_session is None:
        return False
    return current_session - previous_session >= 5


def _has_usage_growth(current: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    """Return True when any tracked usage value increased."""
    if previous is None:
        return False

    for key in USAGE_KEYS:
        current_value = _as_float(current.get(key))
        previous_value = _as_float(previous.get(key))
        if current_value is None or previous_value is None:
            continue
        if current_value > previous_value:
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
