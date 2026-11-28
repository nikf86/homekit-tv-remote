"""Remote entity: every command to the TV goes out from here.

Commands are written straight onto the TV's HomeKit characteristics over the
pairing that homekit_controller already maintains. The TV is never asked
anything: power and current input come from the TV's HomeKit Device media
player, input names and numbers from the accessory data homekit_controller
keeps in memory.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from aiohomekit.model.characteristics import CharacteristicsTypes as CT
from aiohomekit.model.services import ServicesTypes as ST
from homeassistant.components.remote import RemoteEntity
from homeassistant.const import (
    STATE_OFF,
    STATE_STANDBY,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import HomeKitTVConfigEntry
from .const import (
    COMMAND_ALIASES,
    CONF_HK_ENTITY,
    CONF_TV_NAME,
    DEBUG_LISTEN,
    DEBUG_SEND,
    DOMAIN,
    HKC_DEVICES,
    OPT_DEBUG_LISTEN,
    OPT_DEBUG_SEND,
    VOLUME_DOWN,
    VOLUME_MUTE_FALLBACK,
    VOLUME_UP,
)
from .upgrade import name_legacy_inputs

_LOGGER = logging.getLogger(__name__)

# Off is off. Unavailable or unknown only means the HomeKit session dropped,
# which Sony sets do routinely: the last known state is kept, otherwise
# HomeKit Bridge would report the TV inactive and iOS would hide the D-pad.
OFF_STATES = {STATE_OFF, STATE_STANDBY}
UNKNOWN_STATES = {STATE_UNAVAILABLE, STATE_UNKNOWN, None}

HAP_SUCCESS = 0
HAP_UNKNOWN_ERROR = -1
HAP_ERRORS: dict[str, int] = {
    "timeout": -70408,
    "-70408": -70408,
    "busy": -70403,
    "-70403": -70403,
    "communication": -70402,
    "-70402": -70402,
    "not supported": -70406,
    "-70406": -70406,
    "invalid": -70410,
    "-70410": -70410,
    "does not exist": -70409,
    "-70409": -70409,
}


# ─── Finding the TV's characteristics ─────────────────────────────────────────


@dataclass
class TVAccessory:
    """The (aid, iid) pairs this integration writes to."""

    remote_key: tuple[int, int] | None = None
    active: tuple[int, int] | None = None
    volume: tuple[int, int] | None = None
    active_identifier: tuple[int, int] | None = None
    mute: tuple[int, int] | None = None


def _char(service, aid: int, char_type: str) -> tuple[int, int] | None:
    if service is not None and service.has(char_type):
        return (aid, service[char_type].iid)
    return None


def _entity_map(conn: Any):
    return (
        getattr(conn, "entity_map", None)
        or getattr(conn, "accessories", None)
        or getattr(getattr(conn, "pairing", None), "accessories", None)
    )


def _tv_service(conn: Any, hk_unique_id: str | None):
    """Return (accessory, TELEVISION service) for the chosen TV.

    homekit_controller's media player unique_id ends in "_<aid>_<service iid>",
    which points straight at the service. If that format ever changes, the
    first TELEVISION service on the pairing is used.
    """
    entity_map = _entity_map(conn)
    if entity_map is None:
        return None, None
    if hk_unique_id:
        parts = hk_unique_id.split("_")
        try:
            accessory = entity_map.aid(int(parts[-2]))
            service = accessory.services.iid(int(parts[-1]))
            if service is not None and service.type == ST.TELEVISION:
                return accessory, service
        except (ValueError, KeyError, AttributeError, IndexError):
            pass
    for accessory in getattr(entity_map, "accessories", entity_map):
        service = accessory.services.first(service_type=ST.TELEVISION)
        if service is not None:
            return accessory, service
    return None, None


def _discover(conn: Any, hk_unique_id: str | None) -> TVAccessory:
    """Locate the characteristics on the TV service and its linked speaker."""
    found = TVAccessory()
    accessory, tv = _tv_service(conn, hk_unique_id)
    if tv is None:
        return found
    aid = accessory.aid
    found.remote_key = _char(tv, aid, CT.REMOTE_KEY)
    found.active = _char(tv, aid, CT.ACTIVE)
    found.active_identifier = _char(tv, aid, CT.ACTIVE_IDENTIFIER)
    # Volume and mute sit on the speaker service, linked to the TV or not.
    linked = list(accessory.services.filter(parent_service=tv))
    for service in [*linked, *accessory.services]:
        found.volume = found.volume or _char(service, aid, CT.VOLUME_SELECTOR)
        found.mute = found.mute or _char(service, aid, CT.MUTE)
    return found


def read_tv_inputs(conn: Any, hk_unique_id: str | None) -> dict[str, int]:
    """The TV's inputs right now, by name → HomeKit identifier.

    Read from homekit_controller's accessory data, which it keeps current.
    Nothing is sent to the TV.
    """
    accessory, tv = _tv_service(conn, hk_unique_id)
    inputs: dict[str, int] = {}
    if tv is None:
        return inputs
    for source in accessory.services.filter(service_type=ST.INPUT_SOURCE, parent_service=tv):
        name = source.value(CT.CONFIGURED_NAME) or source.value(CT.NAME)
        identifier = source.value(CT.IDENTIFIER)
        if name and identifier is not None:
            inputs[str(name)] = int(identifier)
    return inputs


# ─── Platform setup ───────────────────────────────────────────────────────────


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeKitTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Find the paired TV and create the remote."""
    hk_entity_id = entry.data.get(CONF_HK_ENTITY)
    registry_entry = er.async_get(hass).async_get(hk_entity_id or "")
    if registry_entry is None:
        _LOGGER.error("The TV's media player %s no longer exists", hk_entity_id)
        return

    conn = next(
        (
            device
            for device in hass.data.get(HKC_DEVICES, {}).values()
            if getattr(getattr(device, "config_entry", None), "entry_id", None)
            == registry_entry.config_entry_id
        ),
        None,
    )
    if conn is None:
        _LOGGER.error("%s is not paired through HomeKit Device any more", hk_entity_id)
        return

    accessory = _discover(conn, registry_entry.unique_id)
    if accessory.remote_key is None:
        _LOGGER.error("This TV has no RemoteKey characteristic: it cannot be a remote")
        return

    entity = TVRemote(hass, entry, conn, accessory, hk_entity_id, registry_entry.unique_id)
    name_legacy_inputs(hass, entry, entity.refresh_inputs())
    entry.runtime_data.remote_ref = entity
    async_add_entities([entity])


# ─── The remote ───────────────────────────────────────────────────────────────


class TVRemote(RemoteEntity):
    """Sends HomeKit commands; mirrors power and input from the TV's media player.

    remote.send_command accepts
      raw numbers   "4" "8" "9" ...          written to RemoteKey as is
      key names     up, down, left, right, select/ok, back, exit, play_pause,
                    rewind, fast_forward, next_track, previous_track, info,
                    home, settings
      volume        volume_up / volume_down (vol_up / vol_down)
      mute          mute (toggle), mute_on, mute_off
      input         input:Apple TV           by the name the TV gives it
                    input_9 / hdmi_9         by HomeKit identifier
    """

    _attr_should_poll = False
    _attr_has_entity_name = False  # the entity is the device

    def __init__(
        self,
        hass: HomeAssistant,
        entry: HomeKitTVConfigEntry,
        conn: Any,
        accessory: TVAccessory,
        hk_entity_id: str,
        hk_unique_id: str | None,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._conn = conn
        self._acc = accessory
        self._hk_entity_id = hk_entity_id
        self._hk_unique_id = hk_unique_id

        tv_name = entry.data.get(CONF_TV_NAME, "TV")
        self.entity_id = entry.runtime_data.remote_entity_id
        self._attr_unique_id = entry.entry_id
        self._attr_name = tv_name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=tv_name,
            manufacturer="HomeKit TV Remote",
            model="TV remote over HomeKit",
        )

        self._attr_is_on = False
        self._current_source: str | None = None
        self._muted = False  # what we last sent; the TV does not report it
        self._last_error: int | None = None
        self._debug_listen = entry.options.get(OPT_DEBUG_LISTEN, False)
        self._debug_send = entry.options.get(OPT_DEBUG_SEND, False)

        # Paces multi-command sequences. Single commands never wait on it.
        self._lock = asyncio.Lock()
        # Every key, volume and mute write goes through one queue and one
        # worker: callers return at once, and writes still reach the TV in the
        # order they were made.
        self._queue: asyncio.Queue[tuple[tuple[int, int], Any, str]] = asyncio.Queue()
        self._sender_task: asyncio.Task | None = None

    # ─── Logging ──────────────────────────────────────────────────────────────

    def _log_listen(self, message: str, *args: Any) -> None:
        if self._debug_listen:
            _LOGGER.warning("[%s] " + message, DEBUG_LISTEN, *args)

    def _log_send(self, message: str, *args: Any) -> None:
        if self._debug_send:
            _LOGGER.warning("[%s] " + message, DEBUG_SEND, *args)

    def _handle_error(self, error: Exception, operation: str) -> None:
        text = str(error).lower()
        self._last_error = next(
            (code for needle, code in HAP_ERRORS.items() if needle in text),
            HAP_UNKNOWN_ERROR,
        )
        _LOGGER.error("HomeKit error %s during %s: %s", self._last_error, operation, error)

    # ─── State ────────────────────────────────────────────────────────────────

    @property
    def is_on(self) -> bool:
        return self._attr_is_on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "current_source": self._current_source,
            "is_muted": self._muted,
            "tv_inputs": self._entry.runtime_data.tv_inputs,
        }
        if self._last_error is not None:
            attrs["last_hap_error"] = self._last_error
        return attrs

    async def async_added_to_hass(self) -> None:
        @callback
        def hk_changed(event) -> None:
            if (new_state := event.data.get("new_state")) is not None:
                self._apply_hk_state(new_state)

        self.async_on_remove(
            async_track_state_change_event(self.hass, self._hk_entity_id, hk_changed)
        )
        self._ensure_sender()
        if (state := self.hass.states.get(self._hk_entity_id)) is not None:
            self._apply_hk_state(state, write=False)

    async def async_will_remove_from_hass(self) -> None:
        if self._sender_task is not None:
            self._sender_task.cancel()
            self._sender_task = None

    @callback
    def _apply_hk_state(self, hk_state, write: bool = True) -> None:
        """Copy power and current input from the TV's HomeKit media player."""
        if hk_state.state in UNKNOWN_STATES:
            self._log_listen("TV unreachable, keeping the last known state")
            return
        changed = False
        is_on = hk_state.state not in OFF_STATES
        if is_on != self._attr_is_on:
            self._attr_is_on = is_on
            self._log_listen("Power: %s", "on" if is_on else "off")
            changed = True
        source = hk_state.attributes.get("source")
        if source != self._current_source:
            self._current_source = source
            self._log_listen("Input: %s", source)
            changed = True
        if hk_state.attributes.get("source_list") != list(self._entry.runtime_data.tv_inputs):
            self.refresh_inputs()
            changed = True
        if changed and write:
            self.async_write_ha_state()

    # ─── Inputs ───────────────────────────────────────────────────────────────

    def refresh_inputs(self) -> dict[str, int]:
        """Re-read the TV's inputs; keep the previous list if it cannot be read."""
        try:
            fresh = read_tv_inputs(self._conn, self._hk_unique_id)
        except Exception as err:
            _LOGGER.debug("Could not read the TV's inputs: %s", err)
            fresh = {}
        if fresh and fresh != self._entry.runtime_data.tv_inputs:
            self._log_listen("TV inputs: %s", fresh)
            self._entry.runtime_data.tv_inputs = fresh
        return self._entry.runtime_data.tv_inputs

    def identifier_for_source(self, name: str) -> int | None:
        """The HomeKit identifier the TV gives an input right now, or None.

        Looked up at the moment of switching: the TV hands its HDMI-CEC slots
        to whichever device is present, so "Apple TV" can move between slots.
        A name the TV does not list right now gives None, never an old slot.
        """
        inputs = self.refresh_inputs()
        if name in inputs:
            return inputs[name]
        folded = name.casefold()
        return next((v for k, v in inputs.items() if k.casefold() == folded), None)

    async def async_select_input(self, identifier: int) -> bool:
        """Switch the TV to an input by HomeKit identifier."""
        if self._acc.active_identifier is None:
            _LOGGER.warning("This TV cannot switch inputs over HomeKit")
            return False
        try:
            self._log_send("ActiveIdentifier = %s", identifier)
            await self._conn.put_characteristics([(*self._acc.active_identifier, identifier)])
            self._last_error = HAP_SUCCESS
            return True
        except Exception as err:
            self._handle_error(err, f"switching to input {identifier}")
            return False

    # ─── Writing ──────────────────────────────────────────────────────────────

    async def _sender(self) -> None:
        while True:
            target, value, operation = await self._queue.get()
            try:
                await self._conn.put_characteristics([(*target, value)])
                self._last_error = HAP_SUCCESS
            except asyncio.CancelledError:
                raise
            except Exception as err:
                self._handle_error(err, operation)
            finally:
                self._queue.task_done()

    def _ensure_sender(self) -> None:
        if self._sender_task is None or self._sender_task.done():
            self._sender_task = self._entry.async_create_background_task(
                self.hass, self._sender(), f"{DOMAIN} sender"
            )

    def _write(self, target: tuple[int, int] | None, value: Any, operation: str) -> bool:
        if target is None:
            return False
        self._ensure_sender()
        self._queue.put_nowait((target, value, operation))
        return True

    # ─── Power, volume, mute, keys ────────────────────────────────────────────

    async def async_turn_on(self, **_: Any) -> None:
        await self._write_active(1, "turn on")

    async def async_turn_off(self, **_: Any) -> None:
        await self._write_active(0, "turn off")

    async def _write_active(self, value: int, operation: str) -> None:
        if self._acc.active is None:
            _LOGGER.warning("This TV cannot %s over HomeKit", operation)
            return
        try:
            self._log_send("Active = %s", value)
            await self._conn.put_characteristics([(*self._acc.active, value)])
            self._last_error = HAP_SUCCESS
            self._attr_is_on = bool(value)  # the TV's media player confirms it
            self.async_write_ha_state()
        except Exception as err:
            self._handle_error(err, operation)

    async def async_set_mute(self, mute: bool) -> None:
        """Set mute explicitly. The TV does not report mute back."""
        if self._acc.mute is not None:
            target, value = self._acc.mute, mute
        elif self._acc.volume is not None:
            target, value = self._acc.volume, VOLUME_MUTE_FALLBACK
        else:
            _LOGGER.warning("This TV has no mute over HomeKit")
            return
        self._log_send("Mute = %s", mute)
        self._muted = mute
        self.async_write_ha_state()
        self._write(target, value, "mute")

    async def _write_volume(self, direction: int) -> None:
        if self._acc.volume is None:
            _LOGGER.warning("This TV has no volume control over HomeKit")
            return
        self._log_send("VolumeSelector = %s", direction)
        self._write(self._acc.volume, direction, "volume")

    async def _press(self, key: int, **_: Any) -> None:
        """Queue one RemoteKey press. HomeKit keys have no press-and-hold."""
        if self._acc.remote_key is None:
            return
        self._log_send("RemoteKey %s", key)
        self._write(self._acc.remote_key, key, f"key {key}")

    # ─── remote.send_command ──────────────────────────────────────────────────

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        commands = [str(item) for item in command]
        delay_secs = float(kwargs.get("delay_secs", 0.05) or 0)
        if len(commands) == 1:
            await self._dispatch(commands[0])
            return
        async with self._lock:
            for index, raw in enumerate(commands):
                await self._dispatch(raw)
                if delay_secs and index < len(commands) - 1:
                    await asyncio.sleep(delay_secs)

    @staticmethod
    def _as_key(raw: str) -> int | None:
        text = raw.strip().lower()
        if text.lstrip("-").isdigit():
            return int(text)
        return COMMAND_ALIASES.get(text)

    async def _dispatch(self, raw: str) -> None:
        text = raw.strip()
        lowered = text.lower()

        if (key := self._as_key(text)) is not None:
            await self._press(key)
        elif lowered in ("volume_up", "vol_up"):
            await self._write_volume(VOLUME_UP)
        elif lowered in ("volume_down", "vol_down"):
            await self._write_volume(VOLUME_DOWN)
        elif lowered == "mute":
            await self.async_set_mute(not self._muted)
        elif lowered in ("mute_on", "mute_off"):
            await self.async_set_mute(lowered == "mute_on")
        elif lowered.startswith("input:"):
            name = text.split(":", 1)[1].strip()
            if (identifier := self.identifier_for_source(name)) is None:
                _LOGGER.error(
                    "The TV has no input called '%s' right now. It has: %s",
                    name,
                    ", ".join(self._entry.runtime_data.tv_inputs) or "none",
                )
                return
            await self.async_select_input(identifier)
        elif lowered.startswith(("input_", "hdmi_")) and lowered.partition("_")[2].isdigit():
            await self.async_select_input(int(lowered.partition("_")[2]))
        else:
            _LOGGER.error("Unknown command: %s", raw)
