# How it works

One section per thing the integration does. Diagrams render on GitHub.

| File | Does |
|---|---|
| `__init__.py` | Setup; hides the TV device's own entities once; shows them again on delete |
| `config_flow.py` | Setup steps and the Configure dialog |
| `remote.py` | Every command to the TV; reads the TV's inputs |
| `media_player.py` | The TV in Apple Home; runs inputs; the ⓘ button |
| `apple_home.py` | HomeKit Bridge status, adding and updating |
| `upgrade.py` | One-time upgrade of entries from older versions |
| `button.py`, `switch.py` | Next input, Update Apple Home; two debug logs |

**The rule:** the TV is written to, never asked. Its state comes from its HomeKit Device media player; its input names and numbers from the accessory data homekit_controller keeps in memory.

---

## 1. Start

```mermaid
flowchart TD
    A[Home Assistant loads the entry] --> B{Config version<br/>older than 3?}
    B -->|yes| U[upgrade.py: convert inputs,<br/>remove old entities]
    B -->|no| C
    U --> C[Entity IDs from the TV's name]
    C --> D{TV device entities<br/>hidden before?}
    D -->|no| E[Hide them, remember it]
    D -->|yes| F
    E --> F[remote.py: find the TV's<br/>HomeKit characteristics]
    F --> G[Read the TV's inputs by name and number]
    G --> H[Inputs saved as a bare number<br/>get the TV's name for it]
    H --> I[Create remote, media player,<br/>buttons, switches]
```

## 2. Running an input

Every way in ends here: ⓘ, Next input, the media player's source list, Test.

```mermaid
flowchart TD
    A[Input] --> B{TV input set?}
    B -->|yes| C[Look up its number now]
    C --> D{The TV lists it?}
    D -->|no| X[Warn, switch nothing]
    D -->|yes| E[Write ActiveIdentifier]
    B -->|no| F
    E --> F{Device set?}
    F -->|no| Z[Done]
    F -->|remote| R[remote.send_command]
    F -->|media player| M{App in its source list?}
    M -->|yes| S[select_source]
    M -->|no| P[play_media]
```

Looking the number up at the moment of switching matters because a TV hands its HDMI-CEC slots to whichever device is present: *Apple TV* can be slot 8 today and slot 9 tomorrow, and absent while the Apple TV sleeps.

## 3. The ⓘ button

```mermaid
flowchart LR
    A[ⓘ pressed] --> B{Advanced setting}
    B -->|every press| C[Next input]
    B -->|double press| D{Second press<br/>within 1.5 s?}
    D -->|yes| C
    D -->|no| W[Wait for it]
    B -->|off| N[Nothing]
```

The next input is counted from the one on screen, unless ⓘ was pressed in the last 4 seconds; then it counts on from the last press, so quick presses never repeat an input.

## 4. Configure

```mermaid
flowchart TD
    M[Status line + menu] --> I[Inputs]
    M --> T[Test]
    M --> A[Apple Home]
    M --> V[Advanced]
    I --> I1[TV inputs] & I2[App or command:<br/>name, device, TV input → app] & I3[Edit] & I4[Change the order] & I5[Remove]
    I1 & I2 & I3 & I4 & I5 --> I
    T --> T1[Run, wait up to 5 s,<br/>report what the TV shows] --> T
    A --> A1[Add to Apple Home] & A2[Update Apple Home] --> A
```

Every change is saved at once and the media player publishes its new source list straight away. The dialog stays open.

## 5. Apple Home

- **Status:** the HomeKit Bridge entries are searched for one whose filter includes the media player. Accessory mode means the remote works; bridge mode means Apple Home shows the TV without a remote.
- **Add to Apple Home:** starts the same HomeKit Bridge step Home Assistant uses for TVs itself, creating a bridge in accessory mode with only this media player. The pairing code appears in Home Assistant's notifications.
- **Up to date:** the input list Apple Home last received is stored; when the media player's list differs, Apple Home needs an update.
- **Update Apple Home:** reloads only the bridge holding this TV.

## 6. Deleting the integration

The TV device's entities that this integration hid are shown again. Entities the user hid stay hidden.
