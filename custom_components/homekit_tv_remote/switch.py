"""Switches: the two debug logs."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeKitTVConfigEntry
from .const import DOMAIN, OPT_DEBUG_LISTEN, OPT_DEBUG_SEND


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeKitTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [
            DebugSwitch(entry, OPT_DEBUG_LISTEN, "_debug_listen", "Debug listen"),
            DebugSwitch(entry, OPT_DEBUG_SEND, "_debug_send", "Debug send"),
        ]
    )


class DebugSwitch(SwitchEntity):
    """Log what the integration reads (listen) or sends (send), at once.

    Lines are tagged [HOMEKIT_TV_LISTEN] / [HOMEKIT_TV_SEND] and logged as
    warnings, so they show without changing the logger configuration.
    """

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_icon = "mdi:bug"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: HomeKitTVConfigEntry, option: str, attribute: str, name: str) -> None:
        self._entry = entry
        self._option = option
        self._attribute = attribute
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{option}"
        self._attr_is_on = entry.options.get(option, False)
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, value: bool) -> None:
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, self._option: value}
        )
        self._attr_is_on = value
        self.async_write_ha_state()
        if (remote := self._entry.runtime_data.remote_ref) is not None:
            setattr(remote, self._attribute, value)
