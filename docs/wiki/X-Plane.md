# X-Plane

The `xplane` plugin feeds the database from X-Plane 11 or 12 over UDP, so a
panel can be flown on the bench before it is in an airplane. It reads X-Plane's
Data Output rows and named datarefs, and can write datarefs back.

Plugin reference:
[`doc/plugins/xplane.rst`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/xplane.rst).
It is off in the shipped config: set `XPLANE: true` and turn `DEMO` off, since
both write attitude (see [[Configuration]]). The plugin refuses to start while
`demo` is loaded.

## X-Plane settings

- **Data Output:** send the rows below by UDP to the gateway machine's address,
  port `udp_in` (49001).
- **Network:** the gateway sends to `udp_out` (49000), X-Plane's legacy receive
  port. The newer port (49010) does not accept dataref requests.
- The host firewall on the X-Plane machine must allow inbound UDP on 49000, or
  the dataref requests are dropped silently while Data Output still arrives.

## Settings

| Option | Default | Meaning |
|---|---|---|
| `ipaddress` | `127.0.0.1` | X-Plane's address, where requests and writes are sent |
| `udp_in` | `49001` | local port the gateway listens on |
| `udp_out` | `49000` | X-Plane's port |
| `recv` | `{}` | Data Output rows to keys |
| `datarefs` | `{}` | named datarefs to keys |
| `dataref_hz` | `10` | dataref update rate requested |
| `rref_resubscribe` | `5.0` s | how often the dataref requests, the RPOS request and the `dataref_writes` values are resent, so they survive an X-Plane restart |
| `rpos_hz` | `0` (off; `0` in the shipped file) | position from X-Plane's RPOS message in double precision, at this rate in Hz, below |
| `dataref_writes` | `{}` | keys written back to datarefs |
| `send`, `send_interval` | `{}`, `0.1` s | keys sent as Data rows (commented out in the shipped file) |
| `tank_unusable` | off (the aircraft profile, `~/makerplane/pyefis/config/aircraft_profile.json`, in the shipped file) | X-Plane reports a tank's whole contents; with this set, each tank's unusable fuel from the profile comes off before `FUELQn` is written, so `FUELQn` reads usable fuel (never below 0). A tank the profile gives no unusable fuel, or no file there, is written unchanged. `true` is the default path |
| `autopilot` | off (`enabled: true` in the shipped file) | X-Plane as the autopilot source, below |
| `adf` | off (`enabled: true` in the shipped file) | X-Plane as the ADF receiver, below |
| `com` | off (`enabled: true` in the shipped file) | X-Plane as the COM radios, below |
| `nav` | off (`enabled: true` in the shipped file) | X-Plane as the NAV radios, below |
| `xpdr` | off (`enabled: false` in the shipped file) | X-Plane as the transponder, below |
| `audio` | off unless `preferences.yaml.custom` has `audio_mixer: xplane` | X-Plane as the audio panel's mixer, below |
| `crossfill` | off (`enabled: false` in the shipped file) | the loaded flight plan sent to X-Plane's navigator, below |
| `trim` | on unless the block says `enabled: false` (`enabled: true` in the shipped file) | X-Plane's trim positions, below |

## Data Output rows (`recv`)

Each row index maps its eight values to keys; `_` skips a value. The shipped
file, laid out for X-Plane 12:

```yaml
recv:
  3:  [IAS, _, TAS, GPS1GS, _, _, _, _]
  17: [PITCH, ROLL, _, _, HEAD, MAGVAR, _, _]
  20: [GPS1LAT, GPS1LONG, _, AGL, _, _, _, _]
```

It also maps rows 4 (`VS`, `ALAT`) and 18 (`AOA`, `GPS1TRACK`, `VPATH`).
The sim's position, height, ground speed and track go to position slot 1
(`GPS1LAT` and the rest), and compute's position select copies one slot into
`LAT`, `LONG`, `TALT`, `GS` and `TRACK` (see [[Architecture]] → *The compute
plugin*). Naming `GPS2` keys instead puts the sim in slot 2. A row or dataref
that still names `LAT` or another canonical position key, as a file edited
before the slots existed does, is written to slot 1, with one warning. If another
source already holds the slot, the plugin logs an error and writes no
position to it.
Row 20's MSL slot is not mapped: it is true altitude, whatever the altimeter
setting. `ALT` comes from a named dataref instead, below. So does `ROT`, from
`sim/flightmodel/position/R` in deg/s: row 16's rates are labelled rad/s, and a
row has no scale.
Values of -999 (X-Plane's "no data") are dropped.

A key has one path. A key also mapped under `datarefs:` is read there only:
its row slot is ignored, with one warning naming it.

## Named datarefs (`datarefs`)

`KEY: dataref`, `KEY: [dataref, scale]`, `KEY: [dataref, scale, offset]`
(written as value x scale + offset, for a unit with another zero), or
`KEY: [dataref, {code: value}]` for a dataref whose codes differ from the
key's. With a map, the rounded dataref value is looked up, and a code not in
the map writes 0:

```yaml
datarefs:
  EXTCRS:  sim/cockpit/radios/gps_course_degtm
  EXTCDI:  [sim/cockpit/radios/gps_hdef_dot, 0.4]
  NAV1TYPE: ["sim/cockpit/radios/nav_type[0]", {3: 1, 4: 2, 5: 2}]
  OILT1:   ["sim/cockpit2/engine/indicators/oil_temperature_deg_C[0]", 0.555556, -17.7778]
```

The shipped file subscribes the X-Plane GPS as the external navigator
(`EXTCRS`, `EXTCDI`, `EXTTF`, and its glidepath `EXTGSI`/`EXTGSF`; select it
with `GPSSRC` = 1, see
[[Flight Plan Engine]]), its OBS state and course (`EXTSEQ`: 0 normal, 1 OBS,
2 suspended; `EXTOBSCRS`; X-Plane 12.1 or later, read only, for comparing with
the engine), both NAV radios' deviation, glideslope,
TO/FROM and tuned navaid type (`NAV1TYPE`/`NAV2TYPE`: 1 VOR, 2 localizer, 0
anything else), the VOR bearings, `ALT`, the indicated altitude, from
`sim/cockpit2/gauges/indicators/altitude_ft_pilot` (at the pilot-side baro
setting, which the autopilot block keeps in step with `BARO`, so the altimeter
setting moves the tape), and `GPS1TALT`, the MSL height, from
`sim/flightmodel/position/elevation`. A config that maps a slot's `LAT` but
nothing to its `TALT`, such as one copied from an older release, gets that
subscription added by the plugin, which logs that it did. The OBS courses (`NAV1CRS`, `NAV2CRS`)
and `HEADBUG` are not read here: the autopilot block keeps them in step with
the sim. With that block off, add them back here as plain reads, one way only.

It also maps engine 1's gauges: `TACH1`, `MAP1`, `OILP1`, `OILT1`, `CHT11` to
`CHT16` and `EGT11` to `EGT16` (always degC, from the `flightmodel2`
`*_CYL_cel` datarefs), `FUELF1`, `FUELP1`, and tanks 1 and 2 as `FUELQ1` and
`FUELQ2` (X-Plane's kg converted to gal and gal/hr at 6.0 lb per gal). The
shipped `OILT1` row converts degF to degC, because X-Plane's oil temperature
dataref is in the aircraft's own unit and the SR22's is degF. For an aircraft
whose oil temperature is in degC, use the plain dataref.

## Position in double precision (`rpos_hz`)

Row 20 and the datarefs carry latitude and longitude as 32-bit floats, which
in the contiguous US moves the position on a grid of about 0.42 m north-south
and 0.7 m east-west. With `rpos_hz` above 0, the plugin requests X-Plane's
`RPOS` message at that rate and writes `GPS1LAT`, `GPS1LONG` and `GPS1TALT`
(feet, from metres) from its double-precision fields.

- Row 20's latitude and longitude slots and the `GPS1TALT` dataref are then
  not read; one warning at start names them. `GPS1GS` and `GPS1TRACK` stay on
  rows 3 and 18.
- The request is resent every `rref_resubscribe` seconds, and at once when
  X-Plane is heard again after a silence. When the plugin stops it sends rate
  0, which stops the stream.
- RPOS is requested only while the plugin holds position slot 1.
- **One gateway per X-Plane.** X-Plane keeps one RPOS stream: the latest
  request takes it, and a rate-0 request from anyone stops it. Two gateways
  with `rpos_hz` set on one sim take position from each other. When RPOS
  stops for 2 s while X-Plane still sends its other data, the plugin logs a
  warning once, and again when it is back. The shipped file leaves it off; set
  it only in the gateway that feeds the display.

## Writing back (`dataref_writes`)

```yaml
dataref_writes:
  NAVSRC: [sim/cockpit2/radios/actuators/HSI_source_select_pilot, {0: 0, 1: 1, 2: 2, 3: 2}]
```

A write is sent when the key changes, again every `rref_resubscribe` seconds,
and at once when X-Plane is heard again after more than 1 s of silence (a
flight reload or a restart), so the sim cannot drift from the bus. A
`{code: value}` table after the dataref sends an index key in X-Plane's
numbering; a code it does not list sends nothing. The shipped entry sends
`NAVSRC`, a second GPS (3) as X-Plane's one GPS, so X-Plane's pilot HSI source
follows the source selected on the panel, and the sim's own autopilot tracks
it. An edited `xplane.yaml` that still names the retired `XPHSISRC` sends
`NAVSRC` the same way, with a warning to rename it.

## GPS steering

There is no setting for this. While `GPSSRC` is 0, the plugin sets X-Plane's
`sim/operation/override/override_gps` and writes the [[Flight Plan Engine]]'s
`FPLCRS`, `FPLCDI` and `FPLTF` into X-Plane's GPS course, deviation and
TO/FROM, so the sim's autopilot in NAV on GPS flies the panel's needle. It is
a course and a deviation only: no roll steering. An `FPLTF` that is old, bad
or failed is written as TO, so an armed NAV can still capture.

- X-Plane gets its own navigator back when `GPSSRC` goes to 1, when
  `FPLCRS` or `FPLCDI` is old, bad or failed, when no leg is active
  (`FPLSTATE` 0), and when the plugin stops. The release is resent for 1 s,
  and is also sent for 1 s when the plugin starts, so a flag an earlier run
  left set is cleared.
- While X-Plane is steered, its GPS datarefs read back an echo. So the keys
  read from them (`EXTCRS`, `EXTCDI`, `EXTTF` and the rest) are held `old`
  and not written, until 1 s after the release.
- If the gateway dies while steering, the in-sim plugin
  [xplane-fpl-bridge](https://github.com/billmallard/xplane-fpl-bridge) 0.2.0
  or later clears the flag when the crossfill link that said it was steering
  goes quiet (below). With crossfill off, `XFILL` 0 or an older in-sim plugin,
  X-Plane flies the last needle written until a restarted gateway, or an
  X-Plane restart, clears it.

## Autopilot (`autopilot`)

```yaml
autopilot:
  enabled: true
```

With this block on, X-Plane is the autopilot source. A control head writes a
request to `APCMD` as one `"<seq> VERB"` line; the plugin presses the matching
X-Plane autopilot command. It writes what X-Plane reports into the autopilot
keys: `APENG`, `FDENG`, `YDENG`, the lateral and vertical modes (`APLAT`,
`APLATARM`, `APVERT`, `APVERTARM`), `APALTCAP`, `APALTREF`, the flight director
(`FDPITCH`, `FDROLL`), the requests this aircraft's autopilot supports
(`APCAPS`), `APMSG`, `APDISC` and `APDISCSRC`. A request is never replayed: only a write of
`APCMD` after start counts, once.

- `APDISC` latches whenever the sim's servos disengage, and `APDISCSRC` says
  whose the disconnect was. `PILOT` follows an `AP` or `DISC` this plugin
  sent while engaged, or a press of `disc_switch`; its alert clears itself
  after `pilot_disc_s` (5 s). Anything else is `AUTO` and holds until
  `disc_switch` is pressed again with the autopilot off, or `DISC` acknowledges
  it. A disconnect from the sim's own yoke button is `AUTO`: X-Plane does not
  report it.
- `disc_switch: <KEY>` (unset as shipped) names a bool FIX key, such as a
  `BTNn`, that stands in for the stick's disconnect switch on the bench.
- The mode keys change only when X-Plane reports the new mode. A request it
  cannot honour sends nothing and gives the reason on `APMSG`.
- State is written only while every dataref the adapter subscribes has been
  heard within 1 s. When X-Plane goes quiet, nothing is written and the keys go `old`.
- `ALTSEL`, `VSSEL`, `IASSEL`, `HEADBUG`, `NAV1CRS`, `NAV2CRS` and `BARO` are
  kept in step with the sim's pilot-side dials, both ways. A change on the bus
  is written to the dial; a dial that has not followed within 2 s keeps the
  sim's value.
- `HEADBUG` is moved with X-Plane's own heading knob commands, one degree at a
  time the short way round, never written directly. The walk stops within
  half a degree, and the bus keeps the pilot's value.
- The adapter subscribes its own datarefs. A row for one of the keys above
  under `datarefs:` or `dataref_writes:` is ignored, with a warning.
- It stays off, and logs why, when the database has no autopilot keys
  (`database/autopilot.yaml`).
- `raw_log: <path>` appends every change of its datarefs to a file, as JSON
  lines.
- `commands: false` (default `true`) keeps only the settings above in step
  and does nothing else: it reads no `APCMD`, presses no autopilot command
  and writes no `AP*` or `FD*` key, so another autopilot source (the
  `guidance` plugin, [[Plugins]]) can hold the autopilot keys. `VSSEL` and
  `IASSEL` then go only from the bus to the sim, which is set back to the
  bus's value if its dial moves by itself.

When X-Plane is not the autopilot source (this block off, or
`commands: false`) and another source reports the autopilot engaged
(`APENG`), the plugin presses X-Plane's `servos_fdir_off` whenever X-Plane's
own servos or flight director read on, once a second until they read off,
so the two autopilots never fly at once. It presses nothing while
`xplane_inner` uses X-Plane's servos as the inner loop.

The key contract is in
[`doc/autopilot_keys.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/autopilot_keys.md).

## ADF (`adf`)

```yaml
adf:
  enabled: true
  frequency_scale: 1.0     # X-Plane's adf1_frequency_hz times this is kHz
```

With this block on, X-Plane is the ADF receiver. The adapter subscribes its
own datarefs; do not add ADF rows to `datarefs:` or `dataref_writes:`.

- `ADF1RB`, the relative bearing, clockwise from the nose, wrapped to 0..360.
  It is `fail` while the sim's ADF is off or in ANT, which measure no bearing,
  and `bad` while no station is received.
- `ADF1MODE`: 0 OFF, 1 ANT, 2 ADF, 3 BFO, both ways. X-Plane's test position
  writes it `fail`. A mode written on the bus is sent to the sim's ADF power
  switch and held as a tune is; the bearing follows the mode the sim is in.
- `ADF1FREQ`, kHz, both ways: a change on the bus is written to the sim and
  held on the bus until the sim shows it, or for 2 s.
- State is written only while every ADF dataref has been heard within 1 s, so
  when X-Plane goes quiet the keys go `old`.
- It stays off, and logs why, when the database has no `ADF1RB`, `ADF1MODE`
  or `ADF1FREQ`.

`compute` makes `ADF1BRG`, the magnetic bearing to the station, as `HEAD` +
`ADF1RB` with the flags of both, and routes it to a bearing pointer when
`BRG1SRC` or `BRG2SRC` is 4.

## COM radios (`com`)

```yaml
com:
  enabled: true
  radios: [1, 2]           # the default
  frequency_scale: 1.0     # the sim's frequency datarefs times this is kHz
```

With this block on, X-Plane is the COM1 and COM2 radio behind
`database/com_radio.yaml`. The adapter subscribes its own datarefs; do not add
COM rows to `datarefs:` or `dataref_writes:`.

- `COMACTFREQd` and `COMSTDFREQd`, MHz, from the sim's 8.33 kHz active and
  standby frequencies. A value outside 118.000 to 137.000 is written `fail`.
- The panel asks; the sim decides. `COMACTFREQSETd` and `COMSTDFREQSETd`
  (kHz, 0 ignored) tune the active and standby side. A request outside
  118000 to 137000 kHz is refused with a warning. Each write is a request, so
  the same frequency asked for twice is sent twice. Of several standby tunes
  queued between two commands, only the newest is sent.
- `COMCMDd` is the radio's command channel, `"<seq> VERB"` as `FPLCMD` is.
  `SWAP` presses X-Plane's flip-flop, once per write. Any other verb is
  refused with a warning.
- `COMACTNAMEd` and `COMSTDNAMEd`: X-Plane names no frequency, so a name comes
  from `COMACTNAMESETd` written within 1 s of `COMACTFREQSETd`. The name moves
  to standby on a swap and shows only while the sim reports that frequency on
  that side; any other frequency has an empty name.
- The bus shows what the sim reports, never the request. X-Plane has no COM
  transmit, receive, volume or squelch, so those keys are not written and go
  `old`.

## NAV radios (`nav`)

```yaml
nav:
  enabled: true
  radios: [1, 2]           # the default
  frequency_scale: 10.0    # the sim's frequency datarefs (10 Hz units) times this is kHz
```

With this block on, X-Plane is the NAV1 and NAV2 radio behind the NAV radio
keys (`doc/nav_radio_keys.md`, NAVR1). The adapter subscribes its own
datarefs; do not add NAV frequency rows to `datarefs:` or `dataref_writes:`.
The `sdr_vor` plugin refuses to start when X-Plane writes any key of its
slot, and names them: leaving NAV2 to it takes `radios: [1]` and no NAV2 or
VOR2 rows in `datarefs:`.

- `NAVnFREQ` and `NAVnSTDFREQ`, MHz, from the sim's active and standby
  frequencies. A value outside 108.00 to 117.95 is written `fail`.
- `NAVnID`: the station the sim's receiver hears, from `navn_nav_id`. Empty
  and `bad` while there is none.
- The panel asks; the sim decides. `NAVnFREQSET` and `NAVnSTDFREQSET` (kHz)
  tune the active and standby side. A request that is not a 50 kHz channel in
  108000 to 117950 kHz is refused with a warning. Each write is a request, and
  of several standby tunes queued between two commands only the newest is
  sent.
- `NAVCMDn` = `"<seq> SWAP"` presses X-Plane's flip-flop, once per write. Any
  other verb is refused with a warning.
- The bus shows what the sim reports. A side with a request on its way keeps
  its value until the sim shows it, or for 2 s, and a swap moves both sides
  at once. A tune made in the sim shows at once.

## Transponder (`xpdr`)

```yaml
xpdr:
  enabled: false
  vfr_code: 1200           # the code VFR sets; four digits 0-7, or the adapter stays off
```

With this block on, X-Plane is the transponder behind the transponder keys
(`doc/transponder_keys.md`, XPDR1). The adapter subscribes its own datarefs;
do not add transponder rows to `datarefs:` or `dataref_writes:`.

- `XPDRCODE`, `XPDRMODE`, `XPDRREPLY` (the reply light), `XPDRIDENT` and
  `XPDRFLTID` from the sim. A code with a digit 8 or 9 is written `fail`. With
  the transponder failed in the sim, every one is written `fail`. X-Plane has
  no transponder altitude or ADS-B Out state: `XPDRALT` and `XPDRADSB` are
  not written.
- The panel asks; the sim decides. `XPDRCMD` = `"<seq> VERB [arg]"`:
  `CODE dddd`, `VFR`, `MODE OFF|STBY|ON|ALT|GND`, `IDENT`, `FLTID id` (up to
  7 letters and digits). A code with a digit 8 or 9, or another verb, is
  refused with a warning.
- The bus shows what the sim reports. A code or mode with a request on its
  way keeps its value until the sim shows it, or for 2 s.

## Trim positions (`trim`)

```yaml
trim:
  enabled: true            # on without the block; false turns it off
```

The plugin writes the trim positions from X-Plane's `elevator_trim`,
`aileron_trim` and `rudder_trim` datarefs: `TRIMP` (+ nose up), `TRIMR`
(+ right wing down) and `TRIMY` (+ nose right), each the sim's ratio times
100, so 100 and -100 are the stops and 0 is neutral. The keys are held `old`
until X-Plane first answers and whenever it has been silent for 1 s, and a
value that is not a number is written `fail`. While a `mavlink` plugin
without `inner_loop` is loaded it writes these keys itself, and this adapter
writes nothing, said once in the log. Do not add trim rows to `datarefs:`.

## Audio panel mixer (`audio`)

```yaml
audio:
  enabled: true
  stations: [1, 2]         # the default; station 2 needs X-Plane 12
```

With this block on, X-Plane stands in for the audio panel's mixer on the sim
bench, beside the `audio` plugin with `mixer: xplane` ([[Plugins]]). Left
without `enabled:`, the block is on when `preferences.yaml.custom` has a
top-level `audio_mixer: xplane`. The adapter subscribes its own datarefs; do
not add them to `datarefs:` or `dataref_writes:`.

- When `AUDSEQ` changes, stations 1 and 2's mic select (`AUDhMIC`, COM1 or
  COM2; 0 is not sent) and receiver listens (`AUDhCOM1` to `AUDhADF1` and
  `AUDhMKR`) go to X-Plane's pilot and copilot audio panels.
  X-Plane's automatic COM listen is held off.
- The same datarefs are read back. When they all hold the block, `AUDACK` is
  written that `AUDSEQ`.
- A switch clicked in the sim writes `AUDACK` 0 at once, and is put back after
  1 s off the block.
- `AUDMIXER` is written 3 (SIM) while X-Plane answers.
- What you see in the sim's audio panels follows the audio panel's
  operating constraints (`doc/plugins/audio.md`). A MODE press resets the
  pilot's and the copilot's listen switches to COM1, COM2 and the marker
  (NAV1, NAV2 and ADF off), or turns every switch off at a seat the mode takes off the radios.
  At first boot COM2's listen switch is off until the first ALL press.

Nothing is sent until the `audio` plugin has written `AUDSEQ`. Stations 3 and
up, the intercom, isolation, the levels, the alert tones and the AUX (music)
input are gateway state only: X-Plane models none of them. An AUX request
sends nothing to the sim, and `AUDACK` still follows its `AUDSEQ`.

## Flight plan crossfill (`crossfill`)

```yaml
crossfill:
  enabled: true
  host: 192.168.1.20       # the X-Plane machine; default ipaddress
  port: 49820              # the default
  device: 0                # 0 pilot-side navigator (default), 1 copilot side
  # raw_log: <path>        # every line to and from the in-sim plugin, as JSON lines
```

With this block on, the plan the [[Flight Plan Engine]] has loaded is sent to
X-Plane's own navigator (the G1000, GNS 530 or FMS), read back and checked.
With `XFILL` 2, an edit made in X-Plane's navigator is also brought back.
It needs the in-sim plugin
[xplane-fpl-bridge](https://github.com/billmallard/xplane-fpl-bridge) in
X-Plane 12.1 or later. That plugin listens on TCP 49820, on `127.0.0.1` unless
its `config.txt` sets `bind = <LAN address>`; the link has no authentication,
so open the port to the gateway's machine only.

- A plan is sent on each new `FPLLDSEQ` (a commit the engine accepted), on
  connect, and when `XFILL` is turned on, unless X-Plane already holds it.
- A plan is sent only on the ground, while `IAS` is below `IAS.Vgnd`. In
  flight it is held (`XP HELD IN FLIGHT`), and so it is while `IAS` is old,
  bad or failed or `IAS.Vgnd` is unset (`XP HELD NO IAS`). It goes once the
  aircraft is on the ground. Loading a plan puts X-Plane's navigator on its
  first entry, and nothing puts it back on its leg reliably.
- The first and last fix must be airports. Waypoints, user points and airways
  (fix by fix) are sent. SIDs, STARs and approaches go by their coded idents,
  from the segment table's `PID`, `TRN` and `RWY` fields, and X-Plane builds
  their legs from its own navdata. A procedure row with no `PID` is left out,
  and `XFMSG` names it (`XP NO SID`, `XP NO STAR`, `XP NO APPROACH`).
  Altitude and speed constraints are not sent. At most 100 entries.
- After loading, every entry is read back. Unless all are there, in order,
  with the type sent and within 0.5 nm (1 nm for an airport), and each
  procedure's legs match the slots, the in-sim plugin rolls back and X-Plane
  keeps the plan it had.
- `XFILL` (0 off, 1 send, 2 both ways; initial 1) is the pilot's switch, and
  `state_persist` keeps it across a restart.
- With `XFILL` 2, an edit made in X-Plane is put on the `XF*` keys
  (`doc/flightplan_keys.md`). The pyEfis display configured as the importer
  rebuilds it from its own navdata and commits it as an ordinary edit, or
  refuses the whole plan and says why. With no answer in 15 s, `XFMSG` reads
  `XP NOT TAKEN`. If an edit in the sim meets a commit on the panel, the panel
  wins: `XP EDIT LOST`, and X-Plane is sent the panel's plan. At start, with
  no plan loaded, X-Plane's plan is taken (`XP TAKEN 4`).
- X-Plane's active leg is read, never set. With `GPSSRC` 1 the engine
  follows it through `FPLCMD`: a difference that lasts `follow_window_s`
  (20 s) sends `ACT`, and a jump made by the pilot in the sim is followed
  after 2 s, as `DTO` when X-Plane flies direct from the present position,
  else `ACT`. X-Plane past the MAP while the engine is suspended there sends
  `RESUME`. A pilot `SUSP` or `OBS` on the engine is never overridden.
  `XFMSG` reads `XP LEG SET`, or `XP LEG REFUSED` when the engine refuses or does not answer.
  With `GPSSRC` 0 the sim cannot be made to follow, and a difference that
  lasts the window reads `XP LEG DIFFERS`.
- `XFSTAT`: 0 no link, 1 in step, 2 syncing, 3 partial, 4 differ. It has a
  `tol` of 3 s, so it goes `old` when the link stops.
- `XFMSG` says what happened, for example `XP SENT 6`, `XP NO APPROACH`,
  `XP NO FIX BLOSS`, `XP MOVED GVO 0.6NM`, `XP EDITED IN SIM`,
  `XP HELD IN FLIGHT`, or `XP NO LINK` while crossfill is on and the in-sim
  plugin cannot be reached.

## Staleness

The plugin has no timeout of its own. When X-Plane stops sending, keys go `old`
through their `tol` (`PITCH` 300 ms, `IAS` 2 s, `EXTCRS` 5 s), and the panel
flags them.
