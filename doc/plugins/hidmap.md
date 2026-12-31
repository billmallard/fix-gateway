# hidmap Plugin

Drives FIX keys from a plain USB HID control: a simulator knob, button box or
switch panel that Linux reads with no vendor driver. A YAML **profile** says
which device to open and what each part of its input report writes, so a new
control needs a profile, not a plugin. The plugin reads the device through
Linux `hidraw` and needs no extra package.

**Proven with a virtual device only.** The tests and the bench run use a
virtual HID panel made with Linux `uhid` (`tools/hidmap_virtual_panel.py`).
No real controller has been tried with this plugin yet. Expect a real device
to need its profile adjusted after a look at `fixgw-hidmap dump`.

It is input only: it sends no output reports, so it drives no lamps or
backlight. The Knobster, which is not a HID device, keeps its own plugin.

## What it never does

- It opens only the device its profile names, by vendor and product ID (and
  serial number or interface, if given). A keyboard or mouse is never opened.
- It writes only the keys its profile names. Two entries that write the same
  key are a start-up error: one key, one writer.

Reading through `hidraw` does not take the device away from the kernel. If the
device also presents itself as a keyboard, its keys still type into the
desktop. Joysticks and button boxes generally present as joysticks, which the
pyEfis kiosk ignores.

## Install

1. Find the device: `fixgw-hidmap list` (or `python3 -m
   fixgw.plugins.hidmap.dump list`) prints each hidraw node with its
   vendor:product ID, interface, serial and name.
2. Access without sudo: hidraw nodes are root-only. Copy
   `extras/udev/70-hidmap.rules.example` to
   `/etc/udev/rules.d/70-hidmap.rules`, put your device's ID in it as its header
   describes, reload udev and replug the device. The fixgw user must be in
   `plugdev`. Without the rule the plugin logs `permission denied opening
   /dev/hidrawN` and keeps retrying.
3. Write a profile (below), say in `~/makerplane/fixgw/config/hidmap/`, and
   point the plugin at it in `connections/hidmap.yaml.custom`:

   ```yaml
   hidmap:
     profile: "{CONFIG}/hidmap/my_panel.yaml"
   ```

4. Enable it in `preferences.yaml.custom`:

   ```yaml
   enabled:
     HIDMAP: true
   ```

A second device is a second entry in `connections/hidmap.yaml` with its own
name and profile (the file has a commented example).

## Finding the fields: `fixgw-hidmap dump`

```
fixgw-hidmap dump 1209:0001
reading /dev/hidraw3; Ctrl-C to stop
    0.512  2 bytes: 00 04  | first report
    1.020  2 bytes: 01 04  | byte 0 bit 0 0->1
    1.071  2 bytes: 00 04  | byte 0 bit 0 1->0
    2.330  2 bytes: 00 05  | byte 1 bit 0 0->1
```

Each report is printed in hex with the bits that changed since the last
report, as the byte and bit numbers a profile uses. Turn one control at a time
and note where it lands. Add `--numbered` if the device numbers its reports
(the first byte is then the report ID). With `--profile my_panel.yaml` it also
prints the writes the profile would make, and the reason for any report it
would drop. Nothing is written to the gateway. `dump` can read a device while
the gateway is reading it too. Without the udev rule it needs sudo.

## Profile format

The shipped `config/hidmap/virtual_panel.yaml` is a worked example.

```yaml
device:
  vendor_id: 0x1209
  product_id: 0x0001
  # serial: "A1B2"     # optional; the plugin's serial: option overrides it
  # interface: 0       # optional; one interface of a composite device
reports:
  - id: 0              # the report ID; 0 when the device does not number them
    size: 2            # bytes in the report, after the report ID
    entries:
      - encoder: ENC3  # the FIX key
        byte: 0
        bits: 8
      - button: BTN3
        byte: 1
        bit: 0
      - selector: ANLG1
        byte: 1
        bit: 2
        bits: 3
        positions: {1: 0.0, 2: 0.5, 4: 1.0}
```

A field starts at `bit` (0 to 7, default 0) of `byte`, counted after the report
ID, and runs for `bits` bits, little-endian across bytes, as HID lays them out.

| Entry | Options | Writes |
|---|---|---|
| `encoder: KEY` | `byte`, `bit`, `bits` (8), `signed` (true), `scale` (1), `direction` (1 or -1) | the field's value times scale times direction, in each report where it is not zero: a relative step, as pyEfis reads its `encoder` key |
| `button: KEY` | `byte`, `bit`, `long_press_key`, `long_press_time` (1.0 s) | `True` when the bit goes to 1, `False` when it goes to 0. With `long_press_key`, a press held at least `long_press_time` pulses that key `True` then `False` on release. The press itself has already gone to the button's key |
| `selector: KEY` | `byte`, `bit`, `bits` (8), `signed` (false), `positions` | the value `positions` gives for the field's value, when it changes. A field value with no position (a rotary switch between detents) writes nothing. For a switch wired as one bit per position, the positions are 1, 2, 4, ... A two-way toggle is a 1-bit selector, `{0: false, 1: true}` |

Buttons start released, so one held when the device connects writes `True`. A
selector publishes its position from the first report.

### Checked at start-up

The gateway refuses to load the plugin, and says why with the profile's file
and line, when:

- a key is not in the FIX database,
- a field runs past the end of its report, or a selector position cannot occur
  in its field,
- two entries write the same key (a long-press key counts),
- an option is misspelt, a report ID repeats, or ID 0 sits beside numbered
  reports.

For example: `my_panel.yaml line 14: BTN3 is already written by the entry on
line 9; one key, one writer`.

## Unplug, replug and bad reports

When the device goes away the plugin writes `False` to every button that was
held, with no long press, closes the device, and looks for it again every
`reconnect_interval` seconds. It needs no restart when the device returns.

A report that is not the size the profile gives, or has a report ID the profile
does not describe, is dropped and counted. A short report may never get that far: the
Beelink's kernel (7.0) drops a report shorter than the device's descriptor
says, and logs `Event data for report 0 was too short` in `dmesg`. A report
that is too long, or a profile `size` that does not match the device, reaches
the plugin and is dropped there. `fixgwc status` shows `Connected`,
`Device`, `Connections`, `Reports`, `Dropped reports`, `Last drop` (the reason
for the last one), `Writes` and `Last error`.

## Options

| Option | Default | |
|---|---|---|
| `profile` | `{CONFIG}/hidmap/virtual_panel.yaml` | the device's profile |
| `serial` | unset | only the unit with this serial number |
| `reconnect_interval` | `2.0` | seconds between searches for the device |
| `read_timeout` | `0.1` | seconds a read waits, which bounds how long `stop` takes |

If several hidraw nodes match (a composite device, or two of the same
device), the plugin uses the first and logs them all. Set `serial` or
`interface` to choose.

## The virtual test panel

`tools/hidmap_virtual_panel.py` creates a HID device with Linux `uhid`: a dial,
two buttons and a three-position selector, as `virtual_panel.yaml`
describes. It needs write access to `/dev/uhid` (root, as a rule) and reads
commands from stdin:

```
printf 'turn 3\nsleep 1\npress 1\nrelease 1\nselect 2\nunplug\nsleep 3\nplug\nturn -2\n' \
  | sudo python3 tools/hidmap_virtual_panel.py
```

`unplug` destroys the device as a USB unplug does, and `plug` creates it again.
