import importlib.util
import sys
import unittest
from pathlib import Path


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "hass_claude_usage"
    / "adaptive_polling.py"
)
SPEC = importlib.util.spec_from_file_location("adaptive_polling", MODULE_PATH)
assert SPEC is not None
adaptive_polling = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules["adaptive_polling"] = adaptive_polling
SPEC.loader.exec_module(adaptive_polling)

PollingProfile = adaptive_polling.PollingProfile
choose_polling_profile = adaptive_polling.choose_polling_profile
rate_limit_interval = adaptive_polling.rate_limit_interval


class AdaptivePollingTest(unittest.TestCase):
    def test_usage_increase_uses_active_profile(self) -> None:
        previous = {"session_usage_percent": 12.0, "week_usage_percent": 20.0}
        current = {"session_usage_percent": 13.0, "week_usage_percent": 20.0}

        result = choose_polling_profile(current, previous, idle_streak=0)

        self.assertEqual(result.profile, PollingProfile.ACTIVE)
        self.assertEqual(result.interval_seconds, 300)
        self.assertEqual(result.idle_streak, 0)

    def test_idle_streak_uses_idle_profile_after_repeated_unchanged_data(self) -> None:
        previous = {"session_usage_percent": 12.0, "week_usage_percent": 20.0}
        current = {"session_usage_percent": 12.0, "week_usage_percent": 20.0}

        result = choose_polling_profile(current, previous, idle_streak=5)

        self.assertEqual(result.profile, PollingProfile.IDLE)
        self.assertEqual(result.interval_seconds, 600)
        self.assertEqual(result.idle_streak, 6)

    def test_unchanged_data_uses_normal_profile_before_idle_threshold(self) -> None:
        previous = {"session_usage_percent": 12.0, "week_usage_percent": 20.0}
        current = {"session_usage_percent": 12.0, "week_usage_percent": 20.0}

        result = choose_polling_profile(current, previous, idle_streak=1)

        self.assertEqual(result.profile, PollingProfile.NORMAL)
        self.assertEqual(result.interval_seconds, 400)
        self.assertEqual(result.idle_streak, 2)

    def test_high_usage_uses_urgent_profile_even_without_growth(self) -> None:
        previous = {"session_usage_percent": 89.0, "week_usage_percent": 50.0}
        current = {"session_usage_percent": 91.0, "week_usage_percent": 50.0}

        result = choose_polling_profile(current, previous, idle_streak=2)

        self.assertEqual(result.profile, PollingProfile.URGENT)
        self.assertEqual(result.interval_seconds, 90)
        self.assertEqual(result.idle_streak, 0)

    def test_previous_urgent_profile_stays_urgent_until_five_unchanged_polls(self) -> None:
        previous = {"session_usage_percent": 50.0, "week_usage_percent": 50.0}
        current = {"session_usage_percent": 50.0, "week_usage_percent": 50.0}

        result = choose_polling_profile(
            current,
            previous,
            idle_streak=0,
            previous_profile=PollingProfile.URGENT,
            urgent_poll_count=3,
        )

        self.assertEqual(result.profile, PollingProfile.URGENT)
        self.assertEqual(result.interval_seconds, 90)
        self.assertEqual(result.urgent_poll_count, 4)

    def test_previous_urgent_profile_returns_to_normal_after_five_unchanged_polls(self) -> None:
        previous = {"session_usage_percent": 50.0, "week_usage_percent": 50.0}
        current = {"session_usage_percent": 50.0, "week_usage_percent": 50.0}

        result = choose_polling_profile(
            current,
            previous,
            idle_streak=0,
            previous_profile=PollingProfile.URGENT,
            urgent_poll_count=5,
        )

        self.assertEqual(result.profile, PollingProfile.NORMAL)
        self.assertEqual(result.interval_seconds, 400)
        self.assertEqual(result.urgent_poll_count, 0)

    def test_urgent_profile_exits_after_five_unchanged_high_usage_polls(self) -> None:
        usage = {"session_usage_percent": 91.0, "week_usage_percent": 50.0}
        below = {"session_usage_percent": 89.0, "week_usage_percent": 50.0}
        decision = choose_polling_profile(usage, below, idle_streak=0)

        self.assertEqual(decision.profile, PollingProfile.URGENT)

        self.assertEqual(decision.urgent_poll_count, 1)

        for expected_count in range(2, 6):
            decision = choose_polling_profile(
                usage,
                usage,
                decision.idle_streak,
                decision.profile,
                decision.urgent_poll_count,
            )
            self.assertEqual(decision.profile, PollingProfile.URGENT)
            self.assertEqual(decision.urgent_poll_count, expected_count)

        decision = choose_polling_profile(
            usage,
            usage,
            decision.idle_streak,
            decision.profile,
            decision.urgent_poll_count,
        )
        self.assertEqual(decision.profile, PollingProfile.NORMAL)
        self.assertEqual(decision.interval_seconds, 400)

        decision = choose_polling_profile(
            usage,
            usage,
            decision.idle_streak,
            decision.profile,
            decision.urgent_poll_count,
        )
        self.assertEqual(decision.profile, PollingProfile.NORMAL)

    def test_growth_cannot_extend_urgent_beyond_five_polls(self) -> None:
        previous = {"session_usage_percent": 91.0}
        current = {"session_usage_percent": 97.0}

        result = choose_polling_profile(
            current,
            previous,
            idle_streak=0,
            previous_profile=PollingProfile.URGENT,
            urgent_poll_count=5,
        )

        self.assertEqual(result.profile, PollingProfile.ACTIVE)
        self.assertEqual(result.interval_seconds, 300)
        self.assertEqual(result.urgent_poll_count, 0)

    def test_growth_stays_urgent_before_five_poll_limit(self) -> None:
        result = choose_polling_profile(
            {"session_usage_percent": 92.0},
            {"session_usage_percent": 91.0},
            idle_streak=0,
            previous_profile=PollingProfile.URGENT,
            urgent_poll_count=3,
        )

        self.assertEqual(result.profile, PollingProfile.URGENT)
        self.assertEqual(result.urgent_poll_count, 4)

    def test_high_usage_does_not_reenter_urgent_without_a_new_threshold_crossing(self) -> None:
        usage = {"session_usage_percent": 91.0}

        result = choose_polling_profile(
            usage,
            usage,
            idle_streak=1,
            previous_profile=PollingProfile.NORMAL,
        )

        self.assertEqual(result.profile, PollingProfile.NORMAL)

    def test_rate_limit_uses_at_least_one_hour(self) -> None:
        self.assertEqual(rate_limit_interval(None), 3600)
        self.assertEqual(rate_limit_interval("120"), 3600)
        self.assertEqual(rate_limit_interval("900"), 3600)
        self.assertEqual(rate_limit_interval("invalid"), 3600)

    def test_rate_limit_respects_longer_retry_after(self) -> None:
        self.assertEqual(rate_limit_interval("14400"), 14400)


class FirstPollTest(unittest.TestCase):
    """The first poll of a coordinator has no previous snapshot to compare."""

    def test_first_poll_at_high_usage_does_not_burst(self) -> None:
        usage = {"session_usage_percent": 92.0, "week_usage_percent": 50.0}

        decision = choose_polling_profile(usage, None, idle_streak=0)

        self.assertEqual(decision.profile, PollingProfile.NORMAL)
        self.assertEqual(decision.interval_seconds, 400)
        self.assertEqual(decision.urgent_poll_count, 0)

    def test_first_poll_still_reacts_on_the_second_poll(self) -> None:
        first = {"session_usage_percent": 92.0}
        second = {"session_usage_percent": 98.0}

        baseline = choose_polling_profile(first, None, idle_streak=0)
        decision = choose_polling_profile(
            second, first, baseline.idle_streak, baseline.profile
        )

        self.assertEqual(decision.profile, PollingProfile.URGENT)


class LimitsBucketTest(unittest.TestCase):
    """The limits[] buckets are the only live weekly meters on current accounts."""

    @staticmethod
    def _payload(percent: float) -> dict:
        return {
            "week_usage_percent": None,
            "limits": {
                "weekly_all": {
                    "kind": "weekly_all",
                    "percent": percent,
                    "label": "Weekly All Models Limit",
                }
            },
        }

    def test_bucket_growth_uses_active_profile(self) -> None:
        decision = choose_polling_profile(
            self._payload(41.0), self._payload(40.0), idle_streak=0
        )

        self.assertEqual(decision.profile, PollingProfile.ACTIVE)

    def test_bucket_crossing_threshold_uses_urgent_profile(self) -> None:
        decision = choose_polling_profile(
            self._payload(96.0), self._payload(94.0), idle_streak=0
        )

        self.assertEqual(decision.profile, PollingProfile.URGENT)
        self.assertEqual(decision.interval_seconds, 90)

    def test_unchanged_buckets_do_not_speed_up(self) -> None:
        decision = choose_polling_profile(
            self._payload(40.0), self._payload(40.0), idle_streak=0
        )

        self.assertEqual(decision.profile, PollingProfile.NORMAL)

    def test_session_bucket_jump_uses_urgent_profile(self) -> None:
        def payload(percent: float) -> dict:
            return {"limits": {"session": {"kind": "session", "percent": percent}}}

        decision = choose_polling_profile(payload(30.0), payload(20.0), idle_streak=0)

        self.assertEqual(decision.profile, PollingProfile.URGENT)

    def test_missing_limits_key_is_harmless(self) -> None:
        decision = choose_polling_profile(
            {"session_usage_percent": 10.0}, {"session_usage_percent": 10.0}, idle_streak=0
        )

        self.assertEqual(decision.profile, PollingProfile.NORMAL)


if __name__ == "__main__":
    unittest.main()
