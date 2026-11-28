"""Shared names for HomeKit TV Remote."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "homekit_tv_remote"

# ─── Config entry data (written once, at setup) ───────────────────────────────
CONF_HK_ENTITY: Final = "media_player_entity_id"  # the TV's HomeKit Device media player
CONF_TV_NAME: Final = "tv_name"
DATA_PARENT_HIDDEN: Final = "parent_hidden"  # TV device entities hidden once
DATA_APPLE_HOME_INPUTS: Final = "apple_home_inputs"  # input names Apple Home last received

# ─── Config entry options (written by the Configure dialog) ───────────────────
OPT_INPUTS: Final = "inputs"  # list of input dicts, in cycle order
OPT_INFO_BUTTON: Final = "info_button"
OPT_DEBUG_LISTEN: Final = "debug_listen"
OPT_DEBUG_SEND: Final = "debug_send"

# What the ⓘ button on the iOS remote does.
INFO_CYCLE: Final = "cycle"  # every press: next input
INFO_DOUBLE: Final = "double"  # two presses in a row: next input
INFO_OFF: Final = "off"  # nothing
INFO_DOUBLE_WINDOW: Final = 1.5  # seconds between the two presses

# ─── One input ────────────────────────────────────────────────────────────────
# {
#   "id":     "3f9c1a2b",                  unique, never reused
#   "name":   "Apple TV",                  shown in Apple Home and in source_list
#   "source": "Apple TV",                  a TV input, by the name the TV gives it (optional)
#   "target": "media_player.apple_tv",     another integration's entity (optional)
#   "action": "Netflix",                   app name or command for the target
# }
#
#   source only          → switch the TV to that input
#   target + action      → run the action on the target
#   source + target      → switch the TV first, then run the action
#
# A media_player target launches the action with select_source when it is in
# that entity's source_list (apps), and with play_media otherwise. A remote
# target gets remote.send_command.
IN_ID: Final = "id"
IN_NAME: Final = "name"
IN_SOURCE: Final = "source"
IN_TARGET: Final = "target"
IN_ACTION: Final = "action"

# ─── Read from homekit_controller (declared in manifest dependencies) ─────────
HKC_DEVICES: Final = "homekit_controller-devices"

# ─── HomeKit Bridge: a press on the iOS remote ────────────────────────────────
EVENT_HOMEKIT_KEY: Final = "homekit_tv_remote_key_pressed"
ATTR_KEY_NAME: Final = "key_name"

# ─── HAP RemoteKey values ─────────────────────────────────────────────────────
KEY_REWIND: Final = 0
KEY_FAST_FORWARD: Final = 1
KEY_NEXT_TRACK: Final = 2
KEY_PREVIOUS_TRACK: Final = 3
KEY_ARROW_UP: Final = 4
KEY_ARROW_DOWN: Final = 5
KEY_ARROW_LEFT: Final = 6
KEY_ARROW_RIGHT: Final = 7
KEY_SELECT: Final = 8
KEY_BACK: Final = 9
KEY_EXIT: Final = 10
KEY_PLAY_PAUSE: Final = 11
KEY_INFORMATION: Final = 15
# Outside the HAP enum, understood by Sony; other TVs ignore them.
KEY_TV_SETTINGS: Final = 14
KEY_TV_HOME: Final = 16

# Names accepted by remote.send_command, besides the raw numbers.
COMMAND_ALIASES: Final[dict[str, int]] = {
    "up": KEY_ARROW_UP,
    "down": KEY_ARROW_DOWN,
    "left": KEY_ARROW_LEFT,
    "right": KEY_ARROW_RIGHT,
    "select": KEY_SELECT,
    "ok": KEY_SELECT,
    "enter": KEY_SELECT,
    "back": KEY_BACK,
    "exit": KEY_EXIT,
    "play_pause": KEY_PLAY_PAUSE,
    "play": KEY_PLAY_PAUSE,
    "pause": KEY_PLAY_PAUSE,
    "rewind": KEY_REWIND,
    "fast_forward": KEY_FAST_FORWARD,
    "next_track": KEY_NEXT_TRACK,
    "previous_track": KEY_PREVIOUS_TRACK,
    "info": KEY_INFORMATION,
    "information": KEY_INFORMATION,
    "home": KEY_TV_HOME,
    "settings": KEY_TV_SETTINGS,
}

# iOS remote button (HomeKit Bridge key_name) → RemoteKey. "information" is
# handled by the media player: it steps through the inputs.
BRIDGE_KEY_MAP: Final[dict[str, int]] = {
    "arrow_up": KEY_ARROW_UP,
    "arrow_down": KEY_ARROW_DOWN,
    "arrow_left": KEY_ARROW_LEFT,
    "arrow_right": KEY_ARROW_RIGHT,
    "select": KEY_SELECT,
    "back": KEY_BACK,
    "exit": KEY_EXIT,
    "play_pause": KEY_PLAY_PAUSE,
    "rewind": KEY_REWIND,
    "fast_forward": KEY_FAST_FORWARD,
    "next_track": KEY_NEXT_TRACK,
    "previous_track": KEY_PREVIOUS_TRACK,
}

# ─── VolumeSelector values ────────────────────────────────────────────────────
VOLUME_UP: Final = 0
VOLUME_DOWN: Final = 1
VOLUME_MUTE_FALLBACK: Final = 2  # only when the TV has no Mute characteristic

# ─── Debug log tags ───────────────────────────────────────────────────────────
DEBUG_LISTEN: Final = "HOMEKIT_TV_LISTEN"
DEBUG_SEND: Final = "HOMEKIT_TV_SEND"
