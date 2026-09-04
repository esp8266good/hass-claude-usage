"""strings.json is the source, translations/en.json is what Home Assistant loads.

They drifted apart once already (the options form kept showing the old text and
the new adaptive_polling field rendered as a raw key), so pin them together.
"""

import importlib.util
import json
import unittest
from pathlib import Path

COMPONENT_DIR = (
    Path(__file__).resolve().parents[1] / "custom_components" / "hass_claude_usage"
)
STRINGS = json.loads((COMPONENT_DIR / "strings.json").read_text())
EN = json.loads((COMPONENT_DIR / "translations" / "en.json").read_text())


def _load_adaptive_polling():
    spec = importlib.util.spec_from_file_location(
        "adaptive_polling", COMPONENT_DIR / "adaptive_polling.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TranslationSyncTest(unittest.TestCase):
    def test_english_translations_match_strings(self) -> None:
        self.assertEqual(STRINGS, EN)


class PollingModeStatesTest(unittest.TestCase):
    def test_every_polling_profile_has_a_state_name(self) -> None:
        adaptive_polling = _load_adaptive_polling()
        expected = {"fixed", *(p.value for p in adaptive_polling.PollingProfile)}
        states = STRINGS["entity"]["sensor"]["polling_mode"]["state"]

        self.assertEqual(set(states), expected)

    def test_every_manual_interval_has_a_select_state_name(self) -> None:
        adaptive_polling = _load_adaptive_polling()
        expected = {"auto", *adaptive_polling.MANUAL_INTERVALS}
        states = STRINGS["entity"]["select"]["polling_speed"]["state"]

        self.assertEqual(set(states), expected)


if __name__ == "__main__":
    unittest.main()
