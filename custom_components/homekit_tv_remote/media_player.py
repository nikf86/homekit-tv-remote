"""Media player: the TV as Apple Home sees it.

Exposed through HomeKit Bridge in accessory mode, it gives the iOS remote in
Control Center. Every press on that remote arrives as a HomeKit Bridge event
and is sent to the TV by the remote entity. The ⓘ button steps through the
inputs, the one thing Apple's remote has no button for.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.const import STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import HomeKitTVConfigEntry
from .const import (
    ATTR_KEY_NAME,
    BRIDGE_KEY_MAP,
    CONF_HK_ENTITY,
    CONF_TV_NAME,
    DOMAIN,
    EVENT_HOMEKIT_KEY,
    IN_ACTION,
    IN_ID,
    IN_NAME,
    IN_SOURCE,
    IN_TARGET,
    INFO_CYCLE,
    INFO_DOUBLE,
    INFO_DOUBLE_WINDOW,
    KEY_PLAY_PAUSE,
    OPT_INFO_BUTTON,
    OPT_INPUTS,
)

_LOGGER = logging.getLogger(__name__)

HK_STATE_MAP: dict[str, MediaPlayerState] = {
    "on": MediaPlayerState.ON,
    "off": MediaPlayerState.OFF,
    "standby": MediaPlayerState.OFF,
    "idle": MediaPlayerState.IDLE,
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "buffering": MediaPlayerState.BUFFERING,
}

# While ⓘ is pressed in quick succession the cycle counts on from its own
# position; after this pause it starts again from the input that is on screen.
CYCLE_RESYNC_SECONDS = 4.0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeKitTVConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entity = HomeKitTVMediaPlayer(entry)
    entry.runtime_data.media_ref = entity
    async_add_entities([entity])


class HomeKitTVMediaPlayer(MediaPlayerEntity):
    """The TV, with your inputs as its source list."""

    _attr_should_poll = False
    _attr_has_entity_name = False  # the entity is the device
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
    )
    # HomeKit volume goes in steps. A level, any level, keeps the volume
    # buttons visible on the Home Assistant media card.
    _attr_volume_level = 0.5

    def __init__(self, entry: HomeKitTVConfigEntry) -> None:
        self._entry = entry
        self._hk_entity_id: str = entry.data[CONF_HK_ENTITY]
        tv_name = entry.data.get(CONF_TV_NAME, "TV")
        self.entity_id = entry.runtime_data.media_entity_id
        self._attr_unique_id = f"{entry.entry_id}_media_player"
        self._attr_name = tv_name
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

        self._state: MediaPlayerState | None = None
        self._tv_source: str | None = None  # the TV's own name for its input
        self._active_id: str | None = None  # the input we last ran
        self._cycle_index = 0
        self._last_cycle = 0.0
        self._last_info = 0.0

    # ─── Inputs ───────────────────────────────────────────────────────────────

    @property
    def inputs(self) -> list[dict[str, Any]]:
        """The configured inputs, read live so every edit applies at once."""
        return list(self._entry.options.get(OPT_INPUTS, []))

    @property
    def source_list(self) -> list[str]:
        return [item[IN_NAME] for item in self.inputs if item.get(IN_NAME)]

    @property
    def source(self) -> str | None:
        """The input on screen, by the name you gave it.

        The TV only knows its own inputs, not which app an input launched, so
        the input we last ran wins until the TV moves somewhere else.
        """
        inputs = self.inputs
        if self._active_id is not None:
            for item in inputs:
                if item.get(IN_ID) == self._active_id:
                    return item[IN_NAME]
        if self._tv_source is None:
            return None
        return next(
            (
                item[IN_NAME]
                for item in inputs
                if not item.get(IN_TARGET) and item.get(IN_SOURCE) == self._tv_source
            ),
            None,
        )

    @property
    def state(self) -> MediaPlayerState:
        return self._state if self._state is not None else MediaPlayerState.OFF

    @property
    def is_volume_muted(self) -> bool:
        return bool(getattr(self._remote, "_muted", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"tv_source": self._tv_source}

    @property
    def tv_source(self) -> str | None:
        """The TV's own name for the input on screen."""
        return self._tv_source

    @property
    def _remote(self):
        return self._entry.runtime_data.remote_ref

    # ─── Following the TV and the iOS remote ──────────────────────────────────

    async def async_added_to_hass(self) -> None:
        @callback
        def hk_changed(event) -> None:
            if (new_state := event.data.get("new_state")) is not None:
                self._apply_hk_state(new_state)

        self.async_on_remove(
            async_track_state_change_event(self.hass, self._hk_entity_id, hk_changed)
        )

        @callback
        def key_pressed(event) -> None:
            if event.data.get("entity_id") != self.entity_id:
                return
            key_name = event.data.get(ATTR_KEY_NAME, "")
            if key_name == "information":
                self._info_pressed()
            elif (key := BRIDGE_KEY_MAP.get(key_name)) is not None:
                self.hass.async_create_task(self._press(key))

        self.async_on_remove(self.hass.bus.async_listen(EVENT_HOMEKIT_KEY, key_pressed))

        if (state := self.hass.states.get(self._hk_entity_id)) is not None:
            self._apply_hk_state(state, write=False)

    @callback
    def _info_pressed(self) -> None:
        """ⓘ on the iOS remote, according to the Advanced setting."""
        mode = self._entry.options.get(OPT_INFO_BUTTON, INFO_CYCLE)
        now = self.hass.loop.time()
        if mode == INFO_CYCLE:
            self.hass.async_create_task(self.async_cycle_input())
        elif mode == INFO_DOUBLE:
            if now - self._last_info <= INFO_DOUBLE_WINDOW:
                self._last_info = 0.0
                self.hass.async_create_task(self.async_cycle_input())
            else:
                self._last_info = now

    @callback
    def _apply_hk_state(self, hk_state, write: bool = True) -> None:
        """Copy power and input from the TV's HomeKit media player."""
        raw = hk_state.state
        if raw in (STATE_UNAVAILABLE, STATE_UNKNOWN, None):
            # A dropped HomeKit session is not the TV switching off: keep the
            # last known state so Apple Home keeps the remote's D-pad.
            if self._state is None:
                self._state = MediaPlayerState.OFF
                if write:
                    self.async_write_ha_state()
            return

        new_state = (
            MediaPlayerState.OFF if raw == STATE_OFF else HK_STATE_MAP.get(raw, MediaPlayerState.ON)
        )
        source = hk_state.attributes.get("source")
        moved = source != self._tv_source
        if new_state != self._state or moved:
            self._state = new_state
            self._tv_source = source
            if moved:
                self._forget_active_if_moved_away()
            if write:
                self.async_write_ha_state()

    @callback
    def _forget_active_if_moved_away(self) -> None:
        """Stop claiming our last input once the TV is somewhere else."""
        item = next((i for i in self.inputs if i.get(IN_ID) == self._active_id), None)
        if item is None or item.get(IN_SOURCE) != self._tv_source:
            self._active_id = None

    # ─── Power, volume, playback ──────────────────────────────────────────────

    async def _press(self, key: int) -> None:
        if (remote := self._remote) is not None:
            await remote._press(key)

    async def async_turn_on(self) -> None:
        if (remote := self._remote) is not None:
            await remote.async_turn_on()

    async def async_turn_off(self) -> None:
        if (remote := self._remote) is not None:
            await remote.async_turn_off()

    async def async_volume_up(self) -> None:
        if (remote := self._remote) is not None:
            await remote.async_send_command(["volume_up"])

    async def async_volume_down(self) -> None:
        if (remote := self._remote) is not None:
            await remote.async_send_command(["volume_down"])

    async def async_mute_volume(self, mute: bool) -> None:
        if (remote := self._remote) is not None:
            await remote.async_set_mute(mute)
            self.async_write_ha_state()

    async def async_media_play(self) -> None:
        await self._press(KEY_PLAY_PAUSE)

    async def async_media_pause(self) -> None:
        await self._press(KEY_PLAY_PAUSE)

    async def async_media_stop(self) -> None:
        await self._press(KEY_PLAY_PAUSE)

    # ─── Running an input ─────────────────────────────────────────────────────

    async def async_select_source(self, source: str) -> None:
        item = next((i for i in self.inputs if i.get(IN_NAME) == source), None)
        if item is None:
            _LOGGER.error("No input called '%s'", source)
            return
        await self.async_run_input(item)

    async def async_run_input(self, item: dict[str, Any], *, blocking: bool = False) -> bool:
        """Run one input. Returns False if nothing could be sent.

        blocking waits for the other integration's action to finish; the Test
        page uses it to report the outcome. Everything user-facing leaves it
        off, because launching an app can take seconds.
        """
        name = item.get(IN_NAME, "?")
        source = item.get(IN_SOURCE) or ""
        target = item.get(IN_TARGET) or ""
        action = item.get(IN_ACTION) or ""

        if source:
            remote = self._remote
            identifier = remote.identifier_for_source(source) if remote else None
            if identifier is None:
                # Not on the TV right now (a CEC device asleep, say). Switching
                # to its old number would land on whatever took that slot over.
                _LOGGER.warning(
                    "'%s': the TV has no input called '%s' right now, not switching",
                    name,
                    source,
                )
                return False
            if not await remote.async_select_input(identifier):
                return False

        if item.get(IN_ID):
            self._active_id = item[IN_ID]

        if not target:
            return bool(source)
        if not action:
            _LOGGER.error("'%s' has a target but nothing to send", name)
            return False

        domain = target.split(".")[0]
        if domain == "remote":
            await self.hass.services.async_call(
                "remote",
                "send_command",
                {"entity_id": target, "command": action},
                blocking=blocking,
            )
            return True
        if domain == "media_player":
            state = self.hass.states.get(target)
            apps = (state.attributes.get("source_list") or []) if state else []
            if action in apps:
                await self.hass.services.async_call(
                    "media_player",
                    "select_source",
                    {"entity_id": target, "source": action},
                    blocking=blocking,
                )
            else:
                await self.hass.services.async_call(
                    "media_player",
                    "play_media",
                    {
                        "entity_id": target,
                        "media_content_id": action,
                        "media_content_type": "app",
                    },
                    blocking=blocking,
                )
            return True
        _LOGGER.error("'%s' targets %s, which is not a media player or remote", name, target)
        return False

    async def async_cycle_input(self) -> None:
        """Run the next input. Returns at once; the input runs in the background."""
        inputs = self.inputs
        if not inputs:
            _LOGGER.warning("No inputs yet: add some under Configure")
            return
        now = self.hass.loop.time()
        if now - self._last_cycle > CYCLE_RESYNC_SECONDS and (current := self.source):
            self._cycle_index = next(
                (i for i, item in enumerate(inputs) if item.get(IN_NAME) == current),
                self._cycle_index,
            )
        self._last_cycle = now
        self._cycle_index = (self._cycle_index + 1) % len(inputs)
        item = inputs[self._cycle_index]
        self._entry.async_create_background_task(
            self.hass, self.async_run_input(item), f"{DOMAIN} run {item.get(IN_NAME)}"
        )
