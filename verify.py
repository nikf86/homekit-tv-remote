"""Behaviour checks. Run from the repository root with Home Assistant installed:

python verify.py
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from aiohomekit.model import Accessory
from aiohomekit.model.characteristics import CharacteristicsTypes as CT
from aiohomekit.model.services import ServicesTypes as ST

from custom_components.homekit_tv_remote import RuntimeData
from custom_components.homekit_tv_remote.apple_home import (
    BRIDGE_MODE,
    CURRENT,
    EXPOSED,
    MISSING,
    OUTDATED,
    UNKNOWN,
    bridge_status,
    inputs_status,
)
from custom_components.homekit_tv_remote.const import (
    INFO_CYCLE,
    INFO_DOUBLE,
    INFO_OFF,
    OPT_INFO_BUTTON,
    OPT_INPUTS,
)
from custom_components.homekit_tv_remote.media_player import HomeKitTVMediaPlayer
from custom_components.homekit_tv_remote.remote import (
    TVRemote,
    _discover,
    read_tv_inputs,
)
from custom_components.homekit_tv_remote.upgrade import (
    async_migrate_entry,
    name_legacy_inputs,
)

FAILURES: list[str] = []


def check(label: str, got, want) -> None:
    ok = got == want
    print(("  PASS  " if ok else "  FAIL  ") + label)
    if not ok:
        print(f"        got:  {got!r}\n        want: {want!r}")
        FAILURES.append(label)


# ─── Fakes ────────────────────────────────────────────────────────────────────


def build_tv() -> Accessory:
    """A TV whose inputs are numbered 3, 7 and 12, not 1, 2, 3."""
    acc = Accessory.create_with_info(
        1, name="TV", manufacturer="Sony", model="KD-55", serial_number="X", firmware_revision="1"
    )
    tv = acc.add_service(ST.TELEVISION)
    for char in (CT.REMOTE_KEY, CT.ACTIVE, CT.ACTIVE_IDENTIFIER):
        tv.add_char(char)
    speaker = acc.add_service(ST.SPEAKER)
    speaker.add_char(CT.VOLUME_SELECTOR)
    speaker.add_char(CT.MUTE)
    tv.add_linked_service(speaker)
    for name, ident in (("TV", 3), ("HDMI 2", 7), ("Apple TV", 12)):
        source = acc.add_service(ST.INPUT_SOURCE)
        source.add_char(CT.CONFIGURED_NAME, value=name)
        source.add_char(CT.IDENTIFIER, value=ident)
        tv.add_linked_service(source)
    return acc


class FakeAccessories(list):
    @property
    def accessories(self):
        return self

    def aid(self, aid):
        return next(acc for acc in self if acc.aid == aid)


class FakeConn:
    def __init__(self, accessory):
        self.entity_map = FakeAccessories([accessory])
        self.writes: list[tuple] = []

    async def put_characteristics(self, chars):
        self.writes.extend(chars)


class FakeStates(dict):
    def set(self, entity_id, state, **attrs):
        self[entity_id] = SimpleNamespace(entity_id=entity_id, state=state, attributes=attrs)

    def get(self, entity_id, default=None):
        return super().get(entity_id, default)


class FakeServices:
    def __init__(self):
        self.calls: list[tuple] = []

    async def async_call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, data))

    def has_service(self, domain, service):
        return True


class FakeConfigEntries:
    def __init__(self, entries=()):
        self.entries = list(entries)

    def async_entries(self, domain):
        return [e for e in self.entries if e.domain == domain]

    def async_update_entry(self, entry, *, data=None, options=None, version=None):
        if data is not None:
            entry.data = data
        if options is not None:
            entry.options = options
        if version is not None:
            entry.version = version


class FakeHass:
    def __init__(self, entries=()):
        self.states = FakeStates()
        self.services = FakeServices()
        self.config_entries = FakeConfigEntries(entries)
        self.bus = SimpleNamespace(async_listen=lambda *a, **k: lambda: None)
        self.loop = asyncio.get_event_loop()
        self.data = {}

    def async_create_task(self, coro, *a, **k):
        return self.loop.create_task(coro)


def make_entry(options=None, version=3):
    entry = SimpleNamespace(
        entry_id="abc123",
        domain="homekit_tv_remote",
        title="Sony TV",
        version=version,
        data={"media_player_entity_id": "media_player.tv", "tv_name": "Sony TV"},
        options=options or {},
    )
    entry.runtime_data = RuntimeData("remote.sony_tv", "media_player.sony_tv")
    entry.async_create_background_task = lambda hass, coro, name: hass.loop.create_task(coro)
    return entry


def make_tv(hass, entry):
    accessory = build_tv()
    tv_iid = accessory.services.first(service_type=ST.TELEVISION).iid
    conn = FakeConn(accessory)
    unique_id = f"00:11_1_{tv_iid}"
    remote = TVRemote(hass, entry, conn, _discover(conn, unique_id), "media_player.tv", unique_id)
    remote.async_write_ha_state = lambda: None
    remote.refresh_inputs()
    entry.runtime_data.remote_ref = remote
    media = HomeKitTVMediaPlayer(entry)
    media.hass = hass
    media.async_write_ha_state = lambda: None
    entry.runtime_data.media_ref = media
    return accessory, conn, remote, media


async def settle():
    for _ in range(3):
        await asyncio.sleep(0)


# ─── Checks ───────────────────────────────────────────────────────────────────


async def main() -> None:
    print("\n1. Reading the TV")
    hass, entry = FakeHass(), make_entry()
    accessory, conn, remote, media = make_tv(hass, entry)
    check(
        "inputs read with their real numbers",
        entry.runtime_data.tv_inputs,
        {"TV": 3, "HDMI 2": 7, "Apple TV": 12},
    )
    check(
        "found without the unique_id too",
        read_tv_inputs(conn, None),
        {"TV": 3, "HDMI 2": 7, "Apple TV": 12},
    )

    # The TV hands the Apple TV's CEC slot to another device.
    for source in accessory.services.filter(service_type=ST.INPUT_SOURCE):
        if source.value(CT.CONFIGURED_NAME) == "Apple TV":
            source[CT.IDENTIFIER].value = 13
    check(
        "a renumbered input is found at its new number",
        remote.identifier_for_source("Apple TV"),
        13,
    )
    check(
        "a name the TV no longer lists gives nothing",
        remote.identifier_for_source("PortalTV"),
        None,
    )

    print("\n2. remote.send_command")
    rk = remote._acc.remote_key[1]
    ai = remote._acc.active_identifier[1]
    vol = remote._acc.volume[1]
    mute = remote._acc.mute[1]
    for command, want in (
        ("8", [(1, rk, 8)]),
        ("back", [(1, rk, 9)]),
        ("home", [(1, rk, 16)]),
        ("volume_up", [(1, vol, 0)]),
        ("mute_on", [(1, mute, True)]),
        ("input:apple tv", [(1, ai, 13)]),
        ("hdmi_7", [(1, ai, 7)]),
        ("nonsense", []),
    ):
        conn.writes.clear()
        await remote.async_send_command([command])
        await settle()
        check(f"{command!r}", conn.writes, want)

    print("\n3. Running inputs")
    hass.states.set("media_player.apple_tv", "on", source_list=["Netflix", "Music"])
    cases = (
        ({"name": "Apple TV", "source": "Apple TV"}, True, [(1, ai, 13)], []),
        ({"name": "Portal", "source": "PortalTV"}, False, [], []),
        (
            {
                "name": "Netflix",
                "source": "Apple TV",
                "target": "media_player.apple_tv",
                "action": "Netflix",
            },
            True,
            [(1, ai, 13)],
            [
                (
                    "media_player",
                    "select_source",
                    {"entity_id": "media_player.apple_tv", "source": "Netflix"},
                )
            ],
        ),
        (
            {"name": "Plex", "target": "media_player.apple_tv", "action": "com.plex"},
            True,
            [],
            [
                (
                    "media_player",
                    "play_media",
                    {
                        "entity_id": "media_player.apple_tv",
                        "media_content_id": "com.plex",
                        "media_content_type": "app",
                    },
                )
            ],
        ),
        (
            {"name": "Home", "target": "remote.bravia", "action": "Home"},
            True,
            [],
            [("remote", "send_command", {"entity_id": "remote.bravia", "command": "Home"})],
        ),
    )
    for item, want_ok, want_writes, want_calls in cases:
        conn.writes.clear()
        hass.services.calls.clear()
        ok = await media.async_run_input(item)
        check(f"{item['name']}: result", ok, want_ok)
        check(f"{item['name']}: TV writes", conn.writes, want_writes)
        check(f"{item['name']}: service calls", hass.services.calls, want_calls)

    print("\n4. The ⓘ button")
    entry.options = {
        OPT_INPUTS: [
            {"id": "a", "name": "TV", "source": "TV"},
            {"id": "b", "name": "HDMI 2", "source": "HDMI 2"},
        ]
    }
    for mode, presses, want in (
        (INFO_CYCLE, 1, 1),
        (INFO_DOUBLE, 1, 0),
        (INFO_DOUBLE, 2, 1),
        (INFO_OFF, 2, 0),
    ):
        entry.options[OPT_INFO_BUTTON] = mode
        media._last_info = 0.0
        media._last_cycle = 0.0
        conn.writes.clear()
        for _ in range(presses):
            media._info_pressed()
            await settle()
        check(f"{mode}, {presses} press(es) → {want} switch(es)", len(conn.writes), want)

    print("\n5. Upgrading older entries")
    v1 = make_entry(
        {
            "custom_inputs": [
                {"name": "Sky", "command_type": "hap", "command": "input_7"},
                {"name": "Bravia Home", "command_type": "remote", "command": "remote.bravia.Home"},
                {
                    "name": "ATV Netflix",
                    "command_type": "media_player_source",
                    "command": "media_player.apple_tv|Netflix|input_12",
                },
                {"name": "Broken", "command_type": "hap", "command": "?"},
            ],
            "homekit_inputs": ["Sky"],
            "debug_send": True,
        },
        version=1,
    )
    hass_up = FakeHass([v1])
    import custom_components.homekit_tv_remote.upgrade as upgrade

    upgrade._remove_old_entities = lambda hass, entry: None  # no registry here
    check("version 1 migrates", await async_migrate_entry(hass_up, v1), True)
    check("now version 3", v1.version, 3)
    check(
        "old keys gone, debug kept",
        sorted(v1.options),
        sorted(["inputs", "info_button", "debug_listen", "debug_send"]),
    )
    check(
        "unusable input dropped",
        [i["name"] for i in v1.options["inputs"]],
        ["Sky", "Bravia Home", "ATV Netflix"],
    )
    name_legacy_inputs(hass_up, v1, {"TV": 3, "HDMI 2": 7, "Apple TV": 13})
    check(
        "numbers become names; a lost number drops the TV switch only",
        [(i["name"], i.get("source")) for i in v1.options["inputs"]],
        [("Sky", "HDMI 2"), ("Bravia Home", None), ("ATV Netflix", None)],
    )

    print("\n6. Apple Home")

    def bridge(title, mode, include, in_data=False):
        settings = {"mode": mode, "filter": {"include_entities": include}}
        return SimpleNamespace(
            domain="homekit",
            title=title,
            entry_id=title,
            options={} if in_data else settings,
            data=settings if in_data else {},
        )

    for bridges, want in (
        ([], MISSING),
        ([bridge("Main", "bridge", ["media_player.sony_tv"])], BRIDGE_MODE),
        (
            [
                bridge("Main", "bridge", ["light.x"]),
                bridge("TV", "accessory", ["media_player.sony_tv"]),
            ],
            EXPOSED,
        ),
        ([bridge("New", "accessory", ["media_player.sony_tv"], in_data=True)], EXPOSED),
    ):
        status = bridge_status(FakeHass(bridges), "media_player.sony_tv")
        check(f"{[b.title for b in bridges]} → {want}", status.state, want)
    sent = make_entry()
    check("never sent → unknown", inputs_status(sent, ["A"]), UNKNOWN)
    sent.data["apple_home_inputs"] = ["A"]
    check("same list → current", inputs_status(sent, ["A"]), CURRENT)
    check("changed list → outdated", inputs_status(sent, ["A", "B"]), OUTDATED)


asyncio.run(main())
print(f"\n{'All checks passed.' if not FAILURES else f'{len(FAILURES)} FAILED'}")
raise SystemExit(1 if FAILURES else 0)
