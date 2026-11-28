"""HomeKit TV Remote: a TV paired through HomeKit Device, as a full remote."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_HK_ENTITY, CONF_TV_NAME, DATA_PARENT_HIDDEN
from .upgrade import async_migrate_entry  # noqa: F401 - Home Assistant calls it

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.REMOTE,
    Platform.MEDIA_PLAYER,
    Platform.BUTTON,
    Platform.SWITCH,
]


@dataclass
class RuntimeData:
    """What the platforms and the Configure dialog share for one TV."""

    remote_entity_id: str
    media_entity_id: str
    remote_ref: Any = None  # TVRemote, set by remote.py
    media_ref: Any = None  # HomeKitTVMediaPlayer, set by media_player.py
    tv_inputs: dict[str, int] = field(default_factory=dict)
    # The TV's inputs as it lists them now: {"HDMI 1": 2, "Apple TV": 8, ...}.
    # Refreshed from homekit_controller's in-memory accessory data whenever an
    # input is looked up, because the TV can renumber them at any time.


type HomeKitTVConfigEntry = ConfigEntry[RuntimeData]


def slugify(name: str) -> str:
    """'Sony TV' → 'sony_tv', the way Home Assistant builds entity IDs."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "tv"


async def async_setup_entry(hass: HomeAssistant, entry: HomeKitTVConfigEntry) -> bool:
    """Set up one TV."""
    slug = slugify(entry.data.get(CONF_TV_NAME, "TV"))
    entry.runtime_data = RuntimeData(
        remote_entity_id=f"remote.{slug}",
        media_entity_id=f"media_player.{slug}",
    )
    _async_hide_tv_device_once(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomeKitTVConfigEntry) -> bool:
    """Unload one TV."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The integration was deleted: show the TV device's own entities again.

    Only deleting does this. Reloading, disabling or restarting leaves them
    hidden, so the duplicates never flash back.
    """
    registry = er.async_get(hass)
    for reg_entry in _tv_device_entities(hass, entry):
        if reg_entry.hidden_by == er.RegistryEntryHider.INTEGRATION:
            registry.async_update_entity(reg_entry.entity_id, hidden_by=None)


# ─── The TV device that HomeKit Device created ────────────────────────────────


def _tv_device_entities(hass: HomeAssistant, entry: ConfigEntry) -> list[er.RegistryEntry]:
    """Every entity of the device behind the chosen HomeKit media player."""
    registry = er.async_get(hass)
    hk_entry = registry.async_get(entry.data.get(CONF_HK_ENTITY, ""))
    if hk_entry is None:
        return []
    if hk_entry.device_id is None:
        return [hk_entry]
    return er.async_entries_for_device(registry, hk_entry.device_id, include_disabled_entities=True)


def _async_hide_tv_device_once(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Hide the TV device's own entities so only this integration's show.

    Hidden, never disabled: this integration reads the TV's state from that
    media player, and a hidden entity keeps working. Marked as hidden by an
    integration, so whatever the user hid stays theirs. Done once; anything the
    user unhides later stays visible.
    """
    if entry.data.get(DATA_PARENT_HIDDEN):
        return
    entities = _tv_device_entities(hass, entry)
    if not entities:
        return  # not in the registry yet: next setup
    registry = er.async_get(hass)
    for reg_entry in entities:
        if reg_entry.hidden_by is None:
            registry.async_update_entity(
                reg_entry.entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
            )
    hass.config_entries.async_update_entry(entry, data={**entry.data, DATA_PARENT_HIDDEN: True})
