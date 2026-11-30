# Tessera Plugin (spike)

Drives a Tessera touch panel as a control head. The panel shows a page of keys
built from FIX values, and each press becomes the FIX writes the page file
names. The rail down the panel's left edge holds one button per page, and
opening a page can give pyEfis's knob to what the page shows. This is the TESS1
spike (AER-5754). It ships off by default. TESS2 (AER-6622) ran it on a real
panel on the Beelink bench; the results are under "On a real panel" below.
TESS3 (AER-6960) added the pages and the rail, and TESS7 (AER-7035) the flight
plan page.

Tessera is open "Stream Deck" firmware (MIT) for the GUITION JC1060P470C, an
ESP32-P4 board with a 7 in, 1024x600 capacitive touch screen. The plugin was
written against github.com/catorendal-a11y/tessera-deck at commit `5ab2486e`
(firmware 0.9.0, protocol 4). Its reference for every message is that commit's
`docs/PROTOCOL.md`, `main/main.cpp` and `main/deck_model.c`. Tessera's own
Windows host, editor and plugins are not used.

## Enable

In `preferences.yaml.custom`:

```yaml
enabled:
  TESSERA: true
```

Then set the port in `connections/tessera.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `port` | `/dev/ttyACM0` | The panel's USB serial port. A udev symlink is steadier. |
| `pages` | (shipped: `page.yaml`, then `map.yaml`) | The pages in rail order, each `{file: PATH, icon: lc:XXXX}`, relative to the config directory. See "Pages and the rail". |
| `page` | `tessera/page.yaml` | One page file instead of `pages`. Give one or the other. |
| `min_refresh` | `0.1` | Minimum seconds between page pushes. |
| `identify_interval` | `10.0` | Seconds between the `get_info` asks that catch a restart or a hang. |
| `reconnect_interval` | `2.0` | Seconds between attempts to open the port. |

## Pages and the rail

Tessera draws a rail of up to 7 buttons down the panel's left edge, and the
host chooses them (`AD_RAIL`, protocol 4). With no rail from the host, the
panel draws its own: keys, agents, mixer and status, PC-host screens that mean
nothing in an aircraft. The plugin sends its own rail instead, with no agents,
mixer or status button:

```yaml
pages:
  - file: tessera/page.yaml
  - file: tessera/map.yaml
    icon: "lc:e110"  # map
  - file: tessera/flightplan.yaml
    icon: "lc:e53e"  # route
```

- **The first page is the keys button**, the grid at the top of the rail. The
  firmware always draws that button: with none in the rail it adds one at the
  top (`ui.cpp` `build_rail`). So the first page has no `icon`, and the plugin
  refuses one. A swipe right also opens the first page, because the firmware
  sends a swipe right as a tap on the keys button.
- **Each later page gets a rail button** with its `icon`, in list order, so
  there are at most 7 pages. An icon is a glyph from the firmware's own Lucide
  pack, written `lc:` and four lower-case hex digits (`main/ui/icon_pack_map.h`,
  Lucide 1.59.0; the firmware's `vendor/lucide/codepoints.json` names them, for
  example `map` is `lc:e110` and `gauge` is `lc:e1bf`). The firmware draws an
  icon outside the pack as the keys grid, so the plugin refuses it.
- **A rail tap shows that page.** The panel sends `{"type":"rail","i":N}`, and
  the plugin pushes page N. The panel's header names the shown page (`AD_CONTEXT`,
  profile `FIXGW`), and the firmware lights the rail button whose page matches the
  header. Page names are unique and at most 31 bytes, or a button would never
  light.
- **The knob follows the page.** A page file's `focus` names a bool key. A rail
  tap onto the page pulses it, True then False, as a key's `press: {pulse: KEY}`
  does. The shipped pages name pyEfis's focus buttons (pyEfis `focus` action,
  AER-6630): the first page `TSBTN136` (`baro-focus`), the map page `TSBTN139`
  (`map-range-focus`). So a tap on the map button gives the knob to the map
  range. A tap on the page already shown gives the knob back to it. Connecting,
  reconnecting and a panel restart pulse nothing, so the knob stays where the
  pilot left it. A page with no `focus` leaves the knob alone.
- **The chosen page outlives an unplug or a panel restart.** The panel keeps no
  rail through a restart, so the plugin sends the rail again on every connection
  and on every new `bootId`, before the page.
- **A press runs a key of the page the panel shows**, which is the page it last
  accepted. Between a rail tap and the panel's answer to the new page, the panel
  still shows the old one, so a press there runs the old page's key, never the
  new page's key with the same id. Before the panel has accepted any page this
  session, a press flashes red, as before.
- A rail tap that arrives before the panel has accepted this session's rail
  indexes the panel's default rail, so it is ignored.

The map page, with the rail, as the firmware's own renderer draws it
(`images/tessera/README.md` has the commands):

![The map page and the rail](images/tessera/rail_map.png)

## The page file

The panel has 18 keys, 6 across and 3 down. Id 1 is top left, and id 7 starts
the second row. The shipped page, `config/tessera/page.yaml`, shows baro,
heading bug, course and map range, with baro and heading keys. A press on
the HDG BUG key pulses `TSBTN132`, pyEfis's `heading-bug-focus` button, which
gives pyEfis's knob to the heading bug as a touch on its readout would
(pyEfis `focus` action, AER-6630). A press on the BARO key pulses `TSBTN136`,
pyEfis's `baro-focus` button, which does the same for the altimeter tape's baro
box (AER-6622). The RANGE - and + keys pulse `TSBTN137` and `TSBTN138`, pyEfis's
`map-range-down` and `map-range-up` buttons, which step the showing map one
rung of its own range ladder. MAP RANGE shows `MAPRANGE`, the map's range in
NM, as `10 NM`. A press on MAP RANGE pulses `TSBTN139`, pyEfis's
`map-range-focus` button, which gives the knob to the map: the inner knob
zooms smoothly, the outer ring steps the ladder, and a push snaps to the
nearest rung. A map follows any of these only if its `range_key` names
`MAPRANGE`. The MENU key, bottom right, is a gear: a press pulses `SYSMENU`,
which opens pyEfis's system menu (Data Status, About, Screens). This is the same
menu as the corner swipe on the display (MENU1, pyEfis `system_menu.py`). pyEfis
opens it on the change from false to true, so a press while it is open does
nothing:

```yaml
name: SPIKE
focus: TSBTN136
keys:
  - {id: 1, label: BARO, show: BARO, format: "{:.2f}", press: {pulse: TSBTN136}}
  - {id: 3, label: BARO, text: "+", press: {pulse: TSBTN12}}
  - {id: 10, label: MAP RANGE, show: MAPRANGE, format: "{:.0f} NM"}
  - {id: 18, label: MENU, icon: settings, press: {pulse: SYSMENU}}
```

| Page field | Meaning |
|---|---|
| `name` | The page's name in the panel's header, 1 to 31 bytes, unique among the pages. Default `TESSERA`. |
| `focus` | A bool key pulsed when a rail tap opens the page. Optional. |
| `keys` | The keys, as below. |

| Key field | Meaning |
|---|---|
| `id` | 1 to 18, once each. |
| `label` | The text under the key, up to 24 characters. |
| `show` | A FIX key whose value is the key's centre text. |
| `format` | A Python format for `show`, default `{}`. The panel shows 7 characters at most. |
| `enum` | Text for each whole-number value of `show`, as `{0: VLOC1, 1: VLOC2, 2: GPS, 3: GPS2}` names NAVSRC. A value is looked up by its nearest whole number; one with no name is shown through `format`. |
| `text` | Fixed centre text instead of `show`. |
| `icon` | A symbol instead of a value, with no `show` or `text`. One of the names the firmware draws (`ui.cpp` `fallback_icon`): `settings` (a gear), `ok`, `close`, `home`, `folder`, `download`, `refresh`, `play`, `pause`, `stop`, `plus`, `minus`, `loop`, `list`, `upload`, `bolt`, `bell`, `wifi`, `trash`, `edit`. The firmware draws any other name as a tick, so the plugin refuses it. |
| `press` | `{pulse: KEY}` writes True then False to a bool key. `{set: KEY, value: V}` writes V once. |
| `color` | The centre text colour as `#RRGGBB`. The panel decides whether a colour is valid. |
| `confirm` | `true`: the press is sent only after a 600 ms hold (the panel's `cf`). |

The plugin refuses to start if a page names a key the database lacks, or
pulses a key (with `press` or `focus`) that is not a bool.

**A press writes only what its own key's `press` names.** A key with no
`press`, an unknown id, a long press, or a press that arrives before the
panel has accepted this session's page is answered with a red flash and writes
nothing. The last case matters because a panel that has just connected or
restarted shows the layout it saved, which may not be ours.

The `pulse` form is how a pyEfis touchscreen button or the Knobster's push
writes a button key. Pulsing `TSBTN12` runs the command of pyEfis's
`baro-up-invisible` button, as a tap on the glass would. pyEfis's stock data
bindings (`databindings/default.yaml`, pyEfis #591) run the baro, trim,
dimmer, heading-bug and CDI-source commands on any screen. A pyEfis whose
bindings file predates them acts only while that button shows
(`instruments/button` `dbkeyChanged`); for any other command that should work
on every screen, bind its key with a pyEfis data binding.

### How a key is drawn

Every value key is a gauge tile with an empty ring: the centre text inside the ring
and the label underneath. The firmware changes a tile's label, colour and
gauge text in place, but any other change rebuilds the whole grid, and a
rebuild drops a press that is waiting for its feedback (`deck_model.c`
`same_structure`, `ui.cpp` `build_keys`). So a refresh changes only those
fields. A key with an `icon` is drawn as that symbol, with the label
underneath, and a refresh never changes it. The firmware draws a key's icon
only when the key has no gauge (`ui.cpp` `build_keys`). Value keys keep
these rules:

| Shown value | Centre text | Colour |
|---|---|---|
| good | the formatted value | the key's `color` (white) |
| old | the formatted value | amber `#FFB000` |
| bad or failed | `----` | red `#FF3030` |

These colours are placeholders for the spike, not a reviewed design.

The shipped page with sample values, as the panel firmware's own renderer
draws it (`images/tessera/README.md` has the commands):

![The spike page on the panel](images/tessera/spike_page.png)

## The flight plan page

A page file with `kind: flightplan` is the fixed flight plan page (TESS7,
AER-7035, `fplpage.py`). It reads the active plan and commands it only
through `FPLCMD`, the command path the pyEfis FPL page uses
(`database/flightplan.yaml`). Route entry stays on the pyEfis FPL page: typing
does not belong on the head. The keys are the plugin's, so the file names only
the page:

```yaml
kind: flightplan
name: FPL
focus: TSBTN140   # pyEfis's release-focus button
knob: ENC3        # the Knobster's inner knob
```

| Field | Meaning |
|---|---|
| `kind` | `flightplan`. The only kind; a page file without it is a page of keys. |
| `name` | The header name, as any page. Default `FPL`. |
| `focus` | A bool key pulsed when the rail opens the page, as any page. |
| `knob` | An encoder key. Each step written to it moves the highlight one slot while this page shows. Optional. |

| Keys | What they show | A press |
|---|---|---|
| 1-6 | A window of six plan slots: the ident, and under it the slot number, its role (IAF, FAF, MAP, MAHP from `FPLfFLAGS`) and `TO` on the active slot. The highlight is cyan with `>` before the number, the TO waypoint magenta, passed slots grey. | Nothing (red flash). |
| 7 FROM | `WPFROM` | Nothing. |
| 8 TO | The TO waypoint: the slot `FPLACTLEG` names, or the staged `DTOID` for a direct-to off the plan. Not `WPNAME`, which an external navigator also writes. The label carries `FPLPHASE`. | Nothing. |
| 9 NEXT | `WPNEXT`, the waypoint after TO. | Nothing. |
| 10 DIS NM, 11 ETE | `WPDIS` and `WPETE` (`M:SS`, or `H:MM` from an hour). | Nothing. |
| 12 | The last command: `WAIT`, `DONE`, `REFUSED` with the engine's `FPLMSG` underneath, `NO ACK`, `NOT SENT` with the reason, or `ACT?`. | Nothing. |
| 13 DIRECT | `TO <highlighted ident>` | `DTO <slot>` |
| 14 ACT | `LEG <highlighted ident>` | `ACT <slot>`; see below for a far leg. |
| 15 APR | `APPROACH`, grey with no approach in the plan | `DTO <first slot of the first approach segment>` |
| 16 | `SUSPEND`, `RESUME`, `FLY THE MISSED` (suspended at the MAP, `FPLSUSPMAP`) or `EXIT HOLD` (in an `HM` hold), as the pyEfis FPL page names it | `SUSP` or `RESUME` |
| 17 HOLD | The hold the engine offers (`FPLHOLDSLOT`): its fix, and its entry (`FPLHOLDENT`) underneath; grey with none, or while it is the active leg | `ACT <hold slot>` |
| 18 MENU | The gear | Pulses `SYSMENU`, as on every page. |

- **Labels are short.** The tile shows about 13 characters of a label and cuts
  the rest with an ellipsis (the firmware's renderer, below), so a refusal
  reason under the status key can be cut short; the whole `FPLMSG` is on the
  pyEfis FPL page.
- **A command shows done only on `FPLCMDACK`.** The press writes
  `FPLCMD = "<seq> VERB [arg]"` and the panel's feedback waits for the ack of
  that seq: green on `+seq`, red on `-seq`, with `FPLMSG` as the reason. The
  engine answers inside the write, so the wait is normally nothing. With no
  answer in 2 s the press flashes red and the status says `NO ACK`. One command
  waits at a time; a press while one waits flashes red and sends nothing.
- **The seq is shared.** The pyEfis FPL page, its map and this page all write
  `FPLCMD`, so each takes one past the highest seq sent or answered on the bus
  (pyEfis `fixbridge._next_seq`).
- **A slot is a slot of the route the engine flies.** While `FPLLDSEQ` differs
  from `FPLSEQ` (a commit in flight, or one the engine refused), the slots are
  grey, and DIRECT, ACT, APR and HOLD send nothing (`PLAN NOT LOADED`).
- **Activate Approach** flies direct from present position to the approach's
  first fix, the IAF or the transition's first fix, as Garmin's Activate
  Approach does. It does not offer vectors to final.
- **ACT on a far leg asks first**, as the pyEfis FPL page does (FPACT1): when
  the leg's from-fix is more than 500 NM from the aircraft, the first press
  shows `ACT?` and the distance, and a second ACT press on the same slot within
  5 s sends it.
- **The highlight** follows the TO waypoint until the knob moves it, and again
  after an accepted command or a new route. It stops at either end of the plan.
  Knob steps while another page shows move nothing.
The page with sample values, as the firmware's own renderer draws it
(`images/tessera/README.md` has the commands): ALPHA is the TO waypoint, the
knob has moved the highlight to CHARL, and the last command was accepted:

![The flight plan page](images/tessera/fpl_page.png)

- **The knob is shared with pyEfis.** The Knobster writes `ENC3`, and pyEfis
  turns whatever value it was editing for 10 s after the last turn. The page's
  `focus`, `TSBTN140`, is pyEfis's release-focus button: opening the page lets
  go of pyEfis's knob, so a turn here moves only the highlight. A pyEfis without
  that binding keeps the value it was editing, and a turn within its timeout
  moves both. A value touched on the glass while this page shows takes the knob
  there as well, and the highlight moves with it.

## The link

| Step | What the plugin does |
|---|---|
| Open | Opens the port at 115200 and discards anything already waiting. |
| Handshake | Sends `{"cmd":"get_info"}` and waits 2.5 s for the `info` answer. It accepts only the GUITION board's two ids, `tessera-p4` and `tessera-p4-v3` (the build for a v3.x ESP32-P4 chip), with protocol 4, and anything else is refused and retried. Press events that arrive before the answer belong to an earlier session and are dropped unanswered. |
| Rail | Sends `AD_RAIL` with the keys button and one page button per later page, then `AD_VIEW keys` so the keys screen is in front. `AD_RAIL OK` arms rail taps. An `INVALID` answer to either is logged. |
| Ping | `AD_PING` every second, including while a push waits for its answer. The panel shows NO PC after 3.5 s of silence. |
| Push | Sends `AD_CONTEXT` when the shown page changed, then the page as `AD_CFG_BEGIN`, `AD_CFG_DATA` in 380-character chunks, and `AD_CFG_END`, but only when a shown value changed, the page differs from what the panel last accepted, and the previous push has been answered. |
| Answer | `AD_CFG_END OK n`: accepted. With no answer in 4 s the page goes once more, and a second silence resets the link. `INVALID` and `TOO_BIG 8192` are answers about the page, so the plugin logs them and stops pushing until the next connection. A page over 8,192 bytes is never sent. |
| Press | `{"type":"deck_event","button":N}` makes the key's writes, then `AD_FEEDBACK ok N`, or `AD_FEEDBACK alert N` when nothing was written. |
| Rail tap | `{"type":"rail","i":N}` shows page N and pulses its `focus`. |
| Clock | `AD_TIME YYYY-MM-DDTHH:MM:SS 24h` on connect, after a restart and every 10 minutes, from the host's system clock in UTC. The panel has no network clock and keeps no zone, so the clock at the foot of the rail and the idle clock show the host's UTC, with no "Z". `AD_TIME INVALID` (a host clock before 2024) is logged once, and the link stays up. |
| Restart | A new `bootId` is logged as a restart, as a warning when the `reset` reason is a crash or brownout. The rail, the page and the clock are sent again, and presses wait until the panel accepts the page. |
| Watch | `get_info` every `identify_interval` seconds. It catches a panel that restarted behind an open port, and two unanswered asks reset the link. |
| Unplug | A read or write error closes the port, and the plugin reopens it every `reconnect_interval` seconds. |

The panel writes its layout to flash only when the key structure changes, and
at most once in 10 minutes (`main.cpp` `layout_remember`,
`LAYOUT_SAVE_INTERVAL_US`). Live value pushes never touch flash.

## Status

`get_status()` reports the port, whether it is connected, the firmware
version, the boot id, the shown page, and counters: connects, refused, pushes,
acks, resends, invalid, too big, presses, alerts, rails, rail taps, pings,
clock sets, restarts. The last error is included too.

## What a full page costs

An 18-key page at the firmware's limits (24-character labels, 7-character
values) is a 1,678-byte layout. Framed, that is 7 lines and 1,767 bytes. Through
a real 8N1 UART at 115200 baud that takes 0.153 s, so a live value could refresh
at about 6 Hz. The test `test_full_page_size_and_wire_time` pins these numbers.

The panel's port is not a UART. The firmware reads it with
`usb_serial_jtag_read_bytes` (`main.cpp`), the ESP32-P4's native USB CDC
device, so the 115200 is a line setting that no hardware applies. The real cost
is USB transfer plus the panel's parse-and-redraw time. That makes 0.153 s an
upper bound for the transfer, but it says nothing about the redraw.

## On a real panel

TESS2 (AER-6622), 2026-11-25: a GUITION board with an ESP32-P4 v3.2 chip,
Tessera 1.2.12, the shipped 10-key page, on the Beelink with the Knobster
beside it. Commands and raw numbers are in
`doc/evidence/aer-6622-tessera-bench/`.

| Measure | Result |
|---|---|
| Refresh, shipped `min_refresh` 0.1 | 9.57 pages/s, every push answered `OK`, no resend |
| Refresh, `min_refresh` 0 | 29 pages/s, about 34 ms per push and answer |
| Press to FIX write (firmware `AD_PRESS`, same queue as a touch) | median 1.9 ms, max 41 ms, 20 of 20 |
| Press to pyEfis's write (HDG +, `HEADBUG`) | median 3.7 ms, max 41 ms, 10 of 10 |

An answer means the firmware accepted the page, not that the glass shows it.
The press numbers leave out the touch scan, the finger lift and the
firmware's USB loop wait of up to 20 ms.

## Tests

`tests/plugins/tessera/` runs the real plugin and real pyserial against a
scripted panel (`panel.py`) on a pty. The panel follows the firmware's rules
for line length, layout validation, in-place updates versus rebuilds, press
events and answers, the rail (`AD_RAIL`, rail taps, the lit button) and the
header, and each rule cites the firmware function it mirrors. The
plugin opens a symlink, and the test swaps the pty behind it to unplug and
replug the panel.

## Not covered

- On the real panel, still not measured: press to glass, legibility, glove
  touch, and the USB behaviour of a panel restart or an unplug.
- Images, Lucide icons on keys (rail icons are covered), firmware update, the
  panel's other screens, brightness, dimming and lock, and the configurator are
  out of scope.
- The rail's look on the glass (icon size, the lit button) is the firmware's;
  the plugin chooses only the buttons and their icons.
- The flight plan page's colours are placeholders, as the other pages' are. It
  offers no vectors to final, no OBS and no CDI scale: those stay on the pyEfis
  FPL page.
