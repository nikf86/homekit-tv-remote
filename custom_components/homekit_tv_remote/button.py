"""Buttons: Next input, and Update Apple Home."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeKitTVConfigEntry
from .apple_home import async_update_apple_home
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeKitTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([NextInputButton(entry), UpdateAppleHomeButton(entry)])


class _Button(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, entry: HomeKitTVConfigEntry, key: str) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})


class NextInputButton(_Button):
    """Run the next input: the same as ⓘ on the iOS remote, same position."""

    _attr_name = "Next input"
    _attr_icon = "mdi:skip-next"

    def __init__(self, entry: HomeKitTVConfigEntry) -> None:
        super().__init__(entry, "next_saved_input")

    async def async_press(self) -> None:
        if (media := self._entry.runtime_data.media_ref) is not None:
            await media.async_cycle_input()


class UpdateAppleHomeButton(_Button):
    """Send the current input list to Apple Home."""

    _attr_name = "Update Apple Home"
    _attr_icon = "mdi:home-import-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: HomeKitTVConfigEntry) -> None:
        super().__init__(entry, "reload_homekit")

    async def async_press(self) -> None:
        media = self._entry.runtime_data.media_ref
        await async_update_apple_home(
            self.hass,
            self._entry,
            self._entry.runtime_data.media_entity_id,
            media.source_list if media else [],
        )
