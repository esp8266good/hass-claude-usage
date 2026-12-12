"""Button platform for Claude Usage."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import ClaudeUsageConfigEntry, ClaudeUsageCoordinator
from .const import DOMAIN
from .entity import build_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ClaudeUsageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Claude Usage buttons."""
    # The Clear Rate Limit Backoff button is gone: cooldowns now end on their
    # own and Refresh Usage can try early. Drop its leftover registry entry.
    registry = er.async_get(hass)
    old_unique_id = f"{entry.entry_id}_clear_rate_limit_backoff"
    if old_entity_id := registry.async_get_entity_id("button", DOMAIN, old_unique_id):
        registry.async_remove(old_entity_id)

    async_add_entities([ClaudeUsageRefreshButton(entry.runtime_data, entry)])


class ClaudeUsageRefreshButton(CoordinatorEntity[ClaudeUsageCoordinator], ButtonEntity):
    """Button to poll Claude usage now, even during a rate-limit cooldown."""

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

    @property
    def available(self) -> bool:
        """Stay pressable while polls fail, which is when it is needed."""
        return True

    async def async_press(self) -> None:
        """Request an immediate usage refresh."""
        await self.coordinator.async_refresh_now()
