"""Button platform for Claude Usage."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import ClaudeUsageConfigEntry, ClaudeUsageCoordinator
from .const import CONF_ACCOUNT_NAME, CONF_SUBSCRIPTION_LEVEL, DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ClaudeUsageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Claude Usage buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ClaudeUsageRefreshButton(coordinator, entry),
            ClaudeUsageClearBackoffButton(coordinator, entry),
        ]
    )


class ClaudeUsageRefreshButton(CoordinatorEntity[ClaudeUsageCoordinator], ButtonEntity):
    """Button to manually refresh Claude usage data."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:refresh"
    _attr_name = "Refresh Usage"
    _attr_translation_key = "refresh_usage"

    def __init__(
        self,
        coordinator: ClaudeUsageCoordinator,
        entry: ClaudeUsageConfigEntry,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_refresh_usage"

        account_name = entry.data.get(CONF_ACCOUNT_NAME)
        subscription_level = entry.data.get(CONF_SUBSCRIPTION_LEVEL)

        device_name_parts = ["Claude Usage"]
        if account_name:
            device_name_parts.append(f"({account_name}")
            if subscription_level:
                device_name_parts.append(f"- {subscription_level})")
            else:
                device_name_parts[-1] += ")"
        device_name = " ".join(device_name_parts)

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_press(self) -> None:
        """Request an immediate usage refresh."""
        await self.coordinator.async_request_refresh()


class ClaudeUsageClearBackoffButton(CoordinatorEntity[ClaudeUsageCoordinator], ButtonEntity):
    """Button to clear the saved usage API rate-limit cooldown."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:timer-off-outline"
    _attr_name = "Clear Rate Limit Backoff"
    _attr_translation_key = "clear_rate_limit_backoff"

    @property
    def available(self) -> bool:
        """Remain available so a failed coordinator can be unblocked."""
        return True

    def __init__(
        self,
        coordinator: ClaudeUsageCoordinator,
        entry: ClaudeUsageConfigEntry,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_clear_rate_limit_backoff"

        account_name = entry.data.get(CONF_ACCOUNT_NAME)
        subscription_level = entry.data.get(CONF_SUBSCRIPTION_LEVEL)

        device_name_parts = ["Claude Usage"]
        if account_name:
            device_name_parts.append(f"({account_name}")
            if subscription_level:
                device_name_parts.append(f"- {subscription_level})")
            else:
                device_name_parts[-1] += ")"
        device_name = " ".join(device_name_parts)

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_press(self) -> None:
        """Clear the cooldown and allow a future refresh request."""
        self.coordinator.clear_rate_limit_backoff()
