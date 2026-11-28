<p align="center">
  <img src="https://raw.githubusercontent.com/nikf86/homekit-tv-remote/main/custom_components/homekit_tv_remote/brand/icon.png" width="120" alt="HomeKit TV Remote">
</p>

<h1 align="center">HomeKit TV Remote</h1>

<p align="center">
  Your HomeKit TV as a full remote in Home Assistant, and in Control Center on every Apple device.
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-orange.svg" alt="HACS"></a>
  <a href="https://github.com/nikf86/homekit-tv-remote/releases"><img src="https://img.shields.io/github/release/nikf86/homekit-tv-remote.svg" alt="Release"></a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/nikf86/homekit-tv-remote/main/docs/img/info-cycles-inputs.png" width="820" alt="The iOS remote, and ⓘ stepping through your inputs">
</p>

## What you get

- **The iOS remote in Control Center** for your TV: D-pad, select, back, play/pause, volume.
- **ⓘ steps through your inputs.** Apple's remote has no input button, so ⓘ becomes one.
- **Inputs that can be anything:** the TV's own inputs, an Apple TV app, a command for another device.
- **Fast and local.** Commands go straight to the TV over HomeKit, the same way an iPhone sends them.

## You need

- Home Assistant 2026.3 or newer.
- Your TV paired with Home Assistant through **[HomeKit Device](https://www.home-assistant.io/integrations/homekit_controller/)**.

## Install

**HACS:** add `https://github.com/nikf86/homekit-tv-remote` as a custom repository (type *Integration*), install, restart Home Assistant.

**Manually:** copy `custom_components/homekit_tv_remote` into your `config/custom_components`, restart.

Updating from an older version? Just install over it. Your inputs carry over, and anything old versions left behind is cleaned up.

## Set up (2 minutes)

**Settings → Devices & services → Add integration → HomeKit TV Remote**

1. **Pick your TV.** The list shows each TV with its room and what it is showing right now.
2. **Name it.** `Sony TV` becomes `media_player.sony_tv` and `remote.sony_tv`.
3. **Tick your inputs.** The names come from the TV.
4. **Done.** Then open **Configure → Apple Home → Add to Apple Home**, and in the Home app tap **+ → Add Accessory** and scan the code from Home Assistant's notifications.

The TV's own HomeKit Device entities are hidden, so the TV doesn't appear twice. Hidden, not disabled: they keep working. Deleting this integration shows them again.

## Configure

**Settings → Devices & services → HomeKit TV Remote → Configure.** Every change applies at once.

The first screen tells you where things stand:

> **Sony TV** · The TV is **on**, showing **Apple TV**
> **3** inputs · Apple Home: **up to date**

| | |
|---|---|
| **Inputs** | Your list, in ⓘ order, with what each input does. Add TV inputs, add an app or command, edit, change the order, remove. |
| **Test** | Pick any input. The TV switches on if needed, runs it, and the page says what happened: *✅ The TV is on Apple TV*, or *⚠️ the TV still shows PortalTV*. Nothing is saved. |
| **Apple Home** | Whether the remote is in Control Center. *Add to Apple Home* sets it up; *Update Apple Home* sends a changed input list. |
| **Advanced** | What ⓘ does: next input on every press, only on a double press, or nothing. |

### Adding an app or command

Two short steps:

1. **Name, device, TV input.** For example *Netflix*, your Apple TV, and the input the Apple TV is on.
2. **App or command.** Picked from the device's own list of apps; typing a command works too.

A media player opens the app (`select_source` when the app is in its list, `play_media` otherwise). A remote gets `remote.send_command`.

### When an HDMI device is off

A TV names an input after the device on it, like *Apple TV*. When that device is off, the TV may list the input as an empty slot instead. Your saved inputs stay in the lists, marked *not on the TV right now*, and switching to one simply waits until the TV lists it again. The integration never guesses a slot, so the TV never jumps to the wrong device.

## Entities

| Entity | |
|---|---|
| `media_player.<name>` | The TV as Apple Home sees it. Your inputs are its sources. |
| `remote.<name>` | Every command, for automations. |
| **Next input** | Same as ⓘ. |
| **Update Apple Home** | Same as in Configure. |
| **Debug listen / Debug send** | Log what is read from, or sent to, the TV. |

## Commands

<p align="center">
  <img src="https://raw.githubusercontent.com/nikf86/homekit-tv-remote/main/docs/img/hap_remote.png" width="520" alt="Commands">
</p>

`remote.send_command` accepts names or numbers:

| Command | Does |
|---|---|
| `up` `down` `left` `right` `select` | D-pad |
| `back` `exit` `home` `settings` `info` | Navigation (`home`, `settings` work on Sony) |
| `play_pause` `rewind` `fast_forward` `next_track` `previous_track` | Playback |
| `volume_up` `volume_down` `mute` `mute_on` `mute_off` | Sound |
| `input:Apple TV` | Switch input by name |

Power is `remote.turn_on` / `remote.turn_off`. A list of commands is sent in order; `delay_secs` sets the pause between them.

```yaml
- action: remote.send_command
  target: { entity_id: remote.sony_tv }
  data:
    command: ["home", "down", "down", "select"]
    delay_secs: 0.3
```

## Troubleshooting

- **No remote in Control Center:** Configure → Apple Home says what is missing.
- **Apple Home shows old inputs:** Configure → Apple Home → Update Apple Home, then close the Home app fully and reopen it.
- **An input does nothing:** run it under Configure → Test, which says why.
- **More detail:** turn on *Debug send*; every command shows in the log, tagged `[HOMEKIT_TV_SEND]`.

<p align="center">
  <a href="https://www.paypal.com/donate?business=nikfam86%40gmail.com&item_name=HomeKit+TV+Remote"><img src="https://img.shields.io/badge/Donate-PayPal-0070ba?logo=paypal&logoColor=white" alt="Donate"></a>
</p>
