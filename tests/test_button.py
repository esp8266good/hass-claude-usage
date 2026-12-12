import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

MODULE_PATH = (
    Path(__file__).resolve().parents[1] / "custom_components" / "hass_claude_usage" / "button.py"
)


class ButtonEntity:
    """Minimal ButtonEntity substitute for unit tests."""


class CoordinatorEntity:
    """Minimal CoordinatorEntity substitute for unit tests."""

    @classmethod
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, coordinator, entry=None):
        self.coordinator = coordinator

    @property
    def available(self):
        return self.coordinator.last_update_success


def load_button_module():
    """Load the button platform without requiring Home Assistant."""
    package = types.ModuleType("hass_claude_usage")
    package.__path__ = [str(MODULE_PATH.parent)]
    package.ClaudeUsageConfigEntry = object
    package.ClaudeUsageCoordinator = object

    button_module = types.ModuleType("homeassistant.components.button")
    button_module.ButtonEntity = ButtonEntity
    core_module = types.ModuleType("homeassistant.core")
    core_module.HomeAssistant = object
    device_module = types.ModuleType("homeassistant.helpers.device_registry")
    device_module.DeviceEntryType = SimpleNamespace(SERVICE="service")
    device_module.DeviceInfo = lambda **kwargs: kwargs
    helpers_module = types.ModuleType("homeassistant.helpers")
    helpers_module.entity_registry = types.ModuleType("homeassistant.helpers.entity_registry")
    entity_platform_module = types.ModuleType("homeassistant.helpers.entity_platform")
    entity_platform_module.AddEntitiesCallback = object
    coordinator_module = types.ModuleType("homeassistant.helpers.update_coordinator")
    coordinator_module.CoordinatorEntity = CoordinatorEntity
    const_module = types.ModuleType("hass_claude_usage.const")
    const_module.CONF_ACCOUNT_NAME = "account_name"
    const_module.CONF_SUBSCRIPTION_LEVEL = "subscription_level"
    const_module.DOMAIN = "hass_claude_usage"
    entity_module = types.ModuleType("hass_claude_usage.entity")
    entity_module.build_device_info = lambda entry: {}

    modules = {
        "hass_claude_usage": package,
        "hass_claude_usage.const": const_module,
        "hass_claude_usage.entity": entity_module,
        "homeassistant.components.button": button_module,
        "homeassistant.core": core_module,
        "homeassistant.helpers": helpers_module,
        "homeassistant.helpers.device_registry": device_module,
        "homeassistant.helpers.entity_platform": entity_platform_module,
        "homeassistant.helpers.update_coordinator": coordinator_module,
    }
    spec = importlib.util.spec_from_file_location("hass_claude_usage.button", MODULE_PATH)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class RefreshButtonTest(unittest.TestCase):
    def test_refresh_button_remains_available_after_api_error(self) -> None:
        button_module = load_button_module()
        button = button_module.ClaudeUsageRefreshButton.__new__(
            button_module.ClaudeUsageRefreshButton
        )
        button.coordinator = SimpleNamespace(last_update_success=False)

        self.assertTrue(button.available)


if __name__ == "__main__":
    unittest.main()
