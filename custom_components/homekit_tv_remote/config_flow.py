"""Setup and Configure dialogs.

Setup: pick the TV, name it, tick its inputs, read how to get it into Apple Home.
Configure: one menu with a live status line, then Inputs, Test, Apple Home and
Advanced. Every change is saved at once and the dialog stays open.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from . import slugify
from .apple_home import (
    BRIDGE_MODE,
    CURRENT,
    EXPOSED,
    OUTDATED,
    async_add_to_apple_home,
    async_update_apple_home,
    bridge_status,
    inputs_status,
)
from .const import (
    COMMAND_ALIASES,
    CONF_HK_ENTITY,
    CONF_TV_NAME,
    DATA_APPLE_HOME_INPUTS,
    DOMAIN,
    IN_ACTION,
    IN_ID,
    IN_NAME,
    IN_SOURCE,
    IN_TARGET,
    INFO_CYCLE,
    INFO_DOUBLE,
    INFO_OFF,
    OPT_INFO_BUTTON,
    OPT_INPUTS,
)
from .upgrade import CONFIG_VERSION

NO_SOURCE = "-"  # "don't switch the TV" in a TV-input dropdown
TEST_WAIT_SECONDS = 5.0  # how long the Test page waits for the TV to confirm
TV_ON_WAIT_SECONDS = 15.0  # how long it waits for the TV to switch on
KEY_NAMES = {number: name for name, number in reversed(COMMAND_ALIASES.items())}
# An empty HDMI-CEC slot ("HDMICEC 3"): a device that is off or absent. Not
# worth listing; the name changes to the device's own when it is switched on.
EMPTY_CEC_SLOT = re.compile(r"^HDMICEC \d+$")


def _new_id() -> str:
    return uuid4().hex[:8]


def _list_selector(options: list, multiple: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options, multiple=multiple, mode=selector.SelectSelectorMode.LIST
        )
    )


def _dropdown(options: list, custom_value: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            custom_value=custom_value,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _apps_of(hass, target: str) -> list[str]:
    """The apps or sources a media player target offers."""
    state = hass.states.get(target) if target.startswith("media_player.") else None
    return list(state.attributes.get("source_list") or []) if state else []


# ─── Setup ────────────────────────────────────────────────────────────────────


class HomeKitTVRemoteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pick the TV → name it → tick inputs → Apple Home."""

    VERSION = CONFIG_VERSION

    def __init__(self) -> None:
        self._hk_entity: str = ""
        self._name: str = ""
        self._inputs: list[dict[str, Any]] = []

    def _televisions(self) -> dict[str, str]:
        """TVs paired through HomeKit Device: entity_id → readable label."""
        ent_reg, dev_reg, area_reg = (
            er.async_get(self.hass),
            dr.async_get(self.hass),
            ar.async_get(self.hass),
        )
        tvs: dict[str, str] = {}
        for entry in ent_reg.entities.values():
            if entry.platform != "homekit_controller" or entry.domain != "media_player":
                continue
            device = dev_reg.async_get(entry.device_id) if entry.device_id else None
            area_id = entry.area_id or (device.area_id if device else None)
            area = area_reg.async_get_area(area_id) if area_id else None
            state = self.hass.states.get(entry.entity_id)
            parts = [
                (device.name_by_user or device.name) if device else entry.original_name,
                " ".join(p for p in (device.manufacturer, device.model) if p) if device else "",
                area.name if area else "",
            ]
            label = " · ".join(p for p in parts if p) or entry.entity_id
            if state is not None:
                now = state.state
                if source := state.attributes.get("source"):
                    now = f"{now}, {source}"
                label = f"{label} — {now}"
            tvs[entry.entity_id] = label
        return tvs

    def _suggested_name(self, entity_id: str) -> str:
        """'Sony TV' rather than 'TV' when the device name is generic."""
        ent = er.async_get(self.hass).async_get(entity_id)
        device = dr.async_get(self.hass).async_get(ent.device_id) if ent and ent.device_id else None
        name = (device.name_by_user or device.name) if device else "TV"
        if device and device.manufacturer and device.manufacturer.lower() not in name.lower():
            name = f"{device.manufacturer} {name}"
        return name or "TV"

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        tvs = self._televisions()
        if not tvs:
            return self.async_abort(reason="no_homekit_tv")
        if user_input is not None:
            self._hk_entity = user_input[CONF_HK_ENTITY]
            await self.async_set_unique_id(self._hk_entity)
            self._abort_if_unique_id_configured()
            return await self.async_step_name()
        options = [selector.SelectOptionDict(value=k, label=v) for k, v in tvs.items()]
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_HK_ENTITY, default=next(iter(tvs))): _list_selector(options)}
            ),
        )

    async def async_step_name(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._name = user_input[CONF_TV_NAME].strip() or "TV"
            return await self.async_step_inputs()
        return self.async_show_form(
            step_id="name",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TV_NAME, default=self._suggested_name(self._hk_entity)
                    ): selector.TextSelector()
                }
            ),
        )

    async def async_step_inputs(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        state = self.hass.states.get(self._hk_entity)
        sources = [
            s
            for s in (state.attributes.get("source_list") or [] if state else [])
            if not EMPTY_CEC_SLOT.match(s)
        ]
        on_screen = state.attributes.get("source") if state else None
        if user_input is not None or not sources:
            chosen = (user_input or {}).get("sources", [])
            self._inputs = [
                {IN_ID: _new_id(), IN_NAME: s, IN_SOURCE: s} for s in sources if s in chosen
            ]
            return await self.async_step_apple_home()
        options = [
            selector.SelectOptionDict(
                value=s, label=f"{s}  ·  on screen now" if s == on_screen else s
            )
            for s in sources
        ]
        return self.async_show_form(
            step_id="inputs",
            data_schema=vol.Schema(
                {vol.Optional("sources", default=[]): _list_selector(options, multiple=True)}
            ),
        )

    async def async_step_apple_home(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=self._name,
                data={CONF_HK_ENTITY: self._hk_entity, CONF_TV_NAME: self._name},
                options={OPT_INPUTS: self._inputs, OPT_INFO_BUTTON: INFO_CYCLE},
            )
        return self.async_show_form(
            step_id="apple_home",
            data_schema=vol.Schema({}),
            description_placeholders={"entity": f"media_player.{slugify(self._name)}"},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HomeKitTVOptionsFlow()


# ─── Configure ────────────────────────────────────────────────────────────────


class HomeKitTVOptionsFlow(OptionsFlow):
    """Status → Inputs · Test · Apple Home · Advanced."""

    def __init__(self) -> None:
        self._draft: dict[str, Any] = {}  # an app or command being added
        self._editing: str | None = None  # id of the input being edited
        self._note: str = ""  # one-line confirmation for the next page

    # ─── Reading ──────────────────────────────────────────────────────────────

    @property
    def _runtime(self):
        return getattr(self.config_entry, "runtime_data", None)

    @property
    def _media(self):
        return getattr(self._runtime, "media_ref", None)

    @property
    def _inputs(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self.config_entry.options.get(OPT_INPUTS, [])]

    @property
    def _media_entity_id(self) -> str:
        return self._runtime.media_entity_id

    def _tv_sources(self) -> dict[str, int]:
        """The TV's inputs right now: name → HomeKit number."""
        if (remote := getattr(self._runtime, "remote_ref", None)) is not None:
            return dict(remote.refresh_inputs())
        state = self.hass.states.get(self.config_entry.data[CONF_HK_ENTITY])
        names = list(state.attributes.get("source_list") or []) if state else []
        return {name: 0 for name in names}

    def _on_screen(self) -> str | None:
        media = self._media
        return media.tv_source if media else None

    def _describe(self, item: dict[str, Any]) -> str:
        """What an input does, in one line."""
        source, target = item.get(IN_SOURCE), item.get(IN_TARGET)
        if not target:
            return f"TV input {source}"
        action = str(item.get(IN_ACTION, ""))
        if target.startswith("remote.") and action.isdigit():
            # A bare HomeKit key number reads better as the key's name.
            action = KEY_NAMES.get(int(action), action)
        does = f"{action} on {target}"
        return f"{source}, then {does}" if source else does

    def _input_list_text(self) -> str:
        inputs = self._inputs
        if not inputs:
            return "_No inputs yet. Add the TV's inputs or an app below._"
        on_screen = self._on_screen()
        lines = []
        for number, item in enumerate(inputs, start=1):
            mark = (
                "  ◀ on screen"
                if (not item.get(IN_TARGET) and item.get(IN_SOURCE) == on_screen)
                else ""
            )
            lines.append(f"{number}. **{item[IN_NAME]}** — {self._describe(item)}{mark}")
        return "\n".join(lines)

    def _input_options(self) -> list[selector.SelectOptionDict]:
        return [
            selector.SelectOptionDict(value=item[IN_ID], label=f"{n}. {item[IN_NAME]}")
            for n, item in enumerate(self._inputs, start=1)
        ]

    def _source_names(self) -> list[str]:
        """The TV's inputs now, plus saved ones the TV doesn't list right now.

        A device on HDMI that is off loses its name on the TV, so a saved
        "Apple TV" must stay pickable while the Apple TV sleeps.
        """
        names = [n for n in self._tv_sources() if not EMPTY_CEC_SLOT.match(n)]
        for item in self._inputs:
            if (source := item.get(IN_SOURCE)) and source not in names:
                names.append(source)
        return names

    def _source_options(self, with_none: bool) -> list[selector.SelectOptionDict]:
        on_screen = self._on_screen()
        listed = self._tv_sources()
        options = (
            [selector.SelectOptionDict(value=NO_SOURCE, label="Don't switch")] if with_none else []
        )
        for name in self._source_names():
            label = name
            if name == on_screen:
                label = f"{name}  ·  on screen now"
            elif name not in listed:
                label = f"{name}  ·  not on the TV right now (device off?)"
            options.append(selector.SelectOptionDict(value=name, label=label))
        return options

    def _take_note(self) -> str:
        note, self._note = self._note, ""
        return f"\n\n✅ {note}" if note else ""

    # ─── Writing ──────────────────────────────────────────────────────────────

    @callback
    def _save(self, inputs: list[dict[str, Any]], note: str) -> None:
        """Save the inputs, show them in Home Assistant at once, confirm."""
        self.hass.config_entries.async_update_entry(
            self.config_entry, options={**self.config_entry.options, OPT_INPUTS: inputs}
        )
        if (media := self._media) is not None and media.hass is not None:
            media.async_write_ha_state()
        self._note = note

    def _name_taken(self, name: str, except_id: str | None = None) -> bool:
        return any(i[IN_NAME] == name and i[IN_ID] != except_id for i in self._inputs)

    # ─── Main menu ────────────────────────────────────────────────────────────

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._media is None:
            return self.async_abort(reason="not_loaded")
        hk = self.hass.states.get(self.config_entry.data[CONF_HK_ENTITY])
        power = "off" if hk is None or hk.state in ("off", "standby") else "on"
        if hk is None or hk.state in ("unavailable", "unknown"):
            power = "not reachable"
        on_screen = self._on_screen()
        screen = f"The TV is **{power}**" + (
            f", showing **{on_screen}**." if power == "on" and on_screen else "."
        )
        status = bridge_status(self.hass, self._media_entity_id)
        apple = {
            EXPOSED: "up to date"
            if inputs_status(self.config_entry, self._media.source_list) == CURRENT
            else "needs an update",
            BRIDGE_MODE: "no remote (bridge mode)",
        }.get(status.state, "not added yet")
        return self.async_show_menu(
            step_id="init",
            menu_options=["inputs", "test", "apple_home", "advanced"],
            description_placeholders={
                "tv": self.config_entry.data.get(CONF_TV_NAME, self.config_entry.title),
                "screen": screen,
                "count": str(len(self._inputs)),
                "apple": apple,
            },
        )

    # ─── Inputs ───────────────────────────────────────────────────────────────

    async def async_step_inputs(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = ["add_tv_inputs", "add_app"]
        if self._inputs:
            options += ["edit", "move", "remove"]
        return self.async_show_menu(
            step_id="inputs",
            menu_options=[*options, "init"],
            description_placeholders={"list": self._input_list_text() + self._take_note()},
        )

    async def async_step_add_tv_inputs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Tick the TV's own inputs. Unticking removes them."""
        inputs = self._inputs
        tv_only = {i[IN_SOURCE]: i for i in inputs if i.get(IN_SOURCE) and not i.get(IN_TARGET)}
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = list(user_input.get("sources", []))
            if any(s not in tv_only and self._name_taken(s) for s in chosen):
                errors["base"] = "name_taken"
            else:
                kept = [i for i in inputs if i.get(IN_TARGET) or i.get(IN_SOURCE) in chosen]
                added = [
                    {IN_ID: _new_id(), IN_NAME: s, IN_SOURCE: s} for s in chosen if s not in tv_only
                ]
                self._save(kept + added, f"{len(chosen)} TV input(s) in the list.")
                return await self.async_step_inputs()
        return self.async_show_form(
            step_id="add_tv_inputs",
            data_schema=vol.Schema(
                {
                    vol.Optional("sources", default=list(tv_only)): _list_selector(
                        self._source_options(with_none=False), multiple=True
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_add_app(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add an app or command, step 1: name, device, TV input."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input["name"].strip()
            if self._name_taken(name):
                errors["name"] = "name_taken"
            else:
                self._draft = {
                    IN_ID: _new_id(),
                    IN_NAME: name,
                    IN_TARGET: user_input["target"],
                }
                if (source := user_input.get("source", NO_SOURCE)) != NO_SOURCE:
                    self._draft[IN_SOURCE] = source
                return await self.async_step_add_app_action()
        schema = vol.Schema(
            {
                vol.Required("name"): selector.TextSelector(),
                vol.Required("target"): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain=["media_player", "remote"],
                        exclude_entities=[
                            self._media_entity_id,
                            self._runtime.remote_entity_id,
                        ],
                    )
                ),
                vol.Optional("source", default=NO_SOURCE): _dropdown(
                    self._source_options(with_none=True)
                ),
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="add_app", data_schema=schema, errors=errors)

    async def async_step_add_app_action(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add an app or command, step 2: what to send, picked from the device."""
        target = self._draft[IN_TARGET]
        if user_input is not None:
            self._draft[IN_ACTION] = str(user_input["action"]).strip()
            name = self._draft[IN_NAME]
            self._save([*self._inputs, self._draft], f"Added {name}. Try it under Test.")
            self._draft = {}
            return await self.async_step_inputs()
        apps = _apps_of(self.hass, target)
        field = _dropdown(apps, custom_value=True) if apps else selector.TextSelector()
        return self.async_show_form(
            step_id="add_app_action",
            data_schema=vol.Schema({vol.Required("action"): field}),
            description_placeholders={"target": target},
        )

    async def async_step_edit(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._editing = user_input["input"]
            return await self.async_step_edit_input()
        return self.async_show_form(
            step_id="edit",
            data_schema=vol.Schema({vol.Required("input"): _dropdown(self._input_options())}),
        )

    async def async_step_edit_input(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        inputs = self._inputs
        item = next((i for i in inputs if i[IN_ID] == self._editing), None)
        if item is None:
            return await self.async_step_inputs()
        is_app = bool(item.get(IN_TARGET))
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input["name"].strip()
            if self._name_taken(name, except_id=item[IN_ID]):
                errors["name"] = "name_taken"
            else:
                item[IN_NAME] = name
                source = user_input.get("source", NO_SOURCE)
                if source == NO_SOURCE:
                    item.pop(IN_SOURCE, None)
                else:
                    item[IN_SOURCE] = source
                if is_app:
                    item[IN_TARGET] = user_input["target"]
                    item[IN_ACTION] = str(user_input["action"]).strip()
                self._save(
                    [item if i[IN_ID] == item[IN_ID] else i for i in inputs],
                    f"Saved {name}.",
                )
                return await self.async_step_inputs()

        fields: dict[Any, Any] = {
            vol.Required("name", default=item[IN_NAME]): selector.TextSelector()
        }
        if is_app:
            apps = _apps_of(self.hass, item[IN_TARGET])
            fields[vol.Required("target", default=item[IN_TARGET])] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["media_player", "remote"])
            )
            fields[vol.Required("action", default=item.get(IN_ACTION, ""))] = (
                _dropdown(apps, custom_value=True) if apps else selector.TextSelector()
            )
        fields[vol.Required("source", default=item.get(IN_SOURCE) or NO_SOURCE)] = _dropdown(
            self._source_options(with_none=is_app)
        )
        return self.async_show_form(
            step_id="edit_input" if is_app else "edit_tv_input",
            data_schema=vol.Schema(fields),
            errors=errors,
        )

    async def async_step_edit_tv_input(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_edit_input(user_input)

    async def async_step_move(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Put one input at a new place in the ⓘ order."""
        inputs = self._inputs
        if user_input is not None:
            item = next(i for i in inputs if i[IN_ID] == user_input["input"])
            inputs.remove(item)
            position = min(max(int(user_input["position"]), 1), len(inputs) + 1)
            inputs.insert(position - 1, item)
            self._save(inputs, f"Moved {item[IN_NAME]} to {position}.")
            return await self.async_step_inputs()
        return self.async_show_form(
            step_id="move",
            data_schema=vol.Schema(
                {
                    vol.Required("input"): _dropdown(self._input_options()),
                    vol.Required("position", default=1): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1,
                            max=max(len(inputs), 1),
                            step=1,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
            description_placeholders={"list": self._input_list_text()},
        )

    async def async_step_remove(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            gone = set(user_input.get("inputs", []))
            self._save(
                [i for i in self._inputs if i[IN_ID] not in gone],
                f"Removed {len(gone)} input(s)." if gone else "",
            )
            return await self.async_step_inputs()
        return self.async_show_form(
            step_id="remove",
            data_schema=vol.Schema(
                {
                    vol.Optional("inputs", default=[]): _list_selector(
                        self._input_options(), multiple=True
                    )
                }
            ),
        )

    # ─── Test ─────────────────────────────────────────────────────────────────

    async def async_step_test(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Run any input and report what the TV did."""
        inputs = self._inputs
        options = [
            selector.SelectOptionDict(value=i[IN_ID], label=f"{i[IN_NAME]} — {self._describe(i)}")
            for i in inputs
        ]
        listed = {i[IN_SOURCE] for i in inputs if i.get(IN_SOURCE) and not i.get(IN_TARGET)}
        options += [
            selector.SelectOptionDict(
                value=f"tv:{name}", label=f"TV input {name} (not in your list)"
            )
            for name in self._source_names()
            if name not in listed
        ]
        result = "Pick an input and press Submit. The TV switches, nothing is saved."
        if user_input is not None:
            choice = user_input["input"]
            if choice.startswith("tv:"):
                item = {IN_NAME: choice[3:], IN_SOURCE: choice[3:]}
            else:
                item = next((i for i in inputs if i[IN_ID] == choice), {})
            result = await self._run_test(item)
        schema = vol.Schema({vol.Required("input"): _dropdown(options)})
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(
            step_id="test", data_schema=schema, description_placeholders={"result": result}
        )

    async def _run_test(self, item: dict[str, Any]) -> str:
        media = self._media
        hk_id = self.config_entry.data[CONF_HK_ENTITY]
        hk = self.hass.states.get(hk_id)
        source = item.get(IN_SOURCE)
        if source and (hk is None or hk.state in ("off", "standby")):
            # Inputs switch only while the TV is on: switch it on first.
            await media.async_turn_on()
            for _ in range(int(TV_ON_WAIT_SECONDS * 4)):
                await asyncio.sleep(0.25)
                hk = self.hass.states.get(hk_id)
                if hk is not None and hk.state not in ("off", "standby"):
                    break
            else:
                return "⚠️ The TV did not switch on, so the input could not be tested."
        try:
            sent = await media.async_run_input(item, blocking=True)
        except Exception as err:
            return f"❌ {item.get(IN_NAME)} failed: {err}"
        if not sent:
            return (
                f"❌ The TV has no input called {source} right now. "
                "If it is a device on HDMI, switch that device on."
                if source
                else f"❌ {item.get(IN_NAME)} could not be sent. The log has the reason."
            )
        if not source:
            return f"✅ Sent {item.get(IN_ACTION)} to {item.get(IN_TARGET)}."
        for _ in range(int(TEST_WAIT_SECONDS * 4)):
            hk = self.hass.states.get(hk_id)
            if hk is not None and hk.attributes.get("source") == source:
                slot = self._tv_sources().get(source)
                extra = f", then sent {item.get(IN_ACTION)}" if item.get(IN_TARGET) else ""
                return f"✅ The TV is on {source} (HomeKit input {slot}){extra}."
            await asyncio.sleep(0.25)
        now = hk.attributes.get("source") if hk else None
        return f"⚠️ Sent, but the TV still shows {now or 'nothing'}, not {source}."

    # ─── Apple Home ───────────────────────────────────────────────────────────

    async def async_step_apple_home(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entity = self._media_entity_id
        status = bridge_status(self.hass, entity)
        if status.state == EXPOSED:
            fresh = inputs_status(self.config_entry, self._media.source_list)
            text = (
                f"✅ **{entity}** is in HomeKit Bridge **{status.bridge_title}**, "
                "in accessory mode: the iOS remote is available.\n\n"
                + {
                    CURRENT: "Apple Home has your current inputs.",
                    OUTDATED: "⚠️ Your inputs changed since Apple Home last got them. Update it.",
                }.get(fresh, "Update Apple Home once to be sure it has your current inputs.")
            )
            options = ["apple_update", "init"]
        elif status.state == BRIDGE_MODE:
            text = (
                f"⚠️ **{entity}** is in HomeKit Bridge **{status.bridge_title}**, but in "
                "bridge mode: Apple Home shows it without the remote.\n\n"
                f"Add a separate HomeKit Bridge in **accessory mode** with only **{entity}**, "
                "and leave it out of the other bridge."
            )
            options = ["init"]
        else:
            text = (
                f"**{entity}** is not in Apple Home yet.\n\n"
                "**Add to Apple Home** gives it its own HomeKit Bridge in accessory mode. "
                "Then, in the Home app: **+ → Add Accessory**, and scan the code shown in "
                "Home Assistant's notifications."
            )
            options = ["apple_add", "init"]
        return self.async_show_menu(
            step_id="apple_home",
            menu_options=options,
            description_placeholders={"status": text + self._take_note()},
        )

    async def async_step_apple_add(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entity = self._media_entity_id
        if await async_add_to_apple_home(self.hass, entity):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, DATA_APPLE_HOME_INPUTS: self._media.source_list},
            )
            self._note = (
                "Added. The pairing code is in Home Assistant's notifications: "
                "in the Home app, + → Add Accessory, and scan it."
            )
        else:
            self._note = "Adding failed. The log has the reason."
        return await self.async_step_apple_home()

    async def async_step_apple_update(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        ok = await async_update_apple_home(
            self.hass, self.config_entry, self._media_entity_id, self._media.source_list
        )
        self._note = (
            "Apple Home updated. Close the Home app fully and open it again to see it."
            if ok
            else "Updating failed. The log has the reason."
        )
        return await self.async_step_apple_home()

    # ─── Advanced ─────────────────────────────────────────────────────────────

    async def async_step_advanced(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                options={**self.config_entry.options, OPT_INFO_BUTTON: user_input["info_button"]},
            )
            return await self.async_step_init()
        return self.async_show_form(
            step_id="advanced",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "info_button",
                        default=self.config_entry.options.get(OPT_INFO_BUTTON, INFO_CYCLE),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[INFO_CYCLE, INFO_DOUBLE, INFO_OFF],
                            mode=selector.SelectSelectorMode.LIST,
                            translation_key="info_button",
                        )
                    )
                }
            ),
        )
