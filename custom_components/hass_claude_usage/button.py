"""Button platform for Claude Usage."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import ClaudeUsageConfigEntry, ClaudeUsageCoordinator
from .entity import build_device_info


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
    _attr_translation_key = "refresh_usage"

    def __init__(
        self,
        coordinator: ClaudeUsageCoordinator,
        entry: ClaudeUsageConfigEntry,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_refresh_usage"
        self._attr_device_info = build_device_info(entry)

    async def async_press(self) -> None:
        """Request an immediate usage refresh."""
        await self.coordinator.async_request_refresh()


class ClaudeUsageClearBackoffButton(CoordinatorEntity[ClaudeUsageCoordinator], ButtonEntity):
    """Button to clear the saved usage API rate-limit cooldown."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:timer-off-outline"
    _attr_translation_key = "clear_rate_limit_backoff"

    def __init__(
        self,
        coordinator: ClaudeUsageCoordinator,
        entry: ClaudeUsageConfigEntry,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_clear_rate_limit_backoff"
        self._attr_device_info = build_device_info(entry)

    @property
    def available(self) -> bool:
        """Stay available so a failed coordinator can be unblocked."""
        return True

    async def async_press(self) -> None:
        """Clear the cooldown and allow a future refresh request."""
        self.coordinator.clear_rate_limit_backoff()
