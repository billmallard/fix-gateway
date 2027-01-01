# Tessera Plugin (spike)

Drives a Tessera touch panel as a control head. The panel shows a page of keys
built from FIX values, and each press becomes the FIX writes the page file
names. The rail down the panel's left edge holds one button per page, and
opening a page can give pyEfis's knob to what the page shows. This is the TESS1
spike (AER-5754). It ships off by default. TESS2 (AER-6622) ran it on a real
panel on the Beelink bench; the results are under "On a real panel" below.
TESS3 (AER-6960) added the pages and the rail, TESS5 (AER-7033) the
autopilot page, TESS7 (AER-7035) the flight plan page, TESS6 (AER-7228) the
COM page, one page for both radios since TESS6f (AER-7528), AUD2
(AER-7458) the audio page, NAVR2 (AER-7760) the NAV page, and XPDR2
(AER-8475) the transponder page, first on the rail in place of the spike page.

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
| `pages` | (shipped: `xpdr.yaml`, `map.yaml`, `autopilot.yaml`, `flightplan.yaml`, `com.yaml`, `nav.yaml` and `audio.yaml`) | The pages in rail order, each `{file: PATH, icon: lc:XXXX}`, relative to the config directory. See "Pages and the rail". |
| `page` | `tessera/xpdr.yaml` | One page file instead of `pages`. Give one or the other. |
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
  - file: tessera/xpdr.yaml
  - file: tessera/map.yaml
    icon: "lc:e110"  # map
  - file: tessera/autopilot.yaml
    icon: "lc:e1de"  # plane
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
  AER-6630): the map page `TSBTN139` (`map-range-focus`), the NAV page
  `TSBTN164` (`nav1-standby-focus`). So a tap on the map button gives the knob
  to the map range. The first page, XPDR, has none. A tap on the page already shown gives the knob back to it. Connecting,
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

**Rail budget.** The rail has 7 slots (`protocol.RAIL_MAX`, the firmware's
`DECK_RAIL_MAX`), and a connection that lists more pages fails at start-up.
The shipped rail uses all 7: XPDR (the keys button), MAP, AUTOPILOT, FLIGHT
PLAN, COM, NAV (NAVR2) and AUDIO. XPDR2 took the slot of the TESS1 spike page
(Bill, 2026-12-20). The
firmware stays unchanged (Bill, 2026-11-26), so the rail does not grow: a new
page combines with a page already on the rail, as COM1 and COM2 became one COM
page (TESS6f), or replaces one. A test fails if the shipped
`connections/tessera.yaml` lists more than 7 pages, or ships a page file it does
not list.

The map page, with the rail, as the firmware's own renderer draws it
(`images/tessera/README.md` has the commands):

![The map page and the rail](images/tessera/rail_map.png)

The map page (TESS9, CAP-1104) has a key per map layer, the map style, and
RADAR and METAR, in place of the DECLUTTER key it had:

| Row | Keys |
|---|---|
| 1 | MAP RANGE (1), RANGE - (2), RANGE + (3), STYLE (4), RADAR (5), METAR (6) |
| 2 | APT (7), WPT (8), NAVS (9), AWY (10), ROADS (11), RIVERS (12) |
| 3 | TFC (13, traffic, MAPCTL3), ARSPC (14, airspace, AIRSP5), ORIENT (15, orientation, MAPORIENT1), ND (16, navigation display, TESSND1), 17 free, MENU (18) |

- **A press pulses pyEfis's own button** for that toggle (MAPCTL2,
  `doc/map_keys.md`): STYLE `TSBTN159`, RADAR 160, METAR 161, the six
  layers 153 to 158 in the order above, TFC 162, ARSPC 163, ORIENT 166 and ND 167. pyEfis stays the one writer of each
  key, and a press on the head does what a tap on the glass button does.
- **A key shows the key, never the press.** Each layer key, RADAR and METAR
  is a lamp on its key (`press: {pulse: TSBTN153, from: MAPAIRPORTS}`): lit,
  a full green ring over ON, while the layer is on, and an empty ring over OFF
  while it is off. It changes when pyEfis writes the key, so it follows the
  glass's own layer panel, whoever pressed. STYLE shows `MAPSTYLE` as STD,
  NAV or VFR, the glass STYLE button's words, ORIENT shows `MAPORIENT` as TRK UP
  (0) or N UP (1), and ND shows `MAPNDMODE` as OFF (0), ARC (1, `expanded`)
  or CTR (2, `ctr`).
- **ORIENT turns only a map that follows `MAPORIENT`.** pyEfis's moving map
  reads the key only when its `orientation_key` names it; the stock screens'
  maps do. A map without it keeps its own `orientation`, and the navigation
  display stays track up whatever the key says. There is no heading-up mode.
  The slot, `TSBTN166`, came with the key: 66 touchscreen buttons per node
  (`s`). A pyEfis without the map-orientation binding does nothing on a
  press, and the key still shows the last orientation written.
- **ND steps the navigation display off, arc, centred, off.** pyEfis's map-ND
  button writes `MAPNDMODE` in that order, the order the glass ND button on
  the map-controls test screen always used, and a map shows the ND only if
  its `nd_mode_key` names the key; the stock screens' maps do. The slot,
  `TSBTN167`, came with the key: 67 touchscreen buttons per node (`s`). A
  pyEfis without the map-ND binding does nothing on a press.
- **Under N UP, ND skips ARC, and a held ARC is grey** (NDNUP1). A north-up
  map draws an ARC setting as the centred rose (MAPORIENT2), so pyEfis's
  map-ND button steps off, centred, off while `MAPORIENT` is 1, and from a
  held ARC goes to centred. An ARC set before the flip to N UP is kept, not
  rewritten, so TRK UP brings the arc back. The key still shows the mode
  set, ARC, but grey (`grey: {value: 1, while: MAPORIENT, is: 1}`), so the
  head never shows a white ARC the map does not draw. OFF and CTR, and ARC
  under TRK UP, are white. A pyEfis that predates the skip still steps
  through ARC, and the key shows it grey.
- **The centre names the layer in what fits inside a lit ring.** The firmware
  draws a lit ring over a wide centre: `NAVAID` ran into it, so the navaids key
  reads NAVS; airports, waypoints and airways read APT, WPT and AWY,
  traffic reads TFC, the word the map's own chip uses (`TFC OFF`), and
  airspace reads ARSPC (`AIRSPC` touched the ring as `NAVAID` did; a lamp's
  centre is at most six characters).
- **Traffic off is not alerts off.** With TFC off, pyEfis's map still draws a
  target in alert and `TFC FAIL`, and its chip says `TFC OFF` (pyEfis
  MAP-DCL-006, MAP-DCL-007). Declutter never hides traffic; only this toggle
  does.
- **DECLUTTER is on the glass only.** pyEfis's DCLTR button (`TSBTN150`) still
  steps `MAPDCLTR`, and the map's chip shows the level (MAP-DCL-003). The head's
  lamps show the pilot's layer toggles, not what a declutter level hides: the
  glass panel dims a layer that is on but hidden, and the head cannot tell that
  without the screen's own `declutter_levels`, so it does not guess.
- **Two heads pressing at once toggle twice** (or step ND twice). A pulse
  is a toggle, not a target, unlike the audio page's switches. The lamp shows the result, so a
  pilot sees it and presses again.

Left, each layer at its default: standard style, radar and METAR off, track
up. Right, nav style with radar, METAR, waypoints and airways on, roads,
rivers, traffic and airspace off, north up, and the ND on the arc, drawn grey
because a north-up map draws it as the centred rose (NDNUP1). Drawn by the firmware's own renderer (`images/tessera/README.md`):

![The map page at its defaults and with weather on](images/tessera/map_layers.png)

## The page file

The panel has 18 keys, 6 across and 3 down. Id 1 is top left, and id 7 starts
the second row. The TESS1 spike page, the first page until the transponder
took its slot (XPDR2) and now the plugin tests' page
(`tests/plugins/tessera/spike_page.yaml`), shows baro,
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
| `views` | Names of the page's views, as `[LISTEN, LEVELS]`. A key with `view` shows only in that view, a key without one in every view. A rail tap opens the first. Optional. |
| `stations` | A key with `{s}` in its name, as `AUD{s}MIC`. The page then shows one station at a time, and the stations are 1 to the last number for which that key exists in the database (the audio panel's `h`). Optional. |
| `entry` | A code entry, as `{command: XPDRCMD, verb: CODE, report: XPDRCODE, drop_on: [VFR]}`: `{digit: N}` keys add digits, and the fourth writes `"<seq> CODE dddd"` to `command`. The `entry: true` key shows the digits, then the code sent until `report` matches it or 2 s pass. A press of a `drop_on` verb on `command`, 10 s without an edit, or a rail tap drops the digits ("The transponder view"). Optional. |
| `health` | A key whose old, bad or failed value means the page's state is not being kept, as `AUDPATH`. Then every lamp key reads NO DATA, every value is drawn as old, and a `command` press writes nothing. Optional. |
| `keys` | The keys, as below. |

| Key field | Meaning |
|---|---|
| `id` | 1 to 18, once each. |
| `label` | The text under the key, up to 24 characters. |
| `show` | A FIX key whose value is the key's centre text. |
| `format` | A Python format for `show`, default `{}`. The panel shows 7 characters at most. `heading` shows a heading, course or bearing as pyEfis does (`pyefis.common.heading`, BRF6): the nearest degree in three digits, north reads 360, so 0.2 and 359.6 both read `360`. |
| `enum` | Text for each whole-number value of `show`, as `{0: VLOC1, 1: VLOC2, 2: GPS, 3: GPS2}` names NAVSRC. A value is looked up by its nearest whole number; one with no name is shown through `format`. |
| `text` | Fixed centre text instead of `show`. |
| `icon` | A symbol instead of a value, with no `show` or `text`. One of the names the firmware draws (`ui.cpp` `fallback_icon`): `settings` (a gear), `ok`, `close`, `home`, `folder`, `download`, `refresh`, `play`, `pause`, `stop`, `plus`, `minus`, `loop`, `list`, `upload`, `bolt`, `bell`, `wifi`, `trash`, `edit`. The firmware draws any other name as a tick, so the plugin refuses it. |
| `press` | `{pulse: KEY}` writes True then False to a bool key. `{set: KEY, value: V}` writes V once. `{command: KEY, verb: VERB}` writes `"<seq> VERB"` to a str command channel, seq one past the seq on the bus (TESS6's `COMCMDd`). A verb is words of capitals, digits and signs, one space apart, as `MODE CREW` or `VOLSTEP {s} -2`. `{command: KEY, turn_on: VERB, turn_off: VERB, from: STATE}` is a switch: it writes `turn_on` while the key shows STATE off and `turn_off` while it shows it on (AUD2). `{command: KEY, step: {VALUE: VERB, ...}, from: STATE}` is a step key: it shows STATE by its `enum` name under its `label`, and writes the verb for the value it shows, so `step: {1: MODE CREW, 2: MODE ALL, 3: MODE ISO}` cycles; a value with no step reads NO DATA and writes nothing (AUD2). `{view: VIEW}` shows another view of the page and writes nothing. `{digit: N}`, N 0 to 7, and `{entry: back}` edit the page's `entry`: a digit adds one, `back` takes the last off, and a long press on `back` takes them all; neither writes until the fourth digit. A `back` key is sent with `"hold": true`, the only key that is: the firmware reports a long press only on such a key, and draws a ring in its corner (`ui.cpp` `build_keys`). |
| `from`, `value` (in `press`) | Make the key a lamp key: it lights while STATE is true, or equals `value`. Its centre is `text`; its label is its state, so it takes no `label`, `show`, `icon` or `color`. With `pulse` in place of a command, `{pulse: KEY, from: STATE}`, a press pulses KEY, the pyEfis button that changes STATE (TESS9). |
| `view` | The view the key belongs to. |
| `station` | A station key, as `{1: PILOT, 2: COPILOT, other: PASSENGER}`: its centre is `text` with `{s}` as the station shown, its label the station's name, and a press shows the next station, after the last the first. It writes nothing. |
| `only` | On a lamp key, `{stations: [1, 2], label: CREW ONLY}`: at any other station the key is grey with that label, and a press writes nothing. |
| `fixed` | On a lamp key, `{stations: [1], label: ALWAYS ON}`: at those stations the state cannot change. The key shows it, with that label when on, and a press writes nothing. On a step key, the same: at those stations it shows the value under that label and takes no press (MODE's `SET BY CREW`). |
| `grey` | On a key with `show` and `enum`, `{value: 1, while: MAPORIENT, is: 1}`: the value `value` (one `enum` names) is drawn grey while the key `while` holds `is`. The key still shows the value, and a press does what it always does. An old, bad or failed `while` greys nothing, and an old value stays amber. Not with `caution`. The map page's ND key greys ARC under N UP (NDNUP1). |
| `caution` | Whole-number values of `show` that are a caution, as `[2, 4, 5]`: drawn amber. Old, bad or failed shows `NO DATA` in amber too, so the key never shows a stale value. |
| `color` | The centre text colour as `#RRGGBB`. The panel decides whether a colour is valid. |
| `confirm` | `true`: the press is sent only after a 600 ms hold (the panel's `cf`). |
| `entry` | `true` on the key that shows the page's `entry`; its `show` is the entry's `report`, and it takes no `press`. |
| `annunciate` | On a key with `show`, `{from: XPDRSPECIAL, warning: {1: HIJACK}, caution: {4: RESERVED}}`: while the good `show` and the key `from` holds a value named there, the value is red (warning) or amber (caution) with the word as its label. An old, bad or failed `from` draws the value amber. Not with `caution` or `grey`. |
| `ring` | On a key with `show`, a bool key: the ring is lit while it is true and good (the transponder's reply light). The centre is padded as a lamp's. |
| `words` | On a lamp key, `[LIT, UNLIT]`: the labels in place of ON and OFF, as `[ACTIVE, MODE]` for the transponder's mode keys, where the centre is itself a state. |
| `mode` | An autopilot mode key: `AP`, `FD`, `YD`, `LVL`, `HDG`, `TRK`, `NAV`, `APR`, `IAS`, `VNAV`, `VS` or `ALT`. It takes no other field but `id`. See "The autopilot page". |

The plugin refuses to start if a page names a key the database lacks, or
pulses a key (with `press` or `focus`) that is not a bool.

**A press writes only what its own key's `press` names.** A key with no
`press`, an unknown id, a long press (bar a code entry's `back`), or a press that arrives before the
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

## The XPDR page

`config/tessera/xpdr.yaml` (XPDR2, AER-8475) is the transponder of
`doc/transponder_keys.md` (XPDR1), laid out as `doc/transponder_control_spec.md`
section 11 proposes. It is the first page of the shipped rail, the keys button
at its top, in the slot the TESS1 spike page held (Bill, 2026-12-20, AER-8519),
so a swipe right also opens it. Its keys are fixed by us, and the configurator
does not edit them (TESS8). It has no `focus`: nothing on it takes the knob,
so opening it leaves the knob where it was. Every value and lamp is the
transponder's report; a press only writes an `XPDRCMD` verb.

| Key | Shows | A press |
|---|---|---|
| 1: CODE | `XPDRCODE` as four digits; the digits entered, or the code sent, in the edit colour | nothing |
| 2: IDENT | lit while `XPDRIDENT` is true | `IDENT`, one per press |
| 3: VFR | VFR | `VFR`: the transponder sets its own VFR code; drops the digits entered |
| 4: CLR | CLR, with the firmware's long-press ring in its corner | takes the last digit off; a long press takes them all |
| 5 to 8: STBY, ON, ALT, OFF | lit while `XPDRMODE` is that mode, the label ACTIVE | `MODE STBY`, `MODE ON`, `MODE ALT`, `MODE OFF` |
| 9 to 16 | the digits 0 to 7 | one digit of the code |
| 17: MODE / REPLY | `XPDRMODE` by name, GND and TEST included; the ring lit while `XPDRREPLY` is true | nothing |
| 18: MENU | the gear | pulses `SYSMENU` |

As the firmware's own renderer draws it (`images/tessera/README.md` has the
commands), with the rail's keys button lit. Left to right, top to bottom: 1200
in ALT, replying; two digits entered; the code sent, before the transponder
reports it; 7700 with IDENT active:

![The XPDR page, entering a code](images/tessera/xpdr_states.png)

7777 in STBY; GND, which lights no mode key; X-Plane's transponder failed;
every transponder key old:

![The XPDR page, special codes, a failure and stale data](images/tessera/xpdr_annunciation.png)

- **A code is sent whole** (spec 5.2; AIM 4-1-20.e.1, so a routine change
  never passes through 7500, 7600 or 7700). The digits show in cyan, the
  colour pyEfis's `com_radio` gives the knob's target while it tunes, with
  dashes for those still to come (`45--`) and ENTER CODE under them. The
  fourth digit writes one `"<seq> CODE dddd"`, and the key shows that code
  under CODE SENT until `XPDRCODE` reports it, good, or 2 s pass
  (`page.SETTLE_S`, the adapter's settle time). Then it shows the report:
  a refused code shows the old code again.
- **The digits are the head's own**, never written. 10 s without an edit
  (`page.ENTRY_DROP_S`, a head setting; no FAA source gives one) or any rail
  tap, this page's own included, drops them, and the report shows. VFR drops them too. IDENT and the
  mode keys leave them.
- **No code is refused.** 7700 is entered like any other code.
  `XPDRSPECIAL` is annunciated on the code: 7500, 7600-7677 and 7700-7776 red with HIJACK, RADIO or EMERG under
  them, 7777 amber with RESERVED (spec 5.3). An old, bad or failed
  `XPDRSPECIAL` draws a good code amber under CODE, neither an emergency nor
  none. A stale code itself stays up in amber, as every value on the head
  does; failed or bad, it is red dashes. No CAS line (spec section 12,
  Bill's).
- **A mode key acts on what it shows**, as every lamp on the head: while
  `XPDRMODE` is old, bad or failed the four read NO DATA and a press writes
  nothing. GND and TEST light none of them; key 17 names them.
- **Not on the head:** the pressure altitude the box reports (`XPDRALT`, no
  writer on the sim bench), ADS-B Out (`XPDRADSB`) and the flight ID
  (`XPDRFLTID`, `FLTID`): the spec's 18 keys have no room. The glass
  instrument (XPDR3) carries them.

- **What the spike page did.** Its baro, heading bug, course and CDI source
  keys are on pyEfis's glass and knob, as before the head; heading-bug focus
  is also the AUTOPILOT page's HDG BUG key, and map range and its focus are
  on the MAP page. An edited `connections/tessera.yaml` that still lists
  `tessera/page.yaml` loads the installed copy with a warning, as the
  retired COM pages do.

## The autopilot page

`config/tessera/autopilot.yaml` (TESS5, AER-7033) is the mode controller of
pyEfis's `autopilot_panel` (AFC3) on the hand-held head. Its keys are fixed by
us, and the configurator does not edit them (TESS8). The four target values
sit on the top row, each above its mode key, then AP and FD. The second row
holds HDG, ALT, VS, IAS, YD and LVL, and the third NAV, APR and the menu gear.

![The autopilot page in four states](images/tessera/ap_states.png)

Left to right, top to bottom: HDG flying with NAV armed and VS climbing with
ALT armed; both captured; a source that cannot fly IAS, YD or APR; and the
source gone quiet. Drawn by the firmware's own renderer
(`images/tessera/README.md` has the commands).

Every rule of the AFC umbrella holds (`doc/autopilot_keys.md`; the brief's
sections 3, 5.4 and 5.7):

- **The head asks, the autopilot decides.** A press on a mode key writes
  one `APCMD` line, `"<seq> VERB"`, the same request `autopilot_panel` sends. It
  lights nothing. A key lights only from the state the source reports, by
  the table declared in `src/fixgw/autopilot_names.py` (`lamp_state`, BRF45),
  which `autopilot_panel` is checked against: AP, FD and YD from `APENG`, `FDENG`
  and `YDENG`; HDG from `APLAT`/`APLATARM`; NAV for GPS, VOR, LOC or BC
  there; APR for GS or GP in `APVERT`/`APVERTARM`; ALT, VS and IAS from
  `APVERT`/`APVERTARM`, and ALT also as armed while `APALTCAP` is set; LVL
  when either axis reports LVL. ROL and PIT light no key.
- **The look says the state in words as well as colour.** The centre shows
  the mode, the label underneath the state. Active is a full green ring,
  armed a full white ring, off an empty ring. LVL is blue while off, so a
  pilot finds it without reading. The firmware changes the label, colour and
  ring in place, so a lamp never rebuilds the grid or drops a press.
- **`APCAPS` greys** a key whose request the source does not list (label
  UNAVAILABLE). A press on it still writes the request: the source refuses
  what it cannot fly and says why in `APMSG`. A lit key stays lit whatever
  `APCAPS` says.
- **Stale is removed, not frozen.** When any of the state and health keys
  `autopilot_panel` reads is old, bad or failed, every mode key reads NO
  DATA, in grey, with an empty ring.
- **LVL is one press.** No hold, no confirmation, no focus, with or without
  data.
- **No key sends `DISC`.** The direct disconnect is not a panel key
  (brief 5.7), and the plugin refuses `mode: DISC`.
- **A refusal is shown, not silent.** A refused press changes no lamp, so on
  its own the key looks dead (Bill's NAV on the bench, 2026-12-01, with no
  signal on the HSI source). While the autopilot page is the one chosen, a
  new message on `APMSG`, such as "NAV refused: no signal on NAV1", goes in
  the panel's warning banner (`AD_NOTIFY warn`) for as long as the source
  holds it, 10 s (`MSG_HOLD_S`). It shows once per message, however often
  the source rewrites the key. A message still held when the pilot opens
  the page shows then. An old, bad or failed `APMSG` shows nothing. A tap on
  the banner closes it. Bill chose this on AER-7033. A key's label holds 24
  characters, too few for the message, so it goes in the banner, which
  holds two lines. Only firmware whose `get_info` says `"notify":1` (1.2.12)
  draws the banner, and older firmware is sent nothing.

![The autopilot page without and with the refusal banner](images/tessera/ap_refusal.png)

Left: HDG and ALT flying. Right: the same page after a NAV press the source
refused, drawn by the firmware's own renderer at v1.2.12
(`images/tessera/README.md`).

A tap on a target value gives pyEfis's knob to it, as a touch on its box
would: HDG SEL pulses `TSBTN132` (`heading-bug-focus`), ALT SEL `TSBTN141`
(`altsel-focus`), VS SEL `TSBTN142` (`vs-target-focus`) and IAS SEL
`TSBTN143` (`ias-target-focus`). pyEfis gives the knob only to a value on the
showing screen: the HSI or the autopilot panel takes the heading bug, the
altimeter tape or the autopilot panel ALT SEL, and only the autopilot panel
takes VS and IAS. TSBTN141 to 143 came with this page: the database's
touchscreen buttons per node (`s` in `database/variables.yaml`) rose from 40
to 43 (TSBTN140 is pyEfis's `release-focus`, TESS7). A rail tap onto the page gives the knob to the heading bug.

The Tessera plugin is a second writer of `APCMD`, beside pyEfis: a command
channel, which roadmap 9.1's writers-by-class (c) allows several writers
(Elon's ruling on AER-7033). Each request is one write, its seq one past the
line on the bus, so presses on two heads cannot cross: the source acts on
each once, even when both heads took the same seq (AFC9, AER-8335).

## The flight plan page

`config/tessera/flightplan.yaml` (TESS7, AER-7035) reaches the flight plan
work; pyEfis's flight plan page does it (Bill's ruling on AER-7051,
2026-12-01). A list of waypoints does not fit a fixed grid of round keys, and
route entry and editing stay on the glass, the surface built for them.

![The flight plan page](images/tessera/fpl_launchers.png)

| Key | Pulses | pyEfis opens |
|---|---|---|
| FPL (FLIGHT PLAN) | `TSBTN144` | the FPL page, every menu closed |
| D-> (DIRECT TO) | `TSBTN145` | the Direct To page |
| PROC (PROCEDURES) | `TSBTN146` | the PROC page |
| CATALOG | `TSBTN147` | the flight plan catalog |
| ADD WPT (ADD WAYPOINT) | `TSBTN148` | the Entry page, appending a waypoint |
| MENU (FPL MENU) | `TSBTN149` | the FPL page's menu |

Each `TSBTN` key is a pyEfis button (`buttons/fpl-launch-*.yaml`, pyEfis
#692) whose stock binding runs `show screen: FLIGHTPLAN` and then
`flightplan page <fpl|dto|proc|catalog|entry|menu>`. The flight plan
instrument then takes the screen's knob, so the next turn works the page it
opened. Key 18 is the system menu, as on every page but one view: the audio
page's levels view puts AUX LEVEL + on key 18 (Bill's exception,
2026-12-07). That view needs a third key on its bottom row for the AUX
LEVEL row, every other key there is taken, and its listen view, one SHOW
press away, keeps MENU (see "The audio page").

The head writes no `FPLCMD` and no other flight plan key, and shows no plan
value. The page has no `focus`: opening it on the rail leaves pyEfis's
screen alone, so looking at the keys never takes the pilot off the PFD.
TSBTN144 to 149 came with this page, which with DCLTR2's slot 50 makes 50
touchscreen buttons per node (`s`). A pyEfis without #692 has no binding on these keys, and a
press there does nothing on the glass.

## The COM page

`config/tessera/com.yaml` (TESS6, AER-7228) is a fixed page for both COM radios
of `database/com_radio.yaml`, a row each: COM1 in keys 1 to 6, COM2 in keys 7
to 12. Every value is the radio's own report; a press only asks the radio, as
on the autopilot page. The third row is empty bar MENU at 18.

| Key (COM1, COM2) | Shows | A press |
|---|---|---|
| 1, 7: COMd ACTIVE | `COMACTFREQd`, MHz | nothing |
| 2, 8: FLIP-FLOP | the loop icon | writes `"<seq> SWAP"` to `COMCMDd`: the radio swaps active and standby |
| 3, 9: COMd STANDBY | `COMSTDFREQd`, MHz | pulses `TSBTN15d`: pyEfis's knob takes that standby frequency |
| 4, 10: VOLUME | `COMRXVOLd` | nothing |
| 5, 11: SQUELCH | `COMSQUELCHd` | nothing |
| 6, 12 | spare | |

The page and the six-page rail, as the firmware's own renderer draws it
(`images/tessera/README.md` has the commands):

![The COM page and the rail](images/tessera/com_page.png)

It shipped as a page per radio, `com_1.yaml` and `com_2.yaml`, each with the
frequency names and the TX, RX and standby RX lamps too. TESS6f (AER-7528) put
both radios on one page, to keep the rail inside its 7 slots (see "Rail
budget"), and dropped the two names and the three lamps from the head (Bill,
2026-12-06). They stay on the bus and on pyEfis's `com_radio` instrument. An
installed `connections/tessera.yaml` that the user edited still lists the old
pages, and the seeding never deletes their installed copies, so they still
load, with a warning to list `tessera/com.yaml` instead. The same goes for
`com1.yaml` and `com2.yaml`, the names before TESS6e (AER-7392), which Windows
reserves for its serial ports. An unedited installed copy is replaced with the
shipped one at start-up and needs nothing.

The page never writes a frequency. After FLIP-FLOP the two frequencies change
when the radio reports the swap; if it refuses, nothing changes. The knob's
tune goes to the radio as `COMSTDFREQSETd`, and shows when the radio reports
it. `COMSTDFREQSETd` and `COMCMDd` were added to the contract for this page;
`COMACTFREQSETd` was already in it. `COMCMDd` is the radio's command channel
(Bill's ruling on AER-7243), encoded as `FPLCMD` is: a swap is an action the
radio performs, not a value on the bus. The press takes seq one past the seq
of the command on the bus, so another writer on the channel never repeats a
seq. A radio plugin maps `SWAP` to its radio's own swap where the protocol has
one, and otherwise exchanges standby and active itself; the page never swaps
with two set writes. There is no `COMCMDACKd`: the swap's result is the
radio's report itself. The rail pulses `TSBTN151` (`focus`), so opening the
page gives the knob to COM1 standby, and a tap on COM2 STANDBY moves it to
COM2's. pyEfis gives the knob only to a value on the showing screen, so the
standby frequency must be on it. TSBTN151 and 152 came with the COM pages: 52
touchscreen buttons per node (`s`).

On the sim bench X-Plane is the radio (`xplane.rst`, "com"). It has no
volume, so VOLUME is never written and shows its initial value in amber (old).
A real radio's plugin writes it. `COMSQUELCHd` is pyEfis's squelch setting
(tol 0), so it never goes old.

## The NAV page

`config/tessera/nav.yaml` (NAVR2, AER-7760) is a fixed page for both NAV
radios of `doc/nav_radio_keys.md` (NAVR1), laid out as the COM page: NAV1 in
keys 1 to 6, NAV2 in keys 7 to 12, the third row empty bar MENU at 18. It is
the sixth page of the shipped rail, between COM and AUDIO (Lucide `compass`,
`lc:e09b`). Every value is the radio's own report; a press only asks the
radio.

| Key (NAV1, NAV2) | Shows | A press |
|---|---|---|
| 1, 7: NAVn ACTIVE | `NAVnFREQ`, MHz | nothing |
| 2, 8: FLIP-FLOP | the loop icon | writes `"<seq> SWAP"` to `NAVCMDn`: the radio swaps active and standby |
| 3, 9: NAVn STANDBY | `NAVnSTDFREQ`, MHz | pulses `TSBTN164` (NAV1) or `TSBTN165` (NAV2): pyEfis's knob takes that standby frequency, outer ring MHz, inner knob 50 kHz |
| 4, 10: IDENT | `NAVnID`, the ident the receiver decodes | nothing |
| 5, 11: NAVn CRS | `NAVnCRS`, the radio's course, degrees (`format: heading`) | pulses `TSBTN169` (NAV1) or `TSBTN170` (NAV2): pyEfis's knob takes that course, inner knob 1 degree, outer ring 10, push direct to the station |
| 6, 12 | spare | |

The page and the seven-page rail, as the firmware's own renderer draws it
(`images/tessera/README.md` has the commands). Left, both radios receiving a
station, NAV1 CRS 077 and NAV2 CRS north, 360; right, NAV2 on a channel with
no station, its IDENT blank:

![The NAV page and the rail](images/tessera/nav_page.png)

- **The page writes only `NAVCMDn` and the focus pulses.** It never writes a
  frequency or a course: the knob's tune goes to the radio as `NAVnSTDFREQSET`, from
  pyEfis, and shows when the radio reports it. A tune made in the sim or on
  the glass shows the same way. FLIP-FLOP takes seq one past the seq of the
  command on the bus, as on the COM page, so the head and pyEfis's
  `nav_radio` share the channel.
- **The knob.** The rail pulses `TSBTN164` (`focus`), so opening the page
  gives the knob to NAV1 standby, and a tap on NAV2 STANDBY moves it to
  NAV2's. These are pyEfis's `nav1-standby-focus` and `nav2-standby-focus`
  buttons (`focus: NAV1STDFREQ`, `NAV2STDFREQ`). pyEfis gives the knob only to
  a value on the showing screen, so a `nav_radio` for that radio must be on
  it. TSBTN164 and 165 came with this page (`s` went to 65; it is 66 since
  the map page's ORIENT). A pyEfis without the buttons has no binding on these keys, and a
  press there does nothing on the glass.
- **CRS is the radio's course (TESSCRS1).** It shows `NAVnCRS`, the setting
  pyEfis's `nav_radio` CRS box and the HSI's CRS edit write (NAVCRS1), whatever
  source the HSI is on, so a course can be set or preset on either radio from
  the head. A tap pulses pyEfis's `nav1-crs-focus` or `nav2-crs-focus` button
  (`focus: NAV1CRS`, `NAV2CRS`), and the knob sets the course as on the glass,
  turned and shown as it is written. As for the standby frequency, pyEfis
  gives the knob only to a `nav_radio` on the showing screen. It reads as the
  glass reads it, north 360 (`format: heading`), and a failed course is
  dashes. `NAVnCRS` has `tol: 0`, so it never goes old.
- **IDENT is blank while no station is received.** The receiver writes
  `NAVnID` empty and bad then (NAVR1), and that is not a failure, so the key
  is blank rather than red dashes, as pyEfis's `nav_radio` blanks its ident.
  The key's `blank_if_empty: true` does this; a failed ident, or a bad one
  that is not empty, is still dashes. A receiver that does not decode the
  ident (the SDR VOR) never writes it, so IDENT stays blank in amber.
- **Out:** ident audio (the audio page's NAV 1 and NAV 2 keys).

On the sim bench X-Plane is the receiver (`xplane.rst`, "nav"), and its
`navn_nav_id` stands in for the decode.

## The audio page

`config/tessera/audio.yaml` (AUD2, AER-7458) is the audio panel of
`doc/audio_panel_keys.md` (AUD0) on the hand-held head, the seventh page of the
shipped rail (Lucide `headphones`, `lc:e0f1`). Its keys are fixed by us, and the
configurator does not edit them (TESS8).

**Operating constraints.** Two things a pilot should expect on this page,
both by design (Bill, 2026-12-15, fix-gateway#540):

- **A MODE press resets the receivers.** Any press of MODE, from either head,
  puts every seat the new mode gives the radios back on COM 1 and COM 2, with
  NAV 1, NAV 2 and ADF off, and MKR as at first boot (lit at the crew's seats,
  dark in the cabin). A receiver someone lit at their seat, such as
  NAV 1 to hear an ident, goes dark on the next MODE press, whoever makes it,
  and has to be pressed again. Seats the mode takes off the radios go dark on
  every receiver.
- **COM 2 is dark at first boot.** On a new installation the page shows MODE
  ALL with COM 1 lit and COM 2 dark at every seat. The first press that lands
  on ALL lights COM 2.

A receiver lamp is what that seat hears, so the page always shows which of
these has happened. The same constraints, in the gateway's terms, are in
`audio.md`, "Operating constraints".

![The audio page: the listen view at the pilot's seat, the copilot's and a passenger's, and the levels view](images/tessera/audio_listen.png)

The top row is the same in both views: SEAT first, because every station key
acts on the seat it shows, then the aircraft's MODE, the seat's ISO and ALERTS,
the audio path and the view switch. The listen view's radios fill the two rows
below, with AUX on key 11 and keys 12 and 17 empty. Every receiver lamp is what
the seat hears: there is no RADIOS key over them. AUD0d (fix-gateway#428,
AER-8024) retired it, because a seat could show COM 2 lit with RADIOS off and
hear nothing, and MODE CREW left the cabin's receivers lit while turning RADIOS
off.

**The AUX input** (AUD0e, fix-gateway#429, AER-8182). AUX, key 11 of the
listen view, is lit while the seat hears the aircraft's AUX (music) input
(`AUDsAUX`). The levels view's bottom row is its level: AUX LEVEL (`AUDsAUXV`,
dB) and its - and + on keys 16 to 18. The mixer lowers the music at a seat by
the installed duck (`AUDAUXDUCK`, 12 dB unless the installer set it) while a
COM lit at that seat carries traffic; intercom speech does not lower it. The
page shows no duck: it is the mixer's, moment to moment, and the lamps show
only what the seat asked for. A MODE press leaves AUX as it was.

**MENU is on the listen view only.** On the levels view key 18 is AUX LEVEL
+, Bill's exception (2026-12-07) to MENU on every page: that row needs three
keys, and MENU is one SHOW press away on the listen view.

![The AUX input at the pilot's seat: the listen view, with MENU, and the levels view, without](images/tessera/audio_aux.png)

Left to right, top to bottom: the pilot's seat at first boot (mode ALL, mic on
COM1); the copilot's seat after `MODE ISO`, every receiver dark, off the radios as
the usual panels do (brief D3); a passenger's seat after `MODE CREW`, with no mic
select, isolated (ISO lit), every receiver dark, hearing the alerts and the AUX input, and MODE shown SET BY CREW; and the levels view, AUX LEVEL on its bottom row. Drawn by the firmware's
own renderer (`images/tessera/README.md` has the commands).

![The audio path: ANALOG, UNKNOWN, PENDING, and the audio plugin stopped](images/tessera/audio_path.png)

The audio path's cautions, `AUDPATH` 2, 4 and 5, and the page when the audio
plugin has stopped and `AUDPATH` is old: every lamp greyed, NO DATA.

| Key | Centre | Lit when | A press writes to `AUDCMD` |
|---|---|---|---|
| 1 | SEAT *s* | | nothing: the next station, 1 to `h` and round |
| 2 | MODE: ISO, CREW or ALL, as `AUDMODE` is 1, 2, 3 | | the mode after the one shown, ISO, CREW, ALL and round: `MODE CREW` from ISO, `MODE ALL` from CREW, `MODE ISO` from ALL. A mode press is a preset (brief D2), so landing on a mode applies it again. Only at seats 1 and 2: at a passenger's seat MODE shows the mode, captioned SET BY CREW, and takes no press (Bill, 2026-12-07) |
| 3 | ISO | `AUDsISO`: the seat is isolated, its mic off the intercom and the intercom out of its headset, its radios unchanged | `ISO s ON` when dark, `ISO s OFF` when lit |
| 4 | ALERTS | `AUDsALRT` | `LISTEN s ALRT ON` / `OFF`. ALWAYS ON at the crew's seats, with no press (I2) |
| 5 | AUDIO PATH: NONE, DIGITAL, ANALOG, SIM, UNKNOWN, PENDING | ANALOG, UNKNOWN and PENDING (`AUDPATH` 2, 4, 5) are amber, and so is NO DATA when `AUDPATH` is old | nothing |
| 6 | LEVELS / LISTEN | | nothing: the other view |
| 7, 9 | MIC 1, MIC 2 | `AUDsMIC` is 1, 2 | `MIC s 1` or `MIC s 2` when dark, `MIC s 0` when lit (intercom only). Grey, CREW ONLY, at a passenger's seat (I3) |
| 8, 10, 13-16 | COM 1, COM 2, NAV 1, NAV 2, ADF, MKR | `AUDsCOM1` ... `AUDsMKR` | `LISTEN s <source> ON` when dark, `OFF` when lit. At the pilot's seat, the COM the mic selects cannot be turned off (I1): the press is sent, refused, and the lamp stays lit |
| 11 | AUX | `AUDsAUX`: the seat hears the AUX (music) input | `AUX s ON` when dark, `AUX s OFF` when lit |
| 7, 10, 13, 16 (levels) | VOLUME, ALERT LEVEL, SQUELCH, AUX LEVEL | | nothing: `AUDsVOL` in dB, `AUDsALRTV` in dB above the alert floor, `AUDSQL`, `AUDsAUXV` in dB |
| 8, 9, 11, 12, 14, 15, 17, 18 (levels) | - and + | | `VOLSTEP s -2` / `+2`, `ALRTSTEP s -2` / `+2`, `SQLSTEP -1` / `+1`, `AUXSTEP s -2` / `+2` |
| 18 (listen) | the gear | | pulses `SYSMENU`. The levels view has none (Bill's exception, 2026-12-07) |

What the page keeps to, from the brief:

- **The head asks, the audio plugin decides.** A press writes one `AUDCMD`
  request and no other key. A lamp lights only from the state key the audio
  plugin writes, never from the press, so a refused request changes no lamp.
  The lamp's label says its state in words (ON, OFF, ALWAYS ON, CREW ONLY, NO
  DATA), as on the autopilot page, so a key reads without its colour.
- **Absolute targets, from the state shown.** A switch sends the state it does
  not show. The plugin keeps what each pushed page showed, and a press acts on
  the page the panel last accepted: its view, its station and its lamps. So two
  heads that both show a key dark both send ON, and the key ends on, where a
  toggle would end off. A press between a seat change and the panel's answer
  acts on the seat still shown.
- **One MODE key, stepped from the mode shown.** ISO, CREW and ALL exclude one
  another, so one key shows `AUDMODE` and a press asks for the mode after the one
  it shows, never the one after the last press. ISO is one press from ALL, the
  usual way into it. Two heads that both show ALL both ask ISO, and the aircraft
  ends in ISO. A refused request changes nothing. The cost: re-applying the
  mode shown, to undo per-seat changes, is three presses round, and the presets
  between apply on the way (each is absolute, so the last one is what stays).
- **Both heads control the whole aircraft** (Bill's ruling 4). The seat and the
  view are each head's own choice, kept by the plugin across an unplug and never
  written; every verb names its station. A rail tap opens the listen view and
  keeps the seat.
- **No step is sent twice.** A press writes once, and the plugin never resends
  a request (the condition on the `AUDCMD` grant, brief section 3). A page that
  goes unanswered is resent; the request is not.
- **Stale is removed.** `AUDPATH` is written once a second with a 2 s tol, so
  when the audio plugin stops it goes old. Then every lamp reads NO DATA, the
  levels are drawn as old, AUDIO PATH shows NO DATA in amber, and a press on a
  lamp, mode or level key writes nothing and flashes red. The seat and view keys
  still work.
- **The audio path is annunciated on the page.** ANALOG (the failover relays
  have dropped), UNKNOWN (a mixer is configured and silent) and PENDING (the
  mixer has not confirmed the routing for 2 s, the brief's NOT APPLIED) are amber.
  NONE, DIGITAL and SIM are white.
- **Short centres.** A lit ring draws over a centre wider than its inside,
  about 88 px: `TX COM1` drew as `X COM1`. So a lamp key's text is at most 6
  characters (`ALERTS` fits), the plugin refuses a longer one, and the mic keys
  read MIC 1 and MIC 2. Four wide capitals overrun it too, because the firmware
  draws 4 characters at its largest size and 5 one size down: the plugin sends
  a lamp or step centre of 4 or 5 characters with a space each side (` CREW `,
  ` COM 1 `), which the firmware draws at its smallest size, still centred. For the same reason AUDIO PATH's cautions are amber text
  with no ring. The seat's isolation key reads ISO, lit while the seat is
  isolated, as on the usual panels (Bill, 2026-12-07); ISOLATE is 7 characters.
  It stays distinct from MODE's ISO: MODE's centre is blue (`#4D8DFF`, the
  autopilot page's LVL blue) with no ring, and its caption is always MODE (or
  SET BY CREW), where the seat's ISO is a white or lit-green lamp captioned ON
  or OFF. Without the colour, a dark ISO lamp beside MODE at ISO differed only
  by its caption.
- **No knob focus.** The page has no `focus`, so opening it leaves pyEfis's knob
  alone (TESS8 D9).

A switch's verbs are `turn_on` and `turn_off`, not the brief's `on` and `off`:
YAML 1.1 reads a bare `on:` or `off:` key as true or false, and the plugin
refuses a press that has one, saying so.

## The link

| Step | What the plugin does |
|---|---|
| Open | Opens the port at 115200 and discards anything already waiting. |
| Handshake | Sends `{"cmd":"get_info"}`, again every second, and waits 2.5 s for the `info` answer: a panel that has just booted or re-enumerated on USB can lose a request, as Tessera's own host notes. A port that never answers is reported with the last lines it printed. It accepts only the GUITION board's two ids, `tessera-p4` and `tessera-p4-v3` (the build for a v3.x ESP32-P4 chip), with protocol 4, and anything else is refused and retried. Press events that arrive before the answer belong to an earlier session and are dropped unanswered. |
| Rail | Sends `AD_RAIL` with the keys button and one page button per later page, then `AD_VIEW keys` so the keys screen is in front. `AD_RAIL OK` arms rail taps. An `INVALID` answer to either is logged. |
| Ping | `AD_PING` every second, including while a push waits for its answer. The panel shows NO PC after 3.5 s of silence. |
| Push | Sends `AD_CONTEXT` when the shown page changed, then the page as `AD_CFG_BEGIN`, `AD_CFG_DATA` in 380-character chunks, and `AD_CFG_END`, but only when a shown value changed, the page differs from what the panel last accepted, and the previous push has been answered. |
| Answer | `AD_CFG_END OK n`: accepted. With no answer in 4 s the page goes once more, and a second silence resets the link. `INVALID` and `TOO_BIG 8192` are answers about the page, so the plugin logs them and stops pushing until the next connection. A page over 8,192 bytes is never sent. |
| Press | `{"type":"deck_event","button":N}` makes the key's writes, then `AD_FEEDBACK ok N`, or `AD_FEEDBACK alert N` when nothing was written. |
| Rail tap | `{"type":"rail","i":N}` shows page N and pulses its `focus`. |
| Banner | On a page with mode keys, `AD_NOTIFY warn 10 <APMSG>` for each new autopilot message, to a panel that reports `"notify":1`. `AD_NOTIFY INVALID` is logged once. |
| Clock | `AD_TIME YYYY-MM-DDTHH:MM:SS 24h` on connect, after a restart and every 10 minutes, from the host's system clock in UTC. The panel has no network clock and keeps no zone, so the clock at the foot of the rail and the idle clock show the host's UTC, with no "Z". `AD_TIME INVALID` (a host clock before 2024) is logged once, and the link stays up. |
| Restart | A new `bootId` is logged as a restart, as a warning when the `reset` reason is a crash or brownout. The rail, the page and the clock are sent again, and presses wait until the panel accepts the page. |
| Watch | `get_info` every `identify_interval` seconds. It catches a panel that restarted behind an open port, and two unanswered asks reset the link. |
| Unplug | A read or write error closes the port, and the plugin reopens it every `reconnect_interval` seconds. A write the panel does not take within 2 s is an error too, so a stuck link cannot hold the plugin. Each error is logged once, and a warning repeats every minute while the panel is away, with the time it has been down and the failed handshakes. |

The panel writes its layout to flash only when the key structure changes, and
at most once in 10 minutes (`main.cpp` `layout_remember`,
`LAYOUT_SAVE_INTERVAL_US`). Live value pushes never touch flash.

## Status

`get_status()` reports the port, whether it is connected, the firmware
version, the boot id, the shown page, and counters: connects, refused, failed handshakes (opened the
port but got no supported panel: silent or refused), pushes,
acks, resends, invalid, too big, presses, alerts, rails, rail taps, pings,
clock sets, notices, restarts. The last error is included too.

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
