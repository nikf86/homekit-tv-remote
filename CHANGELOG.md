# Changelog

## 3.0.1

- **Configure** showed a translation error as its title. It is now titled *Configure* and opens with the TV's name.
- **Status line:** a TV that is off now reads *The TV is off.* instead of *showing —*.
- **README:** shows how the parts fit together, what HomeKit Device means for Homebridge users, and real Configure screenshots.

## 3.0.0

A redesign around a simple setup and a Configure dialog that shows what is going on.

- **Setup in four steps:** pick the TV (with its room and what it is showing), name it, tick its inputs, and how to add it to Apple Home.
- **Configure** opens on a status line: power, the input on screen, how many inputs, whether Apple Home is up to date.
- **Inputs:** one list in ⓘ order, each line saying what it does. Add TV inputs, add an app or command in two steps (apps picked from the device's own list), edit any input, move it to a position, remove.
- **Test:** runs any input and reports what the TV actually did.
- **Apple Home:** shows whether the remote is in Control Center; *Add to Apple Home* creates the TV's own HomeKit Bridge in accessory mode; *Update Apple Home* restarts only that bridge.
- **Advanced:** ⓘ steps through inputs on every press, on a double press, or not at all.
- **Inputs follow the TV.** TV inputs are found by name at the moment of switching, so a TV that renumbers its HDMI-CEC inputs is always switched correctly. An input the TV does not list right now is never guessed.
- **No duplicates.** The TV's own HomeKit Device entities are hidden when the integration is set up and shown again when it is deleted.
- **Updating from any earlier version** keeps your inputs and removes what older versions left behind.
