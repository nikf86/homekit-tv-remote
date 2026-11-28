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

- **The iOS remote in Control Center:** D-pad, select, back, play/pause, volume.
- **ⓘ steps through your inputs.** Apple's remote has no input button, so ⓘ becomes one.
- **Inputs can be anything:** a TV input, an app on your Apple TV, or a command for another device.
- **Inputs that stay right** when the TV renumbers its HDMI inputs.
- **Local and fast:** commands go straight to the TV over HomeKit.

## How it fits together

```
TV ─▶ HomeKit Device ─▶ HomeKit TV Remote ─▶ HomeKit Bridge ─▶ Control Center
      (in HA)           (this integration)   (in HA)           (iPhone, iPad)
```

The TV can come from anywhere that speaks HomeKit: built in, or a plugin in Homebridge.
Home Assistant pairs with it through **[HomeKit Device](https://www.home-assistant.io/integrations/homekit_controller/)**.
This integration takes that TV over, so it shows up once in Home Assistant, and sends it back out to Apple Home with your inputs.

## You need

- Home Assistant 2026.3 or newer.
- The TV added to Home Assistant under **HomeKit Device**. It must show up there as a TV (`media_player`).

## Install

**HACS:** add `https://github.com/nikf86/homekit-tv-remote` as a custom repository (type *Integration*), install, restart Home Assistant.

**Manually:** copy `custom_components/homekit_tv_remote` into `config/custom_components`, restart.

**Updating:** install over the old version and restart. Inputs carry over, and anything older versions left behind is removed.

## Set up

**Settings → Devices & services → Add integration → HomeKit TV Remote**

1. **Pick your TV.** Each TV is listed with its room and what it is showing.
2. **Name it.** `Sony TV` gives `media_player.sony_tv` and `remote.sony_tv`.
3. **Tick your inputs.** The names come from the TV.
4. **Add it to Apple Home:** **Configure → Apple Home → Add to Apple Home**. In the Home app, tap **+ → Add Accessory** and scan the code from Home Assistant's notifications.

The TV's HomeKit Device entities are now hidden, so the TV doesn't appear twice. They are hidden, not disabled, and still work. Deleting this integration shows them again.

## Configure

**Settings → Devices & services → HomeKit TV Remote → ⚙️.** Every change applies at once.

<p align="center">
  <img src="https://raw.githubusercontent.com/nikf86/homekit-tv-remote/main/docs/img/configure.png" width="820" alt="Configure, the input list, and Test">
</p>

| | |
|---|---|
| **Inputs** | Your list, in ⓘ order. Add TV inputs, add an app or command, edit, reorder, remove. |
| **Test** | Runs any input, switching the TV on first if needed, and says what the TV did. Nothing is saved. |
| **Apple Home** | Shows whether the remote is in Control Center. *Add to Apple Home* sets it up; *Update Apple Home* sends a changed input list. |
| **Advanced** | What ⓘ does: next input on every press, only on a double press, or nothing. |

**Adding an app** takes two steps: name it and pick the device and the TV input it is on (for example *Netflix*, your Apple TV, *HDMI 2*), then pick the app from that device's list or type a command.

**When an HDMI device is off,** the TV may stop listing its input. Your saved input stays, marked *not on the TV right now*, and switching to it does nothing until the TV lists it again. The integration never guesses, so the TV never jumps to the wrong device.

## Entities

| Entity | |
|---|---|
| `media_player.<name>` | The TV. Your inputs are its sources. This is what Apple Home gets. |
| `remote.<name>` | Every command, for automations. |
| **Next input** | Same as ⓘ. |
| **Update Apple Home** | Same as in Configure. |
| **Debug listen / Debug send** | Log what is read from, or sent to, the TV. |

## Commands

<p align="center">
  <img src="https://raw.githubusercontent.com/nikf86/homekit-tv-remote/main/docs/img/hap_remote.png" width="520" alt="Every command, on the remote">
</p>

`remote.send_command` takes the names or numbers above, and `input:<name>` to switch input. A list is sent in order, with `delay_secs` between commands:

```yaml
action: remote.send_command
target: { entity_id: remote.sony_tv }
data:
  command: [home, down, down, select]
  delay_secs: 0.3
```

## Troubleshooting

- **No remote in Control Center:** Configure → Apple Home says what is missing.
- **Apple Home shows old inputs:** Configure → Apple Home → Update Apple Home, then close the Home app fully and reopen it.
- **An input does nothing:** run it in Configure → Test, which says why.
- **More detail:** turn on *Debug send*. Every command is logged, tagged `[HOMEKIT_TV_SEND]`.

<p align="center">
  <a href="https://www.paypal.com/donate?business=nikfam86%40gmail.com&item_name=HomeKit+TV+Remote"><img src="https://img.shields.io/badge/Donate-PayPal-0070ba?logo=paypal&logoColor=white" alt="Donate"></a>
</p>
