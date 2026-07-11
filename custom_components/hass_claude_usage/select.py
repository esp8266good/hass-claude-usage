"""Select platform for Claude Usage."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ClaudeUsageConfigEntry, ClaudeUsageCoordinator
from .adaptive_polling import MANUAL_INTERVALS
from .const import (
    CONF_ACCOUNT_NAME,
    CONF_POLLING_MODE,
    CONF_SUBSCRIPTION_LEVEL,
    DEFAULT_POLLING_MODE,
    DOMAIN,
)

POLLING_MODE_OPTIONS = [DEFAULT_POLLING_MODE, *MANUAL_INTERVALS]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ClaudeUsageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the polling mode selector."""
    async_add_entities([ClaudeUsagePollingModeSelect(entry.runtime_data, entry)])


class ClaudeUsagePollingModeSelect(SelectEntity):
    """Select a persistent polling speed override."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:speedometer"
    _attr_name = "Polling Speed"
    _attr_translation_key = "polling_speed"
    _attr_options = POLLING_MODE_OPTIONS

    def __init__(
        self,
        coordinator: ClaudeUsageCoordinator,
        entry: ClaudeUsageConfigEntry,
    ) -> None:
        """Initialize the selector."""
        self.coordinator = coordinator
        self.config_entry = entry
        self._attr_unique_id = f"{entry.entry_id}_polling_speed"

        account_name = entry.data.get(CONF_ACCOUNT_NAME)
        subscription_level = entry.data.get(CONF_SUBSCRIPTION_LEVEL)
        device_name = "Claude Usage"
        if account_name:
            suffix = f" - {subscription_level}" if subscription_level else ""
            device_name = f"{device_name} ({account_name}{suffix})"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def current_option(self) -> str:
        """Return the current polling override."""
        return self.coordinator.manual_polling_mode

    async def async_select_option(self, option: str) -> None:
        """Persist and apply the selected polling override."""
        if option not in POLLING_MODE_OPTIONS:
            raise ValueError(f"Unsupported polling mode: {option}")
        self.coordinator.set_manual_polling_mode(option)
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            options={**self.config_entry.options, CONF_POLLING_MODE: option},
        )
        self.async_write_ha_state()
