"""Apple Home side: is the TV in a HomeKit Bridge, and is its input list current."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from fnmatch import fnmatch

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DATA_APPLE_HOME_INPUTS

_LOGGER = logging.getLogger(__name__)

HOMEKIT = "homekit"

# Bridge status
EXPOSED = "exposed"  # in a HomeKit Bridge in accessory mode: remote works
BRIDGE_MODE = "bridge_mode"  # in a bridge, but bridge mode: no iOS remote
MISSING = "missing"  # in no HomeKit Bridge

# Input list status
CURRENT = "current"
OUTDATED = "outdated"
UNKNOWN = "unknown"


@dataclass
class BridgeStatus:
    state: str
    bridge_title: str = ""
    bridge_entry_id: str | None = None


def _includes(options: dict, entity_id: str) -> bool:
    """Whether a HomeKit Bridge entry's filter lets this entity through."""
    flt = options.get("filter") or {}
    domain = entity_id.split(".")[0]
    if entity_id in (flt.get("exclude_entities") or []):
        return False
    if any(fnmatch(entity_id, g) for g in flt.get("exclude_entity_globs") or []):
        return False
    inc_entities = flt.get("include_entities") or []
    inc_domains = flt.get("include_domains") or []
    inc_globs = flt.get("include_entity_globs") or []
    if not (inc_entities or inc_domains or inc_globs):
        return domain not in (flt.get("exclude_domains") or [])
    return (
        entity_id in inc_entities
        or domain in inc_domains
        or any(fnmatch(entity_id, g) for g in inc_globs)
    )


def bridge_status(hass: HomeAssistant, entity_id: str) -> BridgeStatus:
    """Find the HomeKit Bridge that publishes this media player, if any."""
    found: BridgeStatus | None = None
    for bridge in hass.config_entries.async_entries(HOMEKIT):
        # A bridge that has never started still keeps its settings in data.
        options = dict(bridge.options if "mode" in bridge.options else bridge.data)
        if not _includes(options, entity_id):
            continue
        if options.get("mode") == "accessory":
            return BridgeStatus(EXPOSED, bridge.title, bridge.entry_id)
        found = found or BridgeStatus(BRIDGE_MODE, bridge.title, bridge.entry_id)
    return found or BridgeStatus(MISSING)


def inputs_status(entry: ConfigEntry, source_list: list[str]) -> str:
    """Whether Apple Home has the input list the media player has now."""
    sent = entry.data.get(DATA_APPLE_HOME_INPUTS)
    if sent is None:
        return UNKNOWN
    return CURRENT if list(sent) == list(source_list) else OUTDATED


async def async_add_to_apple_home(hass: HomeAssistant, entity_id: str) -> bool:
    """Create a HomeKit Bridge in accessory mode holding only this media player.

    The same step Home Assistant takes itself when a bridge's domains include a
    TV. The pairing code then appears in Home Assistant's notifications.
    """
    from homeassistant.components.homekit.const import DEFAULT_CONFIG_FLOW_PORT
    from homeassistant.components.homekit.util import (
        async_find_next_available_port,
    )

    if hass.states.get(entity_id) is None:
        return False
    try:
        result = await hass.config_entries.flow.async_init(
            HOMEKIT,
            context={"source": "accessory"},
            data={
                "entity_id": entity_id,
                "port": async_find_next_available_port(hass, DEFAULT_CONFIG_FLOW_PORT),
            },
        )
    except Exception as err:
        _LOGGER.error("Adding %s to Apple Home failed: %s", entity_id, err)
        return False
    return result.get("type") == "create_entry"


async def async_update_apple_home(
    hass: HomeAssistant, entry: ConfigEntry, entity_id: str, source_list: list[str]
) -> bool:
    """Restart the TV's HomeKit Bridge so Apple Home gets the current inputs.

    Only the bridge that holds the TV is restarted. Returns False if there is
    no bridge to restart.
    """
    status = bridge_status(hass, entity_id)
    try:
        if status.bridge_entry_id is not None:
            await hass.config_entries.async_reload(status.bridge_entry_id)
        elif hass.services.has_service(HOMEKIT, "reload"):
            await hass.services.async_call(HOMEKIT, "reload", blocking=True)
        else:
            _LOGGER.error("No HomeKit Bridge holds %s, nothing to update", entity_id)
            return False
    except Exception as err:
        _LOGGER.error("Updating Apple Home failed: %s", err)
        return False

    hass.config_entries.async_update_entry(
        entry, data={**entry.data, DATA_APPLE_HOME_INPUTS: list(source_list)}
    )
    _LOGGER.info("Apple Home updated with %s input(s)", len(source_list))
    return True
