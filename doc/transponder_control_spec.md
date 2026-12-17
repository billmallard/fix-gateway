# Transponder control head (XPDR0, CAP-714)

**Status: PROPOSAL (Product, 2026-12-17, AER-8334, billmallard/fix-gateway#590).**
The key contract in section 4 waits on Architecture's review. Nothing here is built,
and no key in it is minted until a build item (section 11) is promoted.
**Architecture reviewed the key contract on 2026-12-17 (AER-8341)**: the three design
calls in 4.2 pass, and the amendments are applied here (no `XPDRVFRCODE` key; the
CAN-FIX bridge is plugin code in XPDR6, not `map.yaml` rows; the register classes, the
RREF base and the 9.1 block's citations).

Bill, 2026-12-16, on XPDR0: "This is the correct path. Also add an instrument for this
in the Panel Editor and any CAN-FIX keys we need. A spike with product and architecture
review might be good to further develop the spec." The path is the one COM and NAV
took (NAVR1-NAVR4): a bus contract, X-Plane as the transponder, a Tessera page, a glass
instrument and the configurator entry, built before any real box is on the bus.

Read for this spec on 2026-12-17: fix-gateway `dev` at `b8ad5ba4`
(`config/database/com_radio.yaml`, the NAV and ADF blocks of
`config/database/ahrs.yaml`, `plugins/xplane/com.py`, `nav.py`, `adf.py`, `adapter.py`,
`database/writers.yaml`, `tools/check_key_writers.py`, `config/tessera/com.yaml` and
`nav.yaml`, `plugins/tessera/page.py`, `config/canfix/map.yaml`,
`plugins/data_recorder/g3x.py`, `doc/nav_radio_keys.md`, `doc/audio_panel_keys.md`);
pyEfis `dev` at `1b8bab13` (`instruments/radio/__init__.py`,
`instruments/gauges/radio_tuning.py`, `screens/screenbuilder_factory.py`,
`docs/safety/fha_avionics_stack.md`); makerplane-data `dev` at `7e6d251`
(`docs/control_bindings.md`, `configurator/public/editor.html`); canfix-spec `master` at
`1df7a8e` (`src/parameter_list.rst`, `src/canfix.json`, `src/intro.rst`,
`src/datatypes.rst`); MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` (`main`, sections 3,
5 Phase 3, 9 and 9.1); the FAA sources in section 9; X-Plane's dataref master list
(section 6).

## 1. The problem, in builder terms

A builder with a remote transponder controls it from the display, or buys a
panel-mount transponder with its own head. pyEfis has no way to set a squawk code, press
IDENT or change the mode, and fix-gateway has no transponder keys at all. The only
mention is two blank columns in the G3X-format recorder
(`plugins/data_recorder/g3x.py:152-153`, "Transponder Code" and "Transponder Mode",
no FIX key). The roadmap's Phase 3 plan, "the GNX-375 *is* the Mode S / ADS-B-Out
transponder -- add a control-head path (squawk / IDENT / mode) over its serial/control
interface" (roadmap section 5), is blocked: the `garmin_gnx375` plugin has never
received data from real hardware (CAP-209, GNX1).

CAN-FIX already names the transponder: Transponder Commands, 274-275, BYTE, discrete
bits `b0 = IDENT; b1 = ALT; b2 = STBY; b3 = VFR; b4 = OFF; b5 = Squat`
(`src/parameter_list.rst:124-135`), and Transponder Code, 1236, `USHORT[4]`
(`:2127-2131`). Nothing on our bus uses either.

## 2. Thesis line

`PRODUCT.md`, transmit side (`makerplane/PRODUCT.md:163`): "Regulated hardware -
interface with commercially available options only." The transmitter stays a certified
COTS box. What we build is the control and display of it: software on the display and
gateway the builder already has, which is preference (a) of capability per dollar.

## 3. What the field offers, at what price

From the ledger's baseline (`CAPABILITIES.md` header: SkyView, G3X and GRT; CAP-714 is
"all three") and the 2026-11-27 baseline research
(`makerplane/product/research/2026-11-27-baseline.md`). No new market research was done
for this spec.

- **Control from the display is unpriced baseline** in all three. The builder still buys
  the remote transponder: Garmin GTX 45R $4,180 or GTX 35R $2,765 (street, Aircraft
  Spruce, read 2026-11-27), Dynon SV-XPNDR-263 $2,772 (list, Dynon order form
  April 2026, read 2026-11-27). The links are in the research file.
- **The price to beat for the control function is therefore $0 extra** on a display the
  builder already owns. A transponder with its own head is the alternative the builder
  weighs; its price is not in our research files and is not quoted here.
- **What we can add that the field does not advertise:** a code entered on the glass is
  sent as one complete code, so the transponder never passes through 7500, 7600 or 7700
  on the way to a routine code (section 5.2). That follows AIM 4-1-20.e.1; it is not a
  claim about any vendor's behaviour.

## 4. The bus contract (for Architecture's review)

### 4.1 The rule: the transponder reports, the pilot asks

The same rule as COM and NAV (`doc/nav_radio_keys.md`): the transponder's adapter is the
one writer of what the bus shows, and a head never shows a request, only the report.
One transponder per aircraft, so the keys carry no index. A second transponder would
take an index on every key, decided when one exists.

| Key | Type | Meaning | Writer |
|---|---|---|---|
| `XPDRCODE` | int, 0 to 7777 | The code the transponder is set to, as four octal digits written in decimal (1200 is 1200). A digit 8 or 9 is never a code: the adapter writes it `fail`. tol 2000 | The transponder adapter, one writer (class (a)) |
| `XPDRMODE` | int enum | `0` OFF, `1` STBY, `2` ON (Mode A, no altitude), `3` ALT (altitude reporting), `4` GND (the box's ground mode), `5` TEST. What the box is doing, including a GND it chose itself. tol 2000 | The transponder adapter |
| `XPDRREPLY` | bool | The reply indicator: true while the transponder is replying. tol 2000 | The transponder adapter |
| `XPDRIDENT` | bool | True while the IDENT period is running. tol 2000 | The transponder adapter |
| `XPDRALT` | int, ft | The pressure altitude the transponder is reporting, in its 100 ft steps. tol 2000 | The transponder adapter, when the box exposes it. X-Plane does not: `no_writer` on the bench |
| `XPDRADSB` | bool | ADS-B Out transmitting. `fail` when the box reports an ADS-B Out fault. tol 2000 | The transponder adapter, when the box exposes it. X-Plane does not: `no_writer` on the bench |
| `XPDRFLTID` | str, up to 8 characters | The flight ID (aircraft identification) the box is transmitting. tol 2000 | The transponder adapter, when the box exposes it |
| `XPDRSPECIAL` | int enum | `0` none, `1` 7500, `2` 7600-7677, `3` 7700-7776, `4` 7777. Derived from `XPDRCODE` and carries its flags. tol 2000 | `compute`, one function (`xpdr_special`), the one writer |
| `XPDRCMD` | str | Command channel, `"<seq> VERB [arg]"` as `COMCMDn`, `NAVCMDn` and `FPLCMD`. tol 0 | The panel and the Tessera page, by seq (class (c)) |

`XPDRCMD` verbs. Every verb but `IDENT` is an absolute target, never a toggle:

| Verb | Asks the transponder to | CAN-FIX (section 7) |
|---|---|---|
| `CODE dddd` | set code `dddd`, four digits 0-7 | new parameter (Transponder Code Request) |
| `VFR` | set its configured VFR code (section 6, `vfr_code`; a COTS box's own setting) | 274 b3 |
| `MODE OFF` / `STBY` / `ON` / `ALT` / `GND` | change mode | 274 b4 / b2 / new b6 / b1 / new b7 |
| `IDENT` | start the IDENT period | 274 b0 |
| `FLTID xxxxxxxx` | set the flight ID | new parameter (Flight ID) |

- **The transponder acts on every write.** The same code asked for twice is set twice,
  and two `IDENT`s are two IDENT periods (the box decides whether the second restarts
  the first). A verb the box does not have, or a code with a digit 8 or 9, is refused
  and logged. Nothing is clamped.
- **No acknowledgement key.** The result of a command is the transponder's report.
- **No special code is ever refused.** 7500, 7600 and 7700 are entered like any other
  code. The heads annunciate them (section 5.3); they never ask "are you sure". This is
  the standing rule, annunciate and never restrict.
- **The VFR code is the transponder's configuration, not a key** (Architecture,
  AER-8341). A COTS box keeps its own VFR code and applies it on 274 b3, so a FIX key
  would be a second home for that setting, and a panel-plus-configurator key would be
  one more two-writer `kind: setting` (there are 7 today). The X-Plane adapter takes
  `vfr_code` from its config block (section 6), which config pull can write as it writes
  the Intercom lines (makerplane-data `pyefis_data/config_pull.py:1763-1998`). Making it
  changeable from the glass would be a new setting key, and that is Bill's.
- **In the writer register** (`database/writers.yaml`), the X-Plane adapter is each
  reported key's `sim` writer, as for `NAV1FREQ` and `NAV1ID`; a COTS box's plugin is its
  `writers` entry. `XPDRALT` and `XPDRADSB` carry a `no_writer` reason until a box
  plugin writes them, as `COMACTRX1` does.

### 4.2 Three design calls for Architecture

1. **One command channel instead of `...SET` keys.** COM and NAV use a `...SET` key for
   the tune because the knob streams values and the adapter coalesces them
   (`plugins/xplane/com.py:195-204`). A squawk code is entered whole and sent once, so it
   is a verb (`CODE`) on the command channel, an absolute target as `FPLCMD`'s verbs
   are. That also leaves no `0` sentinel problem: 0000 is a valid code, unlike 0 kHz.
   One channel arbitrated by seq covers code, mode, IDENT, VFR and flight ID, with the
   `COMMAND_KEYS` grant (`tools/check_key_writers.py:243-269`) naming the panel and
   `tessera`, closed as `COMCMDn`'s is.
2. **IDENT is a verb, not a boolean edge key.** makerplane-data
   `docs/control_bindings.md:108-112` and `:309-318` describe IDENT as an edge-trigger
   key ("write True; the transponder/fixgw acts on the rising edge and resets"). The
   shipped radio heads use the `"<seq> VERB"` line instead (pyEfis
   `instruments/gauges/radio_tuning.py:144`), and so does this contract. It meets the
   same need: one write is one press, and nothing has to reset a key. If Architecture
   agrees, `control_bindings.md` changes its two IDENT lines in XPDR4.
3. **`XPDRSPECIAL` is a key, not a display rule.** Roadmap section 9's governing rule:
   displays read engine state and never reconstruct it. Which special series a code is in
   is a fact two heads must agree on, so `compute` publishes it once from `XPDRCODE`.
   It stays correct when a COTS adapter replaces X-Plane, because it does not live in the
   adapter.

### 4.3 Air/ground

The modes include GND and the box's own automatic air/ground switching. That switching
belongs to the transponder: a Mode S box takes a squat or airspeed input and moves
between ALT and GND by itself, and `XPDRMODE` reports whatever it chose. The bus has no
air/ground key today (no `ONGROUND`, WOW or squat key; the annunciator and the X-Plane
crossfill read `IAS < IAS.Vgnd`, `config/connections/annunciate.yaml:61`,
`plugins/xplane/crossfill.py:1015`). CAN-FIX 274 b5 (Squat) is the line a gateway could
drive for a box that wants one (`src/intro.rst:146-148`). Nothing in the first build
needs it: X-Plane switches or not on its own. A real box that needs a squat signal from
the gateway needs an air/ground key first, and a new key is Bill's (section 12).

### 4.4 Failure flags

- **No transponder data:** the adapter writes nothing unless every subscribed dataref
  was heard within its freshness window, as `nav.py` does (`FRESH_S = 1.0`). The keys go
  old by their tol, and the heads show stale, never the last value.
- **A transponder fault** (X-Plane `sim/operation/failures/rel_xpndr` failed, or a real
  box's fault report): every reported key is written `fail`.
- **Every write sets every flag**, so a cleared fault clears:
  `.set(value, old=False, bad=False, fail=False, secfail=False)`, as the NAV adapter
  does.
- **`XPDRSPECIAL`** takes `XPDRCODE`'s old and fail flags. A code that is stale is
  never annunciated as an emergency, and never as "no emergency" either: the heads show
  the stale look.

## 5. The pilot functions

The FAA sources are in section 9. Each line names its source.

### 5.1 What the head shows

- **The code**, four digits (PHAK chapter 14, "Transponder": "four numbers from 0 to 7
  (4,096 possible codes)"; AIM 4-1-20.b.1).
- **The mode**, OFF / STBY / ON / ALT / GND / TEST. ALT is the altitude-reporting mode
  (IFH 2-3, "when the transponder's function switch is in the ALT position, the
  aircraft's pressure altitude is sent to the controller").
- **The reply indicator** (IFH 2-3: "A reply light on the transponder panel flickers
  every time it receives and replies to a radar interrogation").
- **IDENT active** while the IDENT period runs.
- **The reported pressure altitude**, when the box reports it, in 100 ft steps
  (AIM 4-1-20.c.1, "aircraft altitude in 100−foot increments"). It is pressure altitude,
  not the altimeter-corrected altitude (AIM 4-1-20.c.2 NOTE: encoders are preset at
  standard pressure; IFH 2-3: the Kollsman window has no effect on it), so it is
  labelled as pressure altitude. When no writer exists (the X-Plane bench), the head
  shows nothing for it rather than substituting `PALT`: `PALT` is the gateway's value,
  not what the box transmits, and 14 CFR 91.217 is about exactly that difference.
- **ADS-B Out status and the flight ID**, where the box reports them. 14 CFR
  91.227(d)(7)-(10) lists the four elements the pilot enters: the Mode A code, the
  aircraft identification, the emergency indication and IDENT. The first three show
  here; IDENT shows as above.

### 5.2 Entering a code: the pending state

- The pilot enters four digits on the head. Until the fourth, the code is **pending**:
  shown in the head's edit look (the knob-target colour `com_radio` uses while tuning,
  pyEfis `instruments/radio/__init__.py:259-260`), and nothing is sent.
- On the fourth digit the head sends `CODE dddd` once. The pending code stays up until
  the transponder reports it or 2 s pass, then the head shows the report. A refused code
  therefore shows the old code again within 2 s, as a refused COM tune does
  (`radio_tuning.py:47`, `SETTLE_S = 1.0`; the 2 s here is the adapter's settle time,
  section 6).
- **Why one send:** AIM 4-1-20.e.1: "When making routine code changes, pilots should
  avoid inadvertent selection of Codes 7500, 7600 or 7700 thereby causing momentary
  false alarms at automated ground facilities." A head that sends digit by digit would
  pass through them. This one never does.
- Clear and backspace edit the pending code. Leaving the page or 10 s without a digit
  drops the pending code and shows the report again. (The 10 s is a head setting, not an
  FAA figure; no source gives one.)
- **VFR** sends `VFR`. The transponder sets its configured VFR code, 1200 unless the
  builder configured another (AIM 4-1-20.a.5(a): 1200; NOTE 4: gliders 1202; NOTE 2 and 3: 1255
  and 1277 for firefighting and SAR flights).

### 5.3 Special codes

- 7500, 7600-7677 and 7700-7777 trigger special indicators on the ground (AIM
  4-1-20.e.1). 7500 is hijack (AIM 6-3-4, "Code 7500 will trigger the special emergency
  indicator in all radar ATC facilities"), 7600 is radio failure (AIM 6-4-2.a), 7700 is
  emergency (AIM 6-2-2.a and .b). 7777 is reserved for military interceptors and a civil
  pilot never uses it (AIM 4-1-20.e.2).
- **The head annunciates `XPDRSPECIAL`**: the code shown in the warning colour with a
  word under it, `HIJACK`, `RADIO`, `EMERG`, or for 7777 the caution colour and
  `RESERVED`. The words and colours are the build items' indicator detail. Whether a CAS
  line is also raised is an alert, so it is Bill's (section 12).
- The ADS-B side: an ADS-B system integrated with the transponder sets the emergency
  status itself when 7500, 7600 or 7700 is entered, and one that is not needs a separate
  pilot input (AIM 4-5-7.c.5). This contract
  carries the code only; a box that needs a separate emergency input is a hardware
  boundary item (section 8).

### 5.4 IDENT and modes

- IDENT is pressed only when ATC asks (AIM 4-1-20.d: "Activate the 'IDENT' feature
  only when requested by ATC"; IFH 2-3: "briefly push the ident button"). The head sends
  one `IDENT` per press and lights from `XPDRIDENT`. It does not limit presses.
- The mode keys follow ATC's phraseology (AIM 4-1-20.g): SQUAWK STANDBY is STBY, SQUAWK
  ALTITUDE is ALT, STOP ALTITUDE SQUAWK is ON, STOP SQUAWK is OFF, SQUAWK NORMAL is the
  previous mode, which the pilot reselects.
- **On the ground** the AIM asks for altitude reporting on the movement area and STBY or
  OFF at parking (AIM 4-1-20.a.3(a)-(b)); airborne, ALT whenever in controlled airspace
  (4-1-20.a.4(a); 14 CFR 91.215(c)). The head does not enforce any of it. The
  transponder's own GND switching is reported as GND.

### 5.5 Pilot functions not in this contract

TCAS modes (X-Plane's TA and TA/RA, enum 6 and 7), the transponder self-test sequence
beyond reporting TEST, the ICAO 24-bit address (an installation setting of the box, not a
pilot entry), and ADS-B In. None is a CAP-714 function.

## 6. X-Plane as the transponder

From X-Plane's dataref master list,
`https://developer.x-plane.com/wp-content/plugins/datarefs-app/datarefs.json`, read
2026-12-17 (the same source as `doc/evidence/aer-7292-aud0/extract_audio_datarefs.py`).
Every row is `CURRENT`.

| Key / verb | Dataref or command | Access, type | Note |
|---|---|---|---|
| `XPDRCODE` | `sim/cockpit2/radios/actuators/transponder_code` | MUTABLE int, "Current Transponder code (0000-7777)", since 9.0 | Read by RREF; `CODE` writes it by DREF, one packet |
| `XPDRMODE` | `sim/cockpit2/radios/actuators/transponder_mode` | MUTABLE int enum: off=0, stdby=1, on (mode A)=2, alt (mode C)=3, test=4, GND (mode S)=5, ta_only=6, ta/ra=7; since 10.10 | Map 0-3 straight, 4 to TEST, 5 to GND, 6 and 7 to ALT (they reply with altitude; TCAS is out). `MODE` writes it by DREF |
| `XPDRIDENT` | `sim/cockpit2/radios/indicators/transponder_id` | READONLY bool, "Whether we are squawking ident right now" | Read only |
| `IDENT` verb | `sim/transponder/transponder_ident` (command) | -- | `transponder_id` is read-only, so IDENT must be a command. The command name is from a third-party list (FlightSimPanel wiki, `https://github.com/alesskerbinek/FlightSimPanel/wiki/XPNDR`, read 2026-12-17); XPDR1 confirms it on the bench before relying on it |
| `XPDRREPLY` | `sim/cockpit/radios/transponder_light` | READONLY int, "Whether the transponder is lit" | The reply light |
| `XPDRFLTID` | `sim/cockpit2/radios/actuators/flight_id` | MUTABLE byte[8], "Flight ID, as transmitted in Mode-S. Up to 7 characters", since 11.50 | `FLTID` writes it per byte; X-Plane holds 7 characters, the key 8, so the adapter refuses an 8-character ID |
| fault | `sim/operation/failures/rel_xpndr` | failure enum | Failed: every reported key `fail` |
| `XPDRALT`, `XPDRADSB` | none | -- | `no_writer` rows on the bench |

- **Settling, as the NAV and ADF adapters do** (`plugins/xplane/nav.py:261-275`,
  `TUNE_SETTLE_S = 2.0`): after a `CODE` or `MODE` write the adapter keeps showing the
  old report until X-Plane reports the asked-for value or 2 s pass. If 2 s pass, it logs
  "not taken" and shows what X-Plane reports. There are no retries and no ack key.
- **Requests** arrive by `RequestChannel(...).listen("XPDRCMD", cb)`
  (`src/fixgw/request_channel.py:30`), which fires on every write; the callback only
  queues, and `poll()` sends.
- **RREF index base:** 8000, the next free base. 1000 to 7000 are taken (`RREF_BASE`
  and each adapter's `*_RREF_BASE`; 7000 is the crossfill plugin's,
  `plugins/xplane/crossfill.py:144`, and lanesim's truth uses 7300). Re-check at build
  time.
- **Config block:** `xpdr: {enabled: false, vfr_code: 1200}` in
  `config/connections/xplane.yaml`, as `nav:` is, with the adapter registered in
  `ADAPTERS` (`plugins/xplane/__init__.py`). The adapter refuses a `vfr_code` with a
  digit 8 or 9 at start and logs it.
- X-Plane 12.3+ also has `sim/atc/transponder_vfr_default` and (12.4.4)
  `sim/atc/transponder_assigned`, both read-only. They describe X-Plane's own ATC, not
  the box, and are not used.

## 7. CAN-FIX mapping

| FIX key / verb | CAN-FIX | Fits? |
|---|---|---|
| `XPDRCMD` `IDENT`, `MODE ALT`, `MODE STBY`, `VFR`, `MODE OFF` | 274 b0, b1, b2, b3, b4 | Yes. One frame is one press, as 268's rules say for the autopilot (`parameter_list.rst:89-97`); a second head sends on 275 |
| `XPDRCMD` `MODE ON`, `MODE GND` | 274 b6, b7 | No: the bits do not exist. Proposed: b6 = ON (Mode A), b7 = GND. 274 is a BYTE, b6 and b7 are free |
| `XPDRCODE` | 1236, `USHORT[4]`, one digit per byte, thousands first | Yes, as the transponder's report. The spec has no remarks; the proposal adds the digit order, the 0-7 range and `:FIX Id: XPDRCODE` |
| `XPDRCMD` `CODE dddd` | none | No. Proposed: Transponder Code Request, `USHORT[4]` as 1236, sent by a control head; one frame is one request |
| `XPDRMODE`, `XPDRREPLY`, `XPDRIDENT`, `XPDRADSB` | none | No. Proposed: Transponder Status, sent by the transponder: `XPDRMODE`'s number (0-5, section 4.1) in b0-b2, so the bridge copies it with no second table, reply b3, IDENT active b4, ADS-B Out transmitting b5, fault b6 |
| `XPDRFLTID`, `FLTID` | none | No. Proposed: Flight ID, 8 characters. A frame carries 5 data bytes at most (`CHAR[5]` is the largest char parameter, 1152), so it takes two indexes of `CHAR[4]` or the spec's string transfer (`src/framedef.rst:413-424`); the canfix item chooses |
| `XPDRALT` | none | No. Proposed: Transponder Reported Altitude. Distinct from 401 Pressure Altitude (`PALT`), which is the air data value |
| 274 b5 Squat | -- | Nothing writes it until an air/ground key exists (section 4.3) |
| `XPDRSPECIAL` | none | Not bus traffic between boxes: derived |

- **No CAN IDs are chosen here.** The canfix-spec item (XPDR5) picks them and records each
  as a "Divergence from upstream", as AFC6 did (canfix-spec `577a77d`). For reference,
  1237-1239 beside 1236 and 308-319 in the command range are unassigned in
  `src/canfix.json` at `1df7a8e`.
- fix-gateway's `config/canfix/map.yaml` maps no radio keys today, COM and NAV
  included, and **no row of it can carry these** (Architecture, AER-8341). Its forms
  are scalar inputs and outputs, encoders, and switches that pack boolean keys into
  bits (`config/canfix/map.yaml:127-160`, `plugins/canfix/mapping.py:224-234`). Nothing
  turns an `XPDRCMD` line into a 274 bit, or 1236's four digits into one int, and no
  command key is on CAN today (`APCMD` is not mapped to 268 either). So the bridge is
  canfix plugin code, in XPDR6, and it names which installation it serves:
  - **The transponder is not on CAN** (the X-Plane adapter on the bench, or a box's own
    plugin): canfix sends `XPDRCODE` on 1236, and later the Transponder Status
    parameter, for other displays on the bus. canfix only reads; no grant is needed.
  - **The transponder is on CAN:** canfix reads `XPDRCMD` by `RequestChannel` and sends
    274 for the verbs that fit, and writes the reported keys from 1236 and Transponder
    Status. It is then that installation's transponder plugin, `writers: [canfix]`, the
    one writer.
  - **A control head is on CAN:** canfix writes `XPDRCMD` from 274. That makes it a
    third writer of a closed channel, so it needs Elon's ruling first (ORG-019).
- The fork is ours; upstream `makerplane/canfix-spec` is not touched (that is Bill's).

## 8. The real-hardware boundary

Named, not designed. A later plugin for the GNX 375 or another COTS transponder must fill
the same keys without changing them. The contract leaves room as follows:

1. **One writer per installation.** The X-Plane adapter and a real-box plugin are
   alternatives: the box's plugin writes the reported keys, and the configurator turns on
   one of them. No head knows which.
2. **Keys X-Plane cannot fill already exist** (`XPDRALT`, `XPDRADSB`, `XPDRFLTID`), so a
   real box adds writers, not keys.
3. **Verbs a box lacks are refused and logged**, and the heads light only what is
   reported. A box with no ON or no GND mode needs no contract change.
4. **The altitude feed to the box** is a separate output plugin (an encoder or serial
   altitude output fed from `PALT`). It is the 14 CFR 91.217 item, it is named here, and
   it is not in any build item.
5. **A squat input** needs the air/ground key (section 4.3).
6. **A separate ADS-B emergency input**, for a box not integrated with its transponder
   (AIM 4-5-7.c.5), would be a verb or key added then.
7. **Risk:** the control protocols of remote transponders are vendor formats and may not
   be public. GNX1 shows the cost of guessing. A real-box item starts with the box's
   published interface document, or it does not start.
8. **Other homes of the same facts** (Architecture, AER-8341; not in any build item).
   `gdl90_out` sends the ownship flight ID from its own `callsign` setting
   (`plugins/gdl90_out/__init__.py:249`) and no emergency code in the ownship report
   (`:286-307`). Once `XPDRFLTID` and `XPDRSPECIAL` exist it should read them, with the
   setting as the substitute; that is a register row, not part of this contract.
   Stratux's altitude field can carry the transponder's reported altitude when it hears
   its own ADS-B Out, but the wire does not say when (`doc/plugins/stratux.md:135-138`),
   so the stratux plugin never writes `XPDRALT`.

## 9. FAA sources searched

Every source was read on 2026-12-17 from maos-workspace `reference/faa_text/`.

- **AIM**, Basic with Changes 1-3, effective 2026-07-09: 4-1-20 (Transponder and ADS-B
  Out Operation; PDF pages 221-225, printed 4-1-18 to 4-1-21), 6-2-2 (Transponder
  Emergency Operation, PDF 488), 6-3-4 (Special Emergency, Air Piracy, PDF 511), 6-4-2
  (Transponder Operation During Two-way Communications Failure, PDF 513), 5-6-13
  (Interception Procedures, PDF 481), and 4-5-7.c.5 (ADS-B Services: integrated ADS-B
  sets the emergency status for 7500/7600/7700, PDF 303).
- **14 CFR** (revised 2025-01-01): 91.215 (ATC transponder and altitude reporting
  equipment and use), 91.217 (data correspondence), 91.225 and 91.227(d)(7)-(10) (the
  pilot-entered ADS-B Out elements), 91.413 (transponder tests).
- **FAA-H-8083-15B, Instrument Flying Handbook**, chapter 2, "Radar and Transponders",
  printed page 2-3 (PDF 54): the reply light, IDENT, Mode C and the ALT switch position.
- **FAA-H-8083-25C, Pilot's Handbook of Aeronautical Knowledge**, chapter 14,
  "Transponder" (PDF 359): four digits 0-7, 4,096 codes, squawk phraseology.
- **FAA-H-8083-16B, Instrument Procedures Handbook**: the flight plan equipment
  suffixes for transponder capability (Mode A, C, S) only.
- **FAA-H-8083-3C, Airplane Flying Handbook**: transponder codes in the before-takeoff
  setup and loss of returns with the master off; nothing on the display.
- **Searched and silent on how a transponder control head displays:** AC 23.1311-1C,
  AC 25-11B and AC 20-138D Change 2 (no transponder text). Not in the corpus and not
  fetched: AC 20-165B (ADS-B Out installation), TSO-C112, TSO-C166, TSO-C154 and FAA
  Order JO 7110.66 (the beacon code allocation plan the AIM cites). Name them for the
  corpus; none would change a display rule here, since the box, not the head, carries the
  TSO.
- **No FAA source gives** an IDENT duration, a pending-entry timeout or a display
  format for the code. The 10 s pending timeout is a head setting (section 5.2). The
  "~18 s" IDENT figure in `control_bindings.md:315` has no FAA cite and is not used: the
  box times IDENT and reports it.

## 10. Certification notes

- **The transmitter stays certified COTS** (`PRODUCT.md:163`). This spec claims no
  compliance with any transponder or ADS-B Out rule, and nothing in it is approved.
- **Paths it would touch:** the transponder's own TSO (TSO-C112 Mode S, TSO-C166 1090 ES,
  TSO-C154 UAT) and its installation approval, which names the control interfaces the box
  accepts. A head that is not one of them sits outside that approval. Under MOSAIC and
  Part 22 the control head is display software, covered by whatever consensus standard
  is accepted for the display.
- **Standards:** DO-178C via AC 20-115D for the head and gateway software, at the level
  the FHA sets; AC 23.1309-1E for that FHA; AC 23.1311-1C for the display.
- **The 91.217 item:** if the gateway ever feeds the box its altitude (section 8, item 4),
  the 125 ft correspondence test applies to that feed. That is a follow-on, not a gate.
- **Cheap now:** requirement IDs `XPDR-REQ-1` and up in each build item, tracing to the
  section 5 cites; three FHA rows in pyEfis `docs/safety/fha_avionics_stack.md`, which
  has no radio or transponder row today: XPDR-1 the head shows a code the box is not
  set to, XPDR-2 a special code not annunciated, XPDR-3 a command (code, mode, IDENT) not
  reaching the box with no visible sign. Each is mitigated by "the head shows only the
  report".

## 11. The build, split as NAVR1-NAVR4

Drafted `needs-Bill` in `makerplane/BACKLOG.md` ("Proposed from product (PM)"); published
as issues under the Tessera epic (billmallard/fix-gateway#323) after Architecture's review.

| Item | Issue | Repo | Owner | Size | What |
|---|---|---|---|---|---|
| XPDR1 | [billmallard/fix-gateway#604](https://github.com/billmallard/fix-gateway/issues/604) | fix-gateway | AVIONICS | M | The keys (`database/transponder.yaml`), `writers.yaml` rows and the `COMMAND_KEYS` grant, `compute` `xpdr_special`, the X-Plane `xpdr` adapter with `vfr_code`, `doc/transponder_keys.md` as the one live key table (section 4.1's tables become a pointer to it in the same PR), a bench run on X-Plane 12 |
| XPDR2 | [billmallard/fix-gateway#605](https://github.com/billmallard/fix-gateway/issues/605) | fix-gateway | AVIONICS | M | A Tessera XPDR page (`config/tessera/xpdr.yaml`) and the page's code-entry buffer in `plugins/tessera/page.py` |
| XPDR3 | [billmallard/pyEfis#919](https://github.com/billmallard/pyEfis/issues/919) | pyEfis | AVIONICS | M | The `xpdr` glass instrument, the page's twin, with its `InstrumentSpec`, preview, tests and the three FHA rows |
| XPDR4 | [billmallard/makerplane-data#422](https://github.com/billmallard/makerplane-data/issues/422) | makerplane-data | AVIONICS-DATA | M | The instrument in the Panel Editor (palette from pyEfis's schema, the editor twin, oracle and round-trip tests), the `vfr_code` adapter setting on config pull, and the IDENT lines in `control_bindings.md` |
| XPDR5 | [billmallard/canfix-spec#12](https://github.com/billmallard/canfix-spec/issues/12) | canfix-spec | AVIONICS | S | 274 b6/b7 and its rules, 1236's remarks and FIX Id, and the four new parameters in section 7 |
| XPDR6 | [billmallard/fix-gateway#606](https://github.com/billmallard/fix-gateway/issues/606) | fix-gateway | AVIONICS | M | The canfix bridge as plugin code (section 7): 274 b0-b4 and 1236 now, and XPDR5's new parameters, for the installations section 7 names. The CAN control-head case waits for its grant. M, not S: two installations, each way, with its own writer rows (Product, re-checked on AER-8341) |

Order: XPDR1 first; XPDR2, XPDR3 and XPDR5 after it; XPDR4 after XPDR3; XPDR6 after XPDR1
and XPDR5.

**The Tessera page (XPDR2), proposed layout** on the 18-key grid the NAV page uses:
key 1 the code (or the pending code), key 2 IDENT (lamp from `XPDRIDENT`), key 3 VFR,
key 4 clear/backspace, keys 5-8 STBY, ON, ALT, OFF (each lit from `XPDRMODE`; GND and
TEST light none and show on key 17), keys 9-16 the digits 0-7, key 17 the reported mode
and reply, key 18 MENU. The page sends `CODE` on the fourth digit. The look is Bill's.

**The glass instrument (XPDR3):** the same fields; the knob selects a digit with the
outer ring and changes it 0-7 with the inner, and the push sends; touch opens a 0-7
keypad. The fail, old and bad looks follow `com_radio`'s IFLAG rules (red `XXXX` for a
failed or old code, the dashed stale lamp, `instruments/radio/__init__.py:255-281`).

## 12. Decisions that are Bill's

1. **The new FIX keys** (section 4). A new key is Bill's under ORG-012. Recommendation:
   accept as Architecture amends them.
2. **The CAN-FIX fork changes** (section 7), a bus format change. Recommendation: accept;
   the fork only, nothing upstream.
3. **A CAS line for a special code.** An alert is Bill's. Recommendation: no CAS line; the
   code's colour and word on both heads, because the pilot set the code on purpose and ATC
   gets the alarm.
4. **An air/ground key** for a box that wants a squat input from the gateway.
   Recommendation: not now; nothing in XPDR1-6 needs it.
5. **The look** of the Tessera page and the glass instrument.

## 13. Roadmap 9.1 block (proposed, for Architecture)

For MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 9.1, once the keys are minted.
Architecture drafts the MAOS-DESIGN PR (ORG-019), after Bill's ruling on the keys
(section 12, item 1) and Elon's on the `XPDRCMD` grant, which XPDR1's PR routes as
`NAVCMDn`'s was. Every frozen decision then cites its ruling (card, issue, date); the
text below carries none yet, so it cannot land as it stands.

> **Transponder control (`XPDRCODE`, `XPDRMODE`, `XPDRREPLY`, `XPDRIDENT`, `XPDRALT`,
> `XPDRADSB`, `XPDRFLTID`, `XPDRSPECIAL`, `XPDRCMD`)** -- XPDR0
> (AER-8334, fix-gateway#590, `doc/transponder_control_spec.md`). The pilot asks; the
> transponder's adapter decides and is the **one writer** of every reported key (the
> X-Plane `xpdr` adapter on the bench, a COTS box's plugin in an aircraft; one per
> installation). `XPDRCMD` is the command channel, `"<seq> VERB [arg]"` as `COMCMDn` and
> `AUDCMD`, arbitrated by seq (class (c)), written by the panel and the Tessera head; the
> grant is closed. `XPDRSPECIAL` has one writer, `compute`, from `XPDRCODE`. The VFR code
> is the transponder's configuration, not a key. **Frozen decisions:** (a) a request never shows; the heads show the
> transponder's report, and a pending code is the head's own edit state until the report
> matches or 2 s pass. (b) A code is sent whole, never digit by digit (AIM 4-1-20.e.1).
> (c) No code or mode is refused by a head; special codes are annunciated from
> `XPDRSPECIAL`. (d) IDENT is the `IDENT` verb, one write per press; there is no boolean
> IDENT key. (e) The transmitter is certified COTS; the contract claims no compliance.
