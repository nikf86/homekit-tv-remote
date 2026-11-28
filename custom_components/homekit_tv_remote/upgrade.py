"""One-time upgrade of entries made by earlier versions.

Runs once per entry when Home Assistant loads it with a newer config version,
then never again. Everything that knows about older formats lives here.

  version 1 → inputs in "custom_inputs" plus an "Include" list, typed commands
  version 2 → one "inputs" list; some inputs carry a bare HomeKit number
  version 3 → one "inputs" list; TV inputs by name only
"""

from __future__ import annotations

import contextlib
import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    IN_ACTION,
    IN_ID,
    IN_NAME,
    IN_SOURCE,
    IN_TARGET,
    INFO_CYCLE,
    OPT_DEBUG_LISTEN,
    OPT_DEBUG_SEND,
    OPT_INFO_BUTTON,
    OPT_INPUTS,
)

_LOGGER = logging.getLogger(__name__)

CONFIG_VERSION = 3
LEGACY_NUMBER = "source_id"  # a TV input saved as a HomeKit number, not a name

# The entities this version creates, by unique_id suffix ("" is the remote).
_ENTITY_SUFFIXES = (
    "",
    "_media_player",
    "_next_saved_input",
    "_reload_homekit",
    "_debug_listen",
    "_debug_send",
)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring an entry from version 1 or 2 to the current format."""
    if entry.version > CONFIG_VERSION:
        return False  # made by a newer version: leave it alone
    if entry.version == CONFIG_VERSION:
        return True

    old = dict(entry.options)
    inputs = _inputs_from_v1(old) if entry.version == 1 else list(old.get(OPT_INPUTS, []))
    options = {
        OPT_INPUTS: [
            clean
            for clean in map(_clean_input, inputs)
            if clean.get(IN_NAME)
            and (IN_SOURCE in clean or IN_TARGET in clean or LEGACY_NUMBER in clean)
        ],
        OPT_INFO_BUTTON: old.get(OPT_INFO_BUTTON, INFO_CYCLE),
        OPT_DEBUG_LISTEN: bool(old.get(OPT_DEBUG_LISTEN, False)),
        OPT_DEBUG_SEND: bool(old.get(OPT_DEBUG_SEND, False)),
    }
    hass.config_entries.async_update_entry(entry, options=options, version=CONFIG_VERSION)
    _remove_old_entities(hass, entry)
    _LOGGER.info("Upgraded '%s' to configuration version %s", entry.title, CONFIG_VERSION)
    return True


def name_legacy_inputs(hass: HomeAssistant, entry: ConfigEntry, tv_inputs: dict[str, int]) -> None:
    """Replace inputs saved as a bare HomeKit number by the TV's name for it.

    Needs the TV's input list, so it runs when the remote first reads it.
    If the TV no longer has the number, a TV input is removed and an app keeps
    working without switching the TV first; both are named in the log.
    """
    inputs = list(entry.options.get(OPT_INPUTS, []))
    if not any(LEGACY_NUMBER in item for item in inputs):
        return
    by_number = {number: name for name, number in tv_inputs.items()}
    kept, dropped = [], []
    for item in inputs:
        if LEGACY_NUMBER not in item:
            kept.append(item)
            continue
        item = dict(item)
        number = item.pop(LEGACY_NUMBER)
        if (name := by_number.get(number)) is not None:
            item.setdefault(IN_SOURCE, name)
            _LOGGER.info("Input '%s' now follows the TV input '%s'", item[IN_NAME], name)
        elif IN_TARGET not in item:
            dropped.append(item[IN_NAME])
            continue
        else:
            dropped.append(f"{item[IN_NAME]} (kept, without switching the TV)")
        kept.append(item)
    hass.config_entries.async_update_entry(entry, options={**entry.options, OPT_INPUTS: kept})
    if dropped:
        _LOGGER.warning(
            "The TV no longer has the input(s) saved for: %s. Check them under Configure → Inputs",
            ", ".join(dropped),
        )


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _clean_input(item: dict[str, Any]) -> dict[str, Any]:
    """Keep only the fields the current format knows."""
    known = (IN_ID, IN_NAME, IN_SOURCE, IN_TARGET, IN_ACTION, LEGACY_NUMBER)
    return {key: item[key] for key in known if item.get(key) not in (None, "")}


def _remove_old_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the entities earlier versions created and this one does not."""
    valid = {f"{entry.entry_id}{suffix}" for suffix in _ENTITY_SUFFIXES}
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.unique_id not in valid:
            registry.async_remove(reg_entry.entity_id)


def _number(command: str) -> int | None:
    """'input_9' / 'hdmi_9' → 9."""
    match = re.fullmatch(r"(?:input|hdmi)_(\d+)", command.strip().lower())
    return int(match.group(1)) if match else None


def _inputs_from_v1(old: dict[str, Any]) -> list[dict[str, Any]]:
    """Version 1 kept typed command strings:

    hap                  "input_9"
    remote               "remote.bravia.Hdmi2"
    media_player         "media_player.bravia|Netflix|app"
    media_player_source  "media_player.apple_tv|Netflix[|input_8]"
    """
    inputs: list[dict[str, Any]] = []
    for index, saved in enumerate(old.get("custom_inputs", [])):
        name = str(saved.get("name", "")).strip()
        kind = saved.get("command_type", "hap")
        command = str(saved.get("command", ""))
        item: dict[str, Any] = {IN_ID: f"v1{index}", IN_NAME: name}
        if kind == "hap":
            item[LEGACY_NUMBER] = _number(command)
        elif kind == "remote":
            target, _, action = command.rpartition(".")
            item.update({IN_TARGET: target, IN_ACTION: action})
        elif kind in ("media_player", "media_player_source"):
            parts = [part.strip() for part in command.split("|")]
            if len(parts) >= 2:
                item.update({IN_TARGET: parts[0], IN_ACTION: parts[1]})
            if len(parts) == 3:
                item[LEGACY_NUMBER] = _number(parts[2])
        if saved.get("identifier") not in (None, ""):
            with contextlib.suppress(TypeError, ValueError):
                item[LEGACY_NUMBER] = int(saved["identifier"])
        inputs.append(item)
    return inputs
