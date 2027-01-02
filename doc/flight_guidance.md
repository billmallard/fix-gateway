# Flight guidance computer: GA mode logic and the flight director over a swappable inner loop (BRF33)

**Status:** design brief, 2026-12-18, AVIONICS (AER-8406, backlog BRF33, fix-gateway#450).
Design only. Nothing here is built, and no key named here exists yet unless the text says it does.
**Safety and Compliance reviewed** section 9 (disconnect and failsafe) and the FHA rows in section 14
(AER-8414, 2026-12-18, on fix-gateway#616). Its findings F1 to F12 are folded in, each marked
"review F<n>" where it changed the text, and the provisional severities in section 14 are its.
**Amended** by ATTSEAM1 (AER-9084, fix-gateway#757, 2026-12-26): the attitude level of decision D9,
in sections 3.6 and 9.11, with rows in 7.2, 13, 14 and 15. Architecture, Safety and Compliance and
AERO review it on its PR.
**Informed by:** the AFC8 and AFC8b spike (`makerplane/briefs/afc8_arduplane_sitl_xplane_spike.md`
in maos-workspace), the control-head plan (`makerplane/briefs/autopilot_control_head_plan.md`,
sections 3, 5.6a and 5.7, Bill's rulings D1-D7), crew alerting section 10
(`makerplane/briefs/crew_alerting.md`), and this repo's autopilot contract
(`doc/autopilot_keys.md`, `src/fixgw/autopilot.py`), with AFC9 (#603) and APDISC1 (#565) merged.
**Capabilities:** CAP-502 (modes), CAP-504 (LVL), CAP-508 (flight director). Coupled approaches,
CAP-503, are a later stage (section 12). Parent epic: pyEfis#651.

The control-head plan built the head, the mode annunciation and the flight director bars, and
left "the mode logic and control laws that turn modes and targets into pitch and roll commands"
to a later brief (plan section 3). This is that brief.

---

## 0. What the pilot sees

A short flight, as the pilot flies it with the guidance computer on. The right-hand column is what
the guidance computer asks the inner loop for; section 3 defines those requests.

| The pilot does | The mode strip (FMA) shows | The guidance computer asks the inner loop for |
|---|---|---|
| Climbing through 6,200 ft at 500 fpm, wings level, presses **AP** | `AP` green; `ROL`; `VS +500`; `ALT` armed in white (ALT SEL is 8,500) | Engage. Track: the track it has now, bank limit 25 deg. Vertical speed: +500 fpm |
| Turns the heading bug to 270 and presses **HDG** | `HDG`; `VS +500`; `ALT` armed | Heading 270 magnetic, sent as true, bank limit 25 deg (or less: section 4.3) |
| Nothing. At about 8,430 ft the climb starts to round off | `ALT` turns green with `8500` and a capture flash; `APALTCAP` true until level | A vertical speed that falls as the airplane nears 8,500, then altitude 8,500 |
| Level at 8,500, sets ALT SEL to 6,000, sets VS to -700, presses **VS** | `VS -700`; `ALT` armed | Vertical speed -700 fpm. The capture at 6,000 runs as before |
| Bumped into a 40 deg bank by turbulence, or lost, presses **LVL** | `LVL` / `LVL` | Track: whatever the airplane is tracking, re-taken until the wings are level. Vertical speed 0, then altitude hold |
| Thumbs the **disconnect switch** on the stick | `AP` flashes for about 5 s with a tone, then clears (APDISC1) | Nothing more: the switch removed servo power directly and told the inner loop (section 9) |

Three things in this table are the whole design in miniature:

- **The mode logic is ours, the attitude hold is the inner loop's.** Our code decides ROL, HDG,
  VS, the capture and LVL. The inner loop only holds a track or heading at a bank limit, and a
  vertical speed, altitude or airspeed.
- **The capture rounds off early on purpose.** The inner loop trails a moving altitude target by
  about 6 s (AFC8b: 5.8 s descending, 9.5 s climbing at the end of a ramp). A capture that waited
  for the target to reach 8,500 would arrive late and overshoot.
- **The stick switch never goes through this software.** It cuts servo power in hardware, and the
  software only learns that it happened (section 9).

## 1. The design in one page

1. **The guidance computer is a fix-gateway plugin, `guidance`.** It reads the pilot's requests
   (`APCMD`) and targets (`HEADBUG`, `ALTSEL`, `VSSEL`, `IASSEL`), the navigation guidance already
   on the bus, and the airplane's own state from the EFIS's sensors. It writes the autopilot state,
   flight director and health keys of `doc/autopilot_keys.md`, and is their only live writer while
   it runs (section 8).
2. **It drives a swappable inner loop through a small interface** (section 3): a heading or track
   with a bank limit; an altitude, vertical speed or airspeed target; engage and disengage; and
   the state the inner loop reports. The interface is carried on the bus as `IL*` keys (proposed,
   a FIX change for Bill, decision D1). ArduPlane, through the MAVLink plugin, is the first
   implementation behind it. Nothing ArduPilot-specific crosses it.
3. **Each GA mode maps to inner-loop requests** per AFC8's measured behaviour (section 4): HDG as a
   heading, NAV as a course over ground from our roll-steering law, ALT as a fixed target, VS as a
   rate, capture at `ALTSEL` by a law that leads the measured lag, LVL as wings-level and zero
   vertical speed, IAS as an airspeed target (unprobed).
4. **The flight director shows what the inner loop is told** while the autopilot flies, and what
   our own laws command when the flight director is on alone (section 5).
5. **`APCAPS` lists only what is built and what the inner loop says it can fly** (section 6). The
   first slice offers AP, LVL, HDG, ALT, VS and DISC, and greys the rest.
6. **Every request is verified against the reported state, never the acknowledgement**, in two
   steps: did the inner loop take it, and is the airplane, seen by our own sensors, doing it
   (section 7). Two of AFC8's failures came back ACCEPTED.
7. **The direct disconnect is hardware, in layers** (section 9): a stick switch that removes servo
   clutch power, a master switch, servos a pilot can overpower, and a clutch driver that releases
   when either the guidance computer's heartbeat or the inner loop's commands stop. The engaged
   state on the FMA comes from measured clutch power. No servo moves an aircraft before all of
   this is shown on a bench. A misbehaving
   autopilot on a healthy link is caught by a monitor that compares the command with the airplane's
   response on the EFIS's own sensors, and by envelope limits that do not trust the command.
8. **ArduPlane is the inner loop for the SITL stage** (SITLAP1, SITLNAV1). Its code of conduct
   says it is not for manned aircraft, which is not a licence limit but does mean no upstream
   support (section 10). Bill ruled D7 on 2026-12-25: our own inner loop is built now, pitch axis
   first, and proven in the simulator before the hardware (section 11, `doc/own_inner_loop.md`).

## 2. Where it runs

- **A fix-gateway plugin**, `src/fixgw/plugins/guidance/`, with `connections/guidance.yaml`, off
  by default like every autopilot source. The control-head plan named this home (section 5.6,
  "a fix-gateway plugin that implements the mode logic and writes the same state and FD keys. The
  head and displays don't change").
- **It subclasses `fixgw.autopilot.Adapter`**, so it inherits the request channel (AFC9: one
  `"<seq> VERB"` line is one request, no replay at start), `APMSG`, and the disconnect latch with
  its cause (APDISC1: `PILOT` clears itself after `pilot_disc_s`, `AUTO` waits for the stick
  switch or `DISC`). It adds the mode logic, the laws and the monitor. The X-Plane and MAVLink
  sources were the precedent (`plugins/xplane/autopilot.py`, and `plugins/mavlink/autopilot.py`
  until FGCSRC retired it).
- **It runs its laws at 10 Hz and sends inner-loop requests at 2 Hz.** 2 Hz is the rate AFC8 and
  AFC8b ramped targets at, and it gave the numbers in section 4. A 2 Hz send proves only that the
  sender is alive. What the servos need to know is that the laws and all three monitors ran on
  fresh inputs. So that is proved by a separate heartbeat to the clutch driver, sent only from
  such a cycle (section 9.5).
- **Only the quorum leader commands**, as the MAVLink source did (`plugins/mavlink/autopilot.py`
  before FGCSRC, "Only the quorum leader commands the flight controller"). A
  follower runs the laws and the monitor silently, so a hand-over does not start from nothing. A
  network cut that makes two leaders makes two guidance computers command at once: that is FHA
  GW-6 (proposed in the FHA, section 8, entry "2026-12-11: two lanes, slice 1"), and it must be closed before two lanes
  fly servos (section 14, row AP-6).
- **A change of leader disengages** (`AUTO`, "Lane change"), at least until a hand-over test
  exists. A slow failover would trip the clutch driver's heartbeat timeout anyway. A fast one would
  have the new leader command from its own silently computed modes and targets, which may differ
  from the old leader's: an uncommanded mode change (Safety and Compliance review, F11).
- **Nothing runs on a display.** pyEfis and the Tessera panel stay control heads: request writers
  and state readers. The engine-state rule applies in full: the mode the airplane is in, the
  capture phase, the flight director command and the reason for a refusal are keys this plugin
  writes, never something a display works out.

## 3. The inner-loop interface (swappable)

### 3.1 What crosses it

The boundary is drawn where a GA autopilot's attitude-and-servo half meets its mode half. It
carries exactly this, and nothing else:

| Direction | Item | Content | Units and datum |
|---|---|---|---|
| to the inner loop | engage | start flying the targets below | |
| to the inner loop | disengage | stop, and release the controls | |
| to the inner loop | lateral target | `HDG <deg> <bank>` or `TRK <deg> <bank>`: hold a heading or a course over ground, turning the short way at no more than the bank given | degrees **true**; bank in degrees |
| to the inner loop | vertical target | `ALT <ft>`, or `VS <fpm> <ft>` (a rate, never past the altitude given), or `IAS <kt>` | feet **indicated**, on the pilot's `BARO`; fpm; knots indicated |
| from the inner loop | engaged | true while it is flying our targets, and only ours | |
| from the inner loop | the targets it is flying | the lateral and vertical target as it holds them now, echoed in the same form | as above |
| from the inner loop | commanded attitude | the bank and pitch it is asking its own controller for | degrees, the sense of `ROLL` and `PITCH` |
| from the inner loop | what it can fly | a list from `HDG`, `TRK`, `ALT`, `VS`, `IAS` | |
| from the inner loop | a message | why it is not flying our targets, for example "ArduPlane mode FBWA" | text |

Two units choices matter:

- **Headings are true at the boundary.** The pilot's bug (`HEADBUG`) and the flight plan's courses
  are magnetic. The guidance computer converts with `MAGVAR`, which the bus already carries, so an
  inner loop never needs a magnetic model. ArduPilot navigates in true; SITLAP1 confirms that with
  a unit test at a location with a large variation, because AFC8's probes ran where the variation
  did not show.
- **Altitude is the pilot's indicated altitude at the boundary.** `ALTSEL` and the altimeter are
  indicated on `BARO`. ArduPlane holds an altitude in its own estimate, which is not corrected for
  the altimeter setting (`TALTSRC2`, fix-gateway#538, found the same difference on `TALT`). So the
  ArduPlane implementation converts with an offset: EFIS indicated altitude minus ArduPlane's
  altitude. **The offset is a filtered bias, not a per-send difference.** It steps only on a `BARO`
  change, and otherwise may drift only slowly. Recomputing it from scratch at every send would let a
  frozen `ALT` that is still flagged valid zero the error, and the target would then follow the
  airplane wherever it drifted. The response monitor reads the same frozen `ALT`, so it would
  report a perfect hold (Safety and Compliance review, F10). So drift of the offset beyond a bound
  is an `AP MISCOMPARE` on altitude, the vertical twin of section 9.6 item 2. With `ALT` old or bad,
  the last target in ArduPlane's datum is held and never recomputed. A pilot change to `BARO`
  during a capture still moves the target smoothly, which is what AC 25.1329-1C para 64g(2)(h)
  (page 48) asks of a capture.

The vertical speed target is in the interface, not an altitude ramp, because an inner loop of our
own would hold a rate directly. The ramp AFC8 recommends is how the **ArduPlane implementation**
makes a rate out of `GUIDED_CHANGE_ALTITUDE`: it moves the altitude target ahead at the rate, at
2 Hz, with param3 = 0, and stops it at the limit altitude. That is AFC8's measured method, kept
behind the boundary.

### 3.2 What never crosses it

GUIDED or any other ArduPilot mode name, MAVLink command ids and their parameter conventions
(param3 as a lateral acceleration, `g * tan(bank)`; altitude frames; the z = 0 refusal after an
air start), ArduPilot parameters (TECS, `ARSPD_*`, AUTOTUNE), the heartbeat, arming, and RC
channels. All of these live in the MAVLink implementation. The guidance computer's code does not
import `pymavlink`, and a test fails if it does.

### 3.3 Carried as keys (decision D1: yes)

Every box in this stack talks through the FIX database, never directly to another box. The inner
loop is a box: today a flight controller on a serial link, later perhaps our own microcontroller on
CAN-FIX (section 11). So the boundary is proposed as bus keys, not as a Python call between two
plugins:

| Key | Type | tol (ms) | Writer | Meaning |
|---|---|---|---|---|
| `ILCMD` | str | 0 | `guidance` | One request per write, `"<seq> VERB args"`, the AFC9 form: `ENG`, `DISENG`, `HDG 241.0 25`, `TRK 180.0 15`, `ALT 8500`, `VS -700 6000`, `IAS 110`. Rewritten at 2 Hz with a new seq while engaged |
| `ILENG` | bool | 1000 | the inner loop | Engaged and flying our targets |
| `ILLAT` | str | 1000 | the inner loop | The lateral target it is flying, `"HDG 241.0 25"` |
| `ILVERT` | str | 1000 | the inner loop | The vertical target it is flying, `"VS -700 6000"` |
| `ILROLL`, `ILPITCH` | float | 1000 | the inner loop | Its commanded bank and pitch, deg |
| `ILCAPS` | str | 2000 | the inner loop | What it can fly, comma-separated |
| `ILMSG` | str | 2000 | the inner loop | Why it is not flying our targets, or "" |
| `ILPEFF` | float | 1000 | the inner loop | The pitch effort it is holding, % of its pitch servo's travel from trim, nose up positive (APTRIM1, section 9.9) |

Each `IL*` state key has one writer, the inner-loop implementation; `ILCMD` has one, the guidance
computer. They are internal to the autopilot: no display reads them, and the register says so. The
alternative is an in-process interface (a Python class the MAVLink plugin registers), which costs
no keys and is quicker for SITLAP1, but cannot cross to a separate inner-loop box without being
redesigned as keys then. New keys need a roadmap 9.1 design-record block, which a session lands in
MAOS-DESIGN once D1 is ruled; the block text comes from this table.

**Ruled and built.** Bill ruled D1 yes (fix-gateway#619, 2026-12-18). FGC1 defines the keys
in `database/inner_loop.yaml`; `doc/inner_loop_keys.md` is their live table, with the
proposed 9.1 block. The table above counts `ILROLL` and `ILPITCH` as one row: there are
seven state keys. FGCMON added `ILAROLL`, `ILAPITCH` and `ILDATUM` for the monitors, and
APTRIM1 `ILPEFF` for the out-of-trim sensing (section 9.9).

### 3.4 The ArduPlane implementation

The MAVLink plugin implements the interface when `inner_loop: true` is set in
`connections/mavlink.yaml`. It then writes the `IL*` keys and no `AP*` state key (section 8).

| Interface | ArduPlane, per AFC8 and AFC8b |
|---|---|
| engage | GUIDED. The plugin never arms or disarms (AFC7b, Bill's ruling). It refuses to run as the inner loop if a throttle output is configured on the controller (it reads the servo-function parameters), so an installation cannot hand ArduPlane the throttle by accident (section 4.7) |
| disengage | MANUAL, as AFC7 does. The release that protects the pilot is the clutch driver's (section 9.5), not this mode change |
| `HDG d b`, `TRK d b` | `GUIDED_CHANGE_HEADING`, type HEADING or COURSE_OVER_GROUND, param3 = `g * tan(b)`. Never param3 = 0: that is a 0.3 deg bank (AFC8, item 1) |
| `ALT a` | `GUIDED_CHANGE_ALTITUDE`, param3 = 0, AMSL in ArduPlane's own datum (section 3.1). Never relative to home after an air start (AFC8b: z = 0 is DENIED) |
| `VS r a` | the same command, its target moved ahead at r at 2 Hz and stopped at a; param3 = 0, never ArduPlane's own rate, which creeps (AFC8, item 2) |
| `IAS v` | `GUIDED_CHANGE_SPEED`. **Not probed** (section 4.7) |
| engaged | heartbeat custom mode GUIDED, entered at our request, and the last target we sent echoed back (below) |
| targets flying | candidates: `POSITION_TARGET_GLOBAL_INT` for the altitude; `NAV_CONTROLLER_OUTPUT` `target_bearing` for the heading |
| commanded attitude | candidates: `NAV_CONTROLLER_OUTPUT` `nav_roll`, `nav_pitch` |
| what it can fly | `HDG,TRK,ALT,VS` until IAS is probed |
| a message | any mode not entered at our request: "ArduPlane mode FBWA" (the AFC7 wording) |

The "candidates" are the MAVLink messages that carry these values. Which of them ArduPlane 4.7.2
streams in GUIDED, at what rate, and whether the echoed target is the one it is flying, is read
once in SITLAP1 and recorded with the implementation. AFC8 did not log them. If no message echoes
a target, the engaged check falls back to the response check of section 7.2 alone, and the
implementation says so.

**Read in SITLAP1** (ArduPlane 4.7.2 SITL, AER-8434): `NAV_CONTROLLER_OUTPUT` streams in GUIDED
at the 5 Hz asked. Its `alt_error` is the altitude target less the altitude, so `GLOBAL_POSITION_INT.alt`
plus `alt_error` is the target being flown (114.93 m sent, 115.05 m then 114.94 m read back), and
`ILVERT` is that. Nothing echoes the heading: `target_bearing` and `nav_bearing` are the bearing to
GUIDED's location, and `POSITION_TARGET_GLOBAL_INT` stays at the altitude GUIDED was entered at.
`ILLAT` is the target sent, and the heading's check is the response check alone. `nav_roll` is the
commanded bank, as the table says: AFC8's param3 = 0 heading came back result 0 at a `nav_roll` of
-0.3 deg.

### 3.5 The test that the inner loop is swappable

The DoD's test is that a second inner loop could replace ArduPlane without touching the mode
logic, the FMA or the flight director. It is made concrete from the first build row:

- The guidance computer's unit tests run against a **stand-in inner loop**: a plain Python model
  (a first-order heading response at the bank limit, a rate-limited altitude) that writes the
  `IL*` keys. So a second implementation exists on day one, and every mode test passes on it.
- Every mode test in `tests/plugins/guidance/` runs at both levels (3.6.3, ATTKEYS1): the stand-in
  flying the targets, and the same stand-in flying `ILPCMD` and `ILRCMD`. At the attitude level
  the mode tests of `tests/plugins/guidance/test_attitude.py` run on two more: `AttitudeFlown`,
  with no angle of attack and no speed, and
  `SR22Fitted` (`tests/sr22_model.py`, ATTSIM1), X-Plane's SR22 on its own servos as a point mass
  with lift, drag, a fixed throttle and a lagging altimeter, fitted to ATTX1's and ATTPROBE1's
  recordings (`doc/evidence/attsim1/`). It is the fast check of a law change, on every pull
  request; X-Plane stays the confirmation.
- The same mode tests then run against ArduPlane SITL in the CI gate (row FGCCI). A test that
  passes on one and fails on the other has found something ArduPilot-specific that leaked across,
  or a law tuned to one airframe.
- A CI check fails if anything under `plugins/guidance/` imports `pymavlink` or names a MAVLink
  command, an ArduPilot mode or an ArduPilot parameter.

### 3.6 The attitude level (decision D9; ATTX1 built, ATTSEAM1 the record)

Bill ruled on 2026-12-26 that the seam moves from targets to commanded pitch and bank, "and leave
room for future optional throttle control" (D9). D1's principle stands: the boundary is carried on
the bus. ATTX1 (fix-gateway#771) built and flew a first slice: `ATT <pitch> <bank>` on `ILCMD`,
flown by X-Plane's servos (`doc/evidence/attx1/`). This section is the design ATTSEAM1
(fix-gateway#757) records for the rest. **ATTKEYS1 built the keys and the levels** (3.6.1, 3.6.3,
the per-key simulator exemption of 9.11) and retired `ATT`; **ATTLAW2 built the flight-path
law's protections** (3.6.4, "As built"); **ATTBOUND1 built the provider's bounds and limits**
(9.11) and the attitude mistrack row (7.2); ArduPlane at attitude level (ATTAP1) is not built.
Background: maos-workspace
`makerplane/briefs/autopilot_attitude_seam.md`.

**Who owns what.** One set of flight-path laws, in the guidance computer.

| | Target level (today's interface) | Attitude level (the default from D9) |
|---|---|---|
| Guidance computer | modes, arming, captures, monitors; sends targets | the same, plus the flight-path law: each mode to a commanded pitch and bank (3.6.4) |
| Inner loop (the provider) | target to attitude to surface, its limits, trim | commanded attitude to surface, its limits, its bounds (9.11), trim |

#### 3.6.1 The command: separate float keys, at 10 Hz

The attitude command moves from the `ATT` line to one float key per axis, `ILPCMD` (pitch) and
`ILRCMD` (bank), tol 300 ms, written by the guidance computer only. `ILTCMD` (throttle) and
`ILYCMD` (yaw) are reserved in prose (3.6.2). `ILCMD` keeps the events: `ENG`, `DISENG` and the
targets. The table is in `doc/inner_loop_keys.md`, "The attitude keys".

Why separate floats and not one line with named fields (`ATT P=-2.5 B=12.0`):

- **The command is a stream; `ILCMD` carries events.** A tol-0 line has no age of its own, so
  ATTX1 times it in each provider (`ATT_LOSS_S`). A float with a tol goes old in the database, and
  every reader (the provider, the monitors, a recorder) sees the same age.
- **CAN-FIX.** D1 exists so that the inner loop can be a box on CAN-FIX (ILOOP6). A float is one
  CAN-FIX frame. Text goes four characters to a frame (the Flight ID, CHAR[4] over two indexes:
  `src/fixgw/plugins/canfix/xpdr.py`), so an `ATT` line is five frames, at 10 Hz. Which parameter
  carries each key is ILOOP6's choice: the spec's Flight Director Pitch Command and Roll Command
  (402 and 403, INT deg), or a new parameter, which is an upstream spec change and Bill's.
- **Room for an axis.** Throttle or yaw is one more key. A provider that does not know it never
  reads it, and no grammar changes.
- **The cost** is two keys for Bill's ruling, and pitch and bank arriving as two writes. They are
  written in the same cycle, `ILPCMD` first, then `ILRCMD`. A provider takes the pair on the
  `ILRCMD` write, never on each callback, so it never flies a half-updated pair.

**Rate and age.** The guidance computer writes both keys every 10 Hz law cycle while engaged or
engaging, and only from a cycle in which every input the law reads was sampled no more than
**0.2 s** before the write, measured from the value's own timestamp, not its key's tol: `VS` and
`TAS` have a tol of 2 s, and a law on a 1.9 s old `VS` has no phase margin left (AERO). A provider
flies the newest value. As built (ATTKEYS1, with AERO's review on fix-gateway#792), the 0.2 s holds
for the feedback states: `ROLL`, `PITCH`, `ALT`, `VS`, `HEAD` in HDG, `VPATH` while the law reads it,
and `IAS` while a speed bound is flown, in IAS (ILOOP5), or while NAV's bank floor is open. `TRACK` (GPS track, which may
come at 1 Hz, on the outer loop on bank) and `TAS` (a gain) need only be written within
`ATT_LOSS_S`. The navigator's course and cross-track keep their own validity (4.5).
At tol (0.3 s, three cycles missed) the value is old: it flies the last one and says so on
`ILMSG`. At `ATT_LOSS_S` (1.0 s, unchanged) it lets go, "Commands stopped". **So the worst-case age
of a command flown is 1.0 s**, the same as the clutch driver's timeout (9.5). The tol gives every
reader one old flag; the release is computed from the keys' age once, in the shared
`fixgw.inner_loop.InnerLoop`, which replaces X-Plane's own timer (`plugins/xplane/inner.py`) and
which ATTAP1 inherits. A command that reads bad counts as old: the database refuses a non-finite
write, and the item keeps its last value with the bad flag (`database.py`, NANKEY1). On a CAN-FIX
box (ILOOP6) the age is the box's own receive time, not the gateway database's. Either key past
`ATT_LOSS_S` lets go of both axes, since `ENG` engages them together (3.6.2). With no command to
give (an input lost, no `TAS`), the guidance computer writes none, and the provider lets go: that
is the same path on purpose. **It is a new release mechanism**: at target level the provider flew
on through a lost EFIS input on its own sensors, and at attitude level a law input lost for 1 s
drops the autopilot, out of trim (7.3; AP-1, AP-10). Nothing can fly the path without our law, so
that is the right outcome.

**Where each loop runs, and the budget.** The flight-path loop closes in about 1.5 s, a crossover
near 0.66 rad/s (`doc/own_inner_loop.md` step 2, AERO 6): 73 deg of phase margin and 13.4 dB of
gain margin with no delay, 62 deg and 7.9 dB at 0.3 s. A 10 Hz law costs about 2 deg, so it may run
in the gateway, over a bus with under 50 ms of latency. The attitude loop needs 50 Hz and a fixed
step: it runs in the provider and never crosses the bus. Those margins assume an attitude response
of `(s+1)^-2`, so **every attitude provider must meet it**: a pitch step reaches 90% within 4 s,
with no more than 10% overshoot. ATTLAW1 measures each provider's response; X-Plane's (about 3 s,
ATTX1) appears to meet it, and ArduPlane's is unmeasured. A provider writes `ILPITCH` and `ILROLL`
every cycle it flies, at 10 Hz or faster, because the guidance computer's anti-windup reads them
(3.6.4). A guidance computer that cannot hold 10 Hz writes no command.

#### 3.6.2 Room for throttle and yaw

Throttle (`ILTCMD`) and yaw (`ILYCMD`) are reserved in prose only: nothing in the register or the
checker enforces a reservation, and a later mint comes through 9.1 anyway. Each would bring a word
of its own in `ILCAPS` (3.6.3), `ENG T` and `DISENG T` of its own on `ILCMD`, and a per-axis
engaged state. **`ENG` alone engages pitch and roll only**, together, and `ILENG` says both are
engaged. So until a third axis exists, a per-axis engaged key would say exactly what `ILENG` says;
it is minted with `ILTCMD`, by the item that builds throttle, which also defines `ILENG` from it in
the shared `InnerLoop`. A provider that flies pitch and roll is complete. What `ILTCMD` carries (a lever position, or a speed for a provider with its own energy
law) is for the item that builds it. **No law in the guidance computer may assume a throttle**:
every mode is complete in the left column below, and an autothrottle only adds the right one.
Pitch-only path control is speed-stable only above the minimum-drag speed, so FGCSPD's floor in
VS, ALT and the capture is no lower than it, for every provider (AERO 5 on #731).

| Mode | The pilot's throttle (today) | An autothrottle (reserved) |
|---|---|---|
| VS, capture | Pitch flies the rate. Speed is the pilot's. FGCSPD bounds the rate through pitch (9.7) | Pitch flies the rate; throttle holds the speed |
| ALT | Pitch holds the altitude. At too little power FGCSPD gives up height to hold the minimum speed | Pitch holds the altitude; throttle holds the speed |
| IAS (ILOOP5) | Pitch holds the speed. The power is what the pilot set | Pitch holds the speed; throttle goes to a set climb or descent power |
| LVL | Pitch to `VS 0`, then `ALT`. The power is the pilot's | The same pitch; throttle to a configured recovery power inside FGCSPD's limits, idle in the high-speed band |
| ROL, HDG, NAV | No throttle | No throttle |
| Throttle axis lost | | Throttle disengages alone. The mode stays on, flown as the left column, with a caution. Pitch and roll stay engaged |

#### 3.6.3 Provider levels, per axis, in `ILCAPS`

`ILCAPS` stays a comma-separated list. ATTX1's `ATT` word splits into one word per axis and level:

| Level | Words | What the provider takes | Examples |
|---|---|---|---|
| Attitude (the default) | `PATT`, `RATT` | `ILPCMD`, `ILRCMD` | X-Plane's flight director entry (`xplane_inner`); ArduPlane in GUIDED through `SET_ATTITUDE_TARGET`; our own core (ILOOP2) |
| Whole autopilot | `HDG`, `TRK` (roll); `ALT`, `VS`, `IAS` (pitch) | the targets on `ILCMD`, as today | ArduPlane through the MAVLink role today |

- **The guidance computer picks per axis at engage**: attitude when offered, else the whole
  autopilot. It never drives a servo-level provider (X-Plane's servo entry, XPB-036; a CAN-FIX
  smart servo): the attitude loop needs 50 Hz (3.6.1) and is not in the gateway. A servo-only
  device does not hold the `IL*` claim; our core in front of it does, offering `PATT,RATT`
  (3.6.5). So no servo word is minted. With neither level on an axis, the modes that need that
  axis leave `APCAPS`.
- **No word without a key.** `TATT` and `YATT` stay out of `ILCAPS`'s vocabulary, in code
  (`inner_loop.CAPS`) and in 9.1, until `ILTCMD` and `ILYCMD` exist, so no provider can offer a
  word with no key behind it.
- **The level is fixed while engaged.** A change of provider (another holder of the `IL*` claim)
  or of the level offered on an engaged axis is an `AUTO` disconnect, "Inner loop changed". It is
  never a hand-over mid-flight: the laws flying the airplane would change under the pilot.
- **The pilot is told when the provider's laws fly a path.** At target level the guidance
  computer logs it and puts it on its status. A cockpit indication is a look for Bill; none is
  proposed for the simulator slices.
- **The targets still go at both levels**, at 2 Hz, and are still echoed on `ILLAT` and `ILVERT`.
  At attitude level the provider does not fly them: it holds them as its bounds (9.11).
- **What it brings of its own monitoring is declared beside it, on `ILMON`** (ILMON1, 9.13), not
  in `ILCAPS`: those words fly nothing, and `ILCAPS` is written empty while a provider's feed is
  not fresh, where a declaration of what it is built with must not vanish.

#### 3.6.4 The flight-path law in the guidance computer

With an attitude-level provider engaged, each mode is a pitch and a bank from the laws the flight
director already has (`plugins/guidance/laws.py`). **The bars and the autopilot fly one command.**
`FDPITCH` and `FDROLL` stay `ILPITCH` and `ILROLL` (section 5), which at this level are the
command as the provider flies it, after its own limits.

| Mode | Pitch | Bank |
|---|---|---|
| VS | Step 2 of `doc/own_inner_loop.md` in its absolute form: `theta_c = theta_I + K_g (gamma_c - gamma)`, `theta_I` integrating `K_gi (gamma_c - gamma)` from the pitch at engage. Not `fd_pitch`, whose gain through an attitude loop would be the provider's (AERO) | |
| capture | `capture_rate` (4.4), then the VS law, with tau from the provider's lag (ATTLAW1) | |
| ALT | Step 1's: `hdot_c = clamp((a - h) / tau_h, +/-500 fpm)`, `tau_h` 5 s, at least twice the flight-path loop and not the capture's tau, with the entry clamp; then the VS law | |
| LVL | `VS 0`, then `ALT`; the recovery's unload-roll-pull order (ATTLAW2) | to 0 at the full roll rate |
| HDG, TRK | | The turn-rate law, `phi_c = atan(V psi_e / (g tau_psi))`, its small-error gain kept within ROLLIN1's 0.5 to 1 deg/deg over the speed range, clamped to the bank limit, at ROLLIN2's roll rate. A fixed 1 deg/deg tightens the loop at low speed (AERO 12a on #731). As built (ILOOP4): `tau_psi` 7.6 s, the gain 1 at 145 KTAS and held within 0.5 to 1 (`laws.turn_roll`) |
| NAV | | `nav_track` (4.5) as a track, then as TRK |

Everything section 4 says of a mode, its arming, its capture and its refusals holds. What moves
into the guidance computer with steps 1 and 2 of `doc/own_inner_loop.md` is its protections too:
every anti-windup clamp, the ALT entry clamp, and step 1's slews (0.1 g on `hdot_c`, 0.2 g for an
FGCSPD bound, the recovery's limit). The provider's limits are split across the bus from the
integrators, so `theta_I` is back-calculated from `ILPITCH`, the command as flown, whenever it
differs from `ILPCMD`. With the provider flying the commanded pitch, a frozen static port is
chased by **our** law, so ATTLAW2 **adds** the air-data response check of that document's
section 4 to the guidance computer; the provider keeps its own (9.11). ATTLAW2 carries all of
these. Because the shaping is ours, a provider limit clips only a wrong command, and every clip is
logged. As built by ATTBOUND1 (9.11 item 2), a command outside a limit is also shown on `ILMSG`;
a rate clip is shown there only once ATTLAW2 has moved the shaping inside the provider's band.
Until then the guidance computer's ALT and LVL arrest is held at that band, 0.2 g
(`laws.ARREST_ACCEL_G`), so its trim does not wind against a clipped pitch.

**As built (ATTLAW2).** The law is ATTLAW1's (`laws.fd_pitch`): a trim, the path wanted (the rate
wanted, slewed, as `ref`), its lead and the error from its lagged path, not step 2's
`theta_I + K_g (gamma_c - gamma)`. So the protections land on those states
(`doc/plugins/guidance.md`, "The law's protections at attitude level"):

- **Anti-windup.** The clamps that can hold the command are ours (+/-15 deg) and the provider's,
  seen on `ILPITCH`. While either holds it, the trim and the rate wanted stop in the direction that
  drives further in. A pitch flown past every command sent in the last 1 s (`ATT_LOSS_S`, the oldest
  command a provider may fly) is the provider's clip, and the trim is back-calculated to it at once.
  The window is that long because ArduPlane's echo comes at 5 Hz and up to 1 s old: judged against
  the last two commands, an echo 0.3 s late read as a clip and the law limit-cycled (AERO on #801).
  Only a limit moves the trim. A clip is one when it has held over 0.5 s, with `ILPITCH` itself
  moving toward the commands at less than 0.5 deg/s. Otherwise the provider is slewing toward the
  command, as ILOOP2's core does in its recovery from the airplane's pitch, or ATTBOUND1's 0.2 g slew.
  There the trim is not moved, and the rate wanted only stops going further in. The rule is judged
  on `ILPITCH`'s own motion over a span that holds a fresh echo at 5 Hz with one lost, or at 2 Hz,
  because an echo unchanged between cycles reads as held. `ILPITCH` is not judged for 1 s after an engagement's first command,
  since until then it may be the provider's pre-engage value. Back-calculated to a slew, LVL from
  26 deg nose down wound the trim toward the dive: 24 s to level on ILOOP2's core, and 33 s with a
  5 Hz echo (AERO, AER-9216), against 10 s now.
  This is the guidance computer's form of "`theta_I` back-calculated
  from `ILPITCH`". Step 1's bounds, the `|a - h| / tau` bound and the entry clamp, act on the rate
  wanted before the slew. The trim integrates only within 50 fpm of the rate wanted, so they wind
  nothing. Read on the stand-ins, the trim wound to the clamp against a 4 deg clip. VS 0 then took
  12.7 s and 126 ft to stop the climb, against 4.1 s and 29 ft with the back-calculation.
- **The `|a - h| / tau` bound** was compared with ALT's 1,000 fpm cap, so any VS over 1,000 fpm
  flew 1,000 however far its limit. It now compares the bound itself.
- **The slews.** 0.1 g, LVL's and ALT's 0.25 g (ATTLAW1), 0.2 g for an FGCSPD bound, and +0.5 /
  -0.3 g in the recovery band, keyed on the state as `doc/own_inner_loop.md` section 4 keys it. The
  recovery's rate is kept until its slew arrives, or until the mode or its target changes. ATTLAW1's lead is 2 s of the path wanted's rate,
  so dropping to 0.25 g mid-slew would step the command by several degrees; section 4's "`theta_I`
  set to the `theta_c` the recovery was flying" has no lead to meet.
- **Unload, roll level, then pull** applies in the band and in LVL, banked past 30 deg: the rate
  wanted follows the path the airplane has, so the law adds no pull. It does not bound the load
  factor at 1 g: held at a steady angle of attack, n grows as V^2 in a long roll-out. LVL counts as well because an LVL pressed at exactly
  45 deg of bank, the engage envelope's edge, is outside the band and pulled 1.26 g at 40 deg. On
  ATTSIM1's SR22 from 45 deg and -1,500 fpm the unload holds 1.02 g while banked. It costs 43 ft
  more height, 189 against 146. **On X-Plane** (`doc/evidence/attlaw2/`, from 44 deg and -1,400 fpm)
  `dev` pulled 1.64 g while banked and climbed to +431 fpm; this law commanded the nose down until
  30 deg, peaked at 1.29 g, the moment X-Plane's servos came on holding the pitch, and levelled with no
  climb, for 140 ft lost against 54. The 1 g rule is not met there: that peak is the provider's to cap
  (9.11 item 2, ATTBOUND1). Commanding the 1 g path harder moved it only to 1.27 g.
- **The entry clamp** is built as step 1 states it. It holds the hand-over at 177 fpm, where the
  plain law rose to 271 (`test_the_alt_entry_clamp_never_speeds_the_capture_up`).
- **ALT's law is this table's** (ALTTAU1, AER-9254, from AERO's item 4 on #801):
  `laws.alt_rate`, `tau_h` = `CAPTURE_TAU_PER_LAG x PATH_LAG_S`, 5 s, to at most 500 fpm. The
  flight-path loop is ours, so `tau_h` is twice its lag whatever the provider, damping 0.71. ATTLAW2
  had kept the flight director's `hold_rate`, on the capture's tau from the provider's lag (11.6 s
  on ArduPlane's 5.8) to at most 1,000 fpm; with one tau for both the entry clamp never bound. It
  binds now, at every capture on a provider whose lag is over 2.5 s. On ATTSIM1's SR22 a 200 ft
  displacement comes back at 496 to 498 fpm on `VS` (933 and 913 on the capture's tau), 5 to 6 ft
  past, in about 26 s instead of 17; captures at 500 to 1,500 fpm pass the altitude by 2.3 to 10.1
  ft on X-Plane's lag and ArduPlane's. The comparison law beside a target-level provider keeps
  `hold_rate` on the capture's tau, the law that provider is modelled as flying (7.2).
- **The air-data response check** stops the command with an `AUTO` disconnect, "Air data lost".
  It does not use section 4's form, pitch against VS, for Safety and Compliance's review on #801:
  - **Pitch is the path plus the angle of attack.** Section 4's 5 s window missed the law's own
    chase, whose trim moves the pitch at 0.6 deg/s at most. A longer window then read a change of
    angle of attack at a steady path as a frozen static: a flap extension and an idle
    deceleration in ALT, and a nose-high LVL recovery as the speed built, all disconnected on
    ATTSIM1's SR22 with true air data.
  - **So the check is inertial.** The change of `VS` over each window of 5 to 15 s is compared
    with the change of a vertical speed no air pressure moves. That is the geometric vertical speed
    of `VPATH` and `GS` where both are written (the simulators), or else `ANORM` integrated as
    `g cos(theta) (n cos(phi) - cos(theta))`, with the pitch for the path so that no air data
    enters it. Where `ALONG` is valid the vertical acceleration is taken with the ball centred,
    `g (ALONG sin(theta) + n cos(theta) cos(phi) - 1)` (AIRLAG1). Both forms leave out the lateral
    term, `ALAT sin(phi) cos(theta)`. In a steady straight slip they read a vertical acceleration of
    `-g sin(phi)^2 cos(theta)^2` that is not there. A slip held 12 deg wing low or more, as on a
    crosswind final with the flight director alone, trips the check with true air data, as it did
    before AIRLAG1 (Safety and Compliance on #857). `ALAT` is not taken until its writers agree on
    what it is: stratux writes `-sin(slip angle)`, a proxy. `ANORM` alone leaves out
    `sin(theta)` times the acceleration along the body. That is 0.03 to 0.06 g in a takeoff's
    climb-out or a go-around, past the bias allowed, and both lost the flight director's bars on
    a stand-in with a 3 s VSI. The reference is lagged 1 s as the VSI lags. The two agree within
    300 fpm, plus 0.02 g of accelerometer bias over the window, plus 1 s of the reference's rate
    at each end of the window, for an indicator lagging by other than 1 s. A disagreement
    held 1 s is air data lost.
  - **The lagged reference starts on the indicator's own reading** (AIRLAG1). It used to start on
    the flight path with no rate, and so read an indicator still catching up as a disagreement.
    X-Plane's VSI was 680 fpm off the path as NOPT1's air start unpaused, and every counted NOPT1
    flight disconnected "Air data lost" in LVL's recovery with true air data. Replayed from a
    start each second of f3, 5 of 641 starts tripped; started on the indicator, none do. Any
    engage in a pull or a pushover did the same with a 1 s VSI. On the flight path that is the
    whole indicator's state. On `ANORM` the integral has no level of its own to start from, so
    no window starts in the first 3 s, while the lagged reference settles as the indicator does.
    A static frozen before the engage is caught at 6.0 s on the flight path, as before, and at
    12.6 s on `ANORM`, 3.2 s later than before. One that freezes engaged is caught as before.
    The provider's copy (9.11) starts on its own VS too, and logs the check's numbers when it
    lets go.
  - **An indicator slower than about 2 s is past the check's allowance** in a sharp change of
    rate. On the SR22 model with the autopilot settled, a pilot's pitch trim driving the nose
    3 or 6 deg off at 2 or 6 deg/s trips nothing with the VSI 1 or 1.5 s behind (X-Plane's
    measures 0.9 to 1.1 s). With a 2 s VSI the 6 deg kick at 6 deg/s trips, and with 3 s the
    3 deg ones do. An engage in a 750 fpm/s pushover or LVL's 0.5 g pull trips from nearly any
    start with a 2 or 3 s VSI, as it did before AIRLAG1. The allowance is 1 s of the reference's
    rate at each end of the window, and the 1 s model has settled while a slower indicator is
    still moving. It has not been widened (`doc/evidence/airlag1/`).
  - **With neither reference there is no check.** That is said in the log and on the plugin's
    status, and the provider keeps its own (9.11). No guarded input remains: a change of angle
    of attack moves neither vertical speed, and nor does a turn.

  A frozen static at -500 fpm is caught 3.5 s in on `ANORM`, with the pitch 2.9 deg past where it
  was. With `VPATH` and `GS` it is caught 4.6 s in. The flap (3 and 6 deg zero-lift shifts), the
  idle deceleration to under 95 KTAS and the nose-high LVL stay engaged.

  **With the flight director on alone the same check runs (FDAIR1, from Safety and Compliance's
  review of #801).** The bars come from the same law, so over a frozen static they chase it as the
  law does engaged. A pilot who follows them flies the same dive, and the frozen altimeter and VSI
  agree with it. A loss stops writing `FDPITCH` and `FDROLL`, which go old as they do with no
  command, puts "Air data lost" on `APMSG`, and keeps the flight director's modes. The bars stay
  away until `FD` is pressed off and on, or an engage is taken, whose own check then judges afresh.
  An automatic disconnect for air data lost leaves the flight director on without its bars in the
  same way. After any other disconnect the flight director goes on with the autopilot's check, its
  history and all, rather than starting afresh in the transient a disconnect often brings. While the bars are away "Air data lost" stays on `APMSG` whenever nothing newer is
  said. Over the airframe stand-in flown to the bars, a frozen static at -500 fpm took the pilot to
  -15 deg of pitch and 3,400 fpm down before; now the bars go 3.5 s in on `ANORM` and 1.0 s on the
  flight path, no later than the autopilot's disconnect (3.6 s and 1.1 s). The flap and idle
  deceleration cases, flown to the bars on ATTSIM1's SR22, keep them.

#### 3.6.5 The providers

| Provider | Level | State |
|---|---|---|
| X-Plane (`xplane_inner`) | attitude, both axes | **Built** (ATTX1). The flight director entry with X-Plane's servos on; its trim runs (XPB-034 to XPB-037). It moves to the float keys with ATTKEYS1. A gateway that dies engaged leaves X-Plane flying the last command (XPB-035): ATTWDOG1 (fix-gateway#773) |
| The stand-in (`tests/standin_inner_loop.py`) | attitude and target | ATTX1's `AttitudeFlown` flies attitude in the tests; ATTKEYS1 gives the stand-in both levels, so every mode test runs at each. ATTSIM1 (#774) adds a model with a speed |
| ArduPlane (the MAVLink role) | target today; attitude with ATTAP1 | In GUIDED, `SET_ATTITUDE_TARGET` sets the roll and pitch ArduPlane flies and skips TECS's pitch. Read in `ArduPlane/mode_guided.cpp` (master at e99d668c), not flown: each axis falls back to ArduPlane's own GUIDED navigation `GUIDED_TIMEOUT` after the last message, 3 s by default. Our 1 s loss release (MANUAL) comes first, but it is a gateway write: it covers a live gateway that stops commanding. A dead gateway is level 1's (9.5); in SITL nothing releases, and ATTAP1 records what ArduPlane flies after `GUIDED_TIMEOUT`, uncredited. Refusing a throttle output, frozen decision (f), still holds |
| Our own core (ILOOP2) | attitude, both axes | **Built** (ILOOP2, fix-gateway#721): step 3 only (`doc/own_inner_loop.md`, "Rescoped by ATTSEAM1" and "As built"), the C core in `ilcore/` behind the box `fixgw.ilbox`, a process of its own over netfix, through X-Plane's servo entry with the pilot's yoke live. The bench's `core` position |

#### 3.6.6 The `xplane` plugin's jobs, selected apart

Four jobs, and **a change of autopilot provider touches only the fourth**: (1) sensors, the
`datarefs:` rows; (2) panel sync, the seven dials both ways, which is the `autopilot:` block with
`commands: false` (XPSYNC1, #752, open), on in every bench position (XPSYNC2 for `attitude`); (3) radios
and navigator, the `nav`, `com`, `adf`, `xpdr`, `audio`, `steer` and `crossfill` blocks; (4) the
provider, one of X-Plane's own autopilot (`commands: true`, the bench's `xplane`), X-Plane's servos
as our inner loop (`xplane_inner`, `attitude`), or neither (`ours`). The claims of section 8 keep
it to one, and the bench switch writes only job 4's lines. Job 4 is selected in three places, not
one: the `XPLANE_INNER` preference, `mavlink.yaml` `inner_loop:`, and `xplane.yaml` `autopilot:`
(with `commands:` once XPSYNC1 lands); the bench positions are one table
(`tools/sitl_bench/sitlbench.py`). The pegged VOR needle of 2026-12-25 was job 4 switching job 2
off, and `connections/xplane_inner.yaml` on `dev` still says to turn the `autopilot:` block off,
which job 2 being on in `attitude` contradicts: XPSYNC2 changes it. XPSYNC2's guard, that X-Plane's own dials cannot move the airplane under
the flight director override, is the check that job 2 is safe beside `xplane_inner`.

#### 3.6.7 The bench

- **Bill flies `attitude` by default**: our modes and laws, X-Plane's servos and trim. Our own
  core (ILOOP2) is a fourth position, `core`: our modes and laws, our core, X-Plane's servo entry,
  and the pilot's yoke live and adding. X-Plane's trim stays where the pilot left it, and `AP TRIM`
  reads the core's effort.
- **`ours` (ArduPlane SITL) is parked, not deleted** (Bill, 2026-12-26). It is kept for: the
  software twin of a flight controller, for FGCDISC's bench; FGCCI's CI gate, which runs both
  levels once ATTAP1 lands; and the like-for-like comparison of ILOOP2 at the same seam
  (`doc/own_inner_loop.md` section 8). It goes only if Bill rules ArduPlane out as a provider.

## 4. The modes

The mode names are those of `src/fixgw/autopilot_names.py`; the guidance computer adds none.

### 4.1 Mode map

| Request | Active state (`APLAT` / `APVERT`) | Inner-loop requests | AFC8 / AFC8b measured | Refused (on `APMSG`) when |
|---|---|---|---|---|
| `AP` (engage) | `ROL` and the vertical below | engage; `TRK` the current track; vertical per D2 | engage held heading and altitude from GUIDED entry | the inner loop is not ready (`ILCAPS` old, a foreign mode); attitude or air data invalid (section 7.3) |
| `HDG` | `HDG` | `HDG` bug, converted to true, at the bank limit | 15 deg steady at 15 commanded, no overshoot in the SR22 | `HEADBUG` old or bad |
| `NAV` | `GPS` (stage 2); `VOR` later | `TRK` from the roll-steering law (4.5) | TRK 90 deg right: 15.1 deg bank, within 1 deg at 53 s, no overshoot | no valid guidance (4.5) |
| `ALT` | `ALT`, `APALTREF` the held altitude | `ALT` at the current indicated altitude, to the nearest 10 ft | held within 1.1 m for 120 s | `ALT` old or bad |
| `VS` | `VS`, with `ALT` armed toward `ALTSEL` | `VS` at `VSSEL`, limit `ALTSEL` when it lies ahead | +476 fpm for +500 (sd 72); -863 for -1,000 (sd 73) | `VSSEL` 0, or `VS` old or bad |
| capture at `ALTSEL` | `APALTCAP` true, then `ALT` | a falling `VS`, then `ALT` (4.4) | lag 5.8 s descending; ALT-capture overshoot 4.6 m with no rate limit | |
| `IAS` | `IAS`, with `ALT` armed | `IAS` at `IASSEL` inside the speed limits; at attitude level only, the pitch our own law's (4.7, ILOOP5) | not on ArduPlane | `IASSEL` 0; the airspeed not confirmed by the speed protection (9.7); not in `APCAPS` without `PATT` and `IAS` in `ILCAPS`, a stall speed and a second source |
| `LVL` | `LVL` / `LVL` | engage if off; `TRK` re-taken from the current track until the bank is under 3 deg; `VS 0`, then `ALT` | | never refused while the inner loop is engaged or can engage |
| `TRK` | | | | deferred (D6): not in `APCAPS` |
| `APR`, `VNAV` | | | | later stage (section 12): not in `APCAPS` |
| `FD` | `FDENG`; with the autopilot off, `ROL` and `VS` as at an engage (D2) | none | | `FD` with the autopilot engaged: it stays on (section 5) |
| `YD` | | | | no yaw axis in this design: not in `APCAPS` |
| `DISC` | `APENG` false, `APDISC` `PILOT` | disengage | | never |

A press of a mode that is active cancels it, as the contract says ("a press toggles"). Cancelling
the active lateral mode drops to `ROL`; cancelling the active vertical mode drops to the engage
default (D2). Cancelling an armed mode disarms it.

### 4.2 Engagement defaults

AC 25.1329-1C para 27a(5) (page 14): with no flight director engaged, "the lateral mode at
engagement may roll the airplane to wings level, and then hold the airplane heading/track", and
"the modes at engagement should be annunciated, and any associated selected target values should be
displayed". Para 28a(1)(e) (page 18) lists vertical speed or flight path angle, and heading hold or
bank angle hold, as acceptable basic modes.

- **Lateral: `ROL`, meaning wings level, then hold the track.** The interface has no bank-hold
  request, so `ROL` cannot hold a bank the way a GFC 500 does above about 6 deg. It rolls out.
  That is what the AC describes, and it is annunciated as `ROL` because the contract has no
  separate wings-level name. The difference from a GFC 500 is recorded here; it needs no `APMSG`,
  because the pilot sees the airplane roll level.
- **Vertical: decision D2.** The interface has no pitch-hold request either, so `PIT` is not on
  offer. The recommendation is **`VS` at the current vertical speed, rounded to 100 fpm**, with
  `VSSEL` set to it so the box shows what is being flown, and `ALT` armed toward `ALTSEL` if it lies
  ahead. That is the AC's acceptable vertical speed basic mode, and it is the least disturbance to a
  climb in progress. The alternative, `ALT` hold at engage, levels off a climb the pilot did not
  ask to stop. Setting `VSSEL` makes the guidance computer an external writer of a pilot setting,
  which the register allows with an `echo` cell (`doc/key_writers.md`, "Writers by class"); the
  X-Plane source writes the same key the same way.
- **With the flight director on**, the autopilot engages in the flight director's active modes
  and targets, per para 27a(6) (page 14), the capture included, and `VSSEL` is left as it is (row
  FGCFD). The flight director itself comes on in `ROL` and `VS` at the current rate, synced to
  `VSSEL`, the same defaults: AC 25.1329-1C para 28a(1)(e) (page 18) finds vertical speed and
  heading or bank hold acceptable basic modes at a flight director's engagement.
- **Engagement outside the normal envelope** is refused, not flown (para 27a note, page 15): a bank
  over 45 deg or a pitch outside +/-20 deg refuses `AP` with "Out of limits: use LVL". `LVL` is the
  one request that engages from there (4.6).

### 4.3 HDG

- The bug (`HEADBUG`, magnetic) is sent as true with `MAGVAR`. The inner loop turns the short way.
- **A bug turned past 180 deg** turns the way the bug moved, as pilots expect from a heading knob:
  the guidance computer sends an intermediate heading at most 150 deg ahead in the direction of
  the bug's movement until the remaining turn is the short way. The X-Plane source found the
  opposite failure (`XPB-018`, a +40 bug flown as 320 deg the other way) and avoided it on its side
  (`doc/autopilot_keys.md`, "Targets").
- **Bank limit: the lesser of 25 deg and a standard-rate turn** at the current true airspeed
  (bank = atan(V * omega / g), omega = 3 deg/s; about 17 deg at 110 KTAS). AFC8b flew 15 and 25 deg
  cleanly. The number is a proposal (decision D5, with the other safety cues).
- **The roll-out needs no lead from us for HDG**: the inner loop captures the heading with no
  overshoot (AFC8b, 0 deg in three turns). It is gentle: the last 6 deg of a 25 deg-bank turn took
  more than 7 s. The FD shows that roll-out as it happens (section 5).
- **Roll rate (ROLLIN1, fix-gateway#719).** The roll-in was not gentle: ArduPlane's heading law
  asks 0.87 deg of bank per degree of error, clamped to the limit, so a large turn asked for the
  whole limit at once and the SR22 rolled to it in about a second (Bill's bench flight,
  2026-12-25). The guidance computer now holds its own roll command to 5 deg/s in ROL, HDG and NAV,
  through every mode change and capture, and shapes the target and bank limit it sends so the
  inner loop follows it (`doc/plugins/guidance.md`, "Roll rate"). 5 deg/s: the S-76 autopilot
  the FAA flight-tested, in heading select (FAA-H-8083-16B p. 7-5, Figure 7-3, a sample); TERPS's
  SOIA design assumes roll-in at 3 deg/s nominal, up to 5 (Order 8260.3G p. E-17, Appendix E
  para 6a). Neither is a requirement; AERO reviewed the rate (AER-9017). LVL is not limited (4.6).

### 4.4 VS, ALT and the capture at ALTSEL

AC 25.1329-1C para 64g (pages 47-48) sets the capture's expectations. Our design meets them as
follows:

- **Armed automatically** (64g(2)(a)): `ALT` is armed whenever `ALTSEL` lies in the direction of
  the vertical mode's travel, and annunciated in white, as the head's lamps already show
  (`ARMED_BY = {"ALT": "APALTCAP"}` and `APVERTARM`).
- **The law.** In `VS` at rate r toward `ALTSEL`, the remaining height is h. The guidance
  computer commands `VS` at the lesser of r and h / tau, so the commanded rate falls
  exponentially as the airplane nears `ALTSEL`. The capture starts when h < |r| * tau. **tau is
  set from the inner loop's measured lag, at least twice it**: with AFC8b's 5.8 s, tau is about
  12 s, so a 500 fpm climb starts to round off about 100 ft below. `APALTCAP` is true from the
  start of the capture until the airplane is within 50 ft of `ALTSEL` with |VS| under 200 fpm; then
  `APVERT` is `ALT` and `APALTREF` is `ALTSEL`. The lag belongs to the inner loop and the airframe,
  so **the inner loop states it** (ATTLAW1, fix-gateway#772): `CAPTURE_LAG_S` on the
  implementation that holds the inner-loop keys, measured on its own airplane. ArduPlane's is
  AFC8b's 5.8 s (the SR22 under SITL, ArduPlane on the throttle); X-Plane's servos, flying our
  pitch, are within 1 deg of it in 2.5 to 3.6 s (XPB-034), so theirs is 3.0 s and tau 6 s. An
  inner loop that states none gets 5.8 s. `capture_lag_s` in `guidance.yaml` still wins for every
  inner loop, for an airframe measured by hand; the engage logs which applies. THR0 re-measures
  the lag and the capture overshoot pitch-only (section 4.7).

  **Design state, THR0 (AER-8617, 2026-12-22; report in maos-workspace `makerplane/briefs/thr0_pitch_only_inner_loop_spike.md`).** No
  pitch-only ArduPlane configuration has a lag to set tau from. On X-Plane's SR22, with the best
  setting THR0 found (`TECS_INTEG_GAIN 0`), the lag ran 26-57 s; with the stock tune a descent
  after a level hold never starts, so it has no lag at all. **tau stays 11.6 s** (twice AFC8b's
  throttle-on 5.8 s) as the design value for an inner loop that meets section 11's yardstick. It
  is unmet by ArduPlane pitch-only, not a number to widen. Every capture that completed overshot
  0-8 ft on SITL's model and 1 ft on the SR22, well inside the 50 ft budget (D5).
- **The target never passes `ALTSEL`.** The `VS` request carries `ALTSEL` as its limit, so even a
  guidance computer that stops mid-capture leaves the inner loop holding `ALTSEL`, not climbing.
- **Overshoot budget: 50 ft** (proposal, D5). AFC8b's capture with no rate limit overshot 4.6 m
  (15 ft) and settled 3.3 m high; the exponential law should do better. SITLAP1 measures it.
- **A selected rate is held inside the airplane's limits** (VSLIM1, 9.11 item 2): 2,500 fpm down
  and 4,000 fpm up unless the aircraft profile states its own (VSLIM2), which fix-gateway reads
  from the top-level preferences `ap_max_descent_fpm` and `ap_max_climb_fpm` (VSLIM2b, 9.11
  item 2). A `VSSEL` past either,
  from any writer and with the autopilot on or off, is written back at the limit and said, "VS
  limited to 2,500 fpm down", so an extreme entry is never carried and the box shows what is
  flown (Bill, 2026-12-28: "We should validate user input so it's not possible to enter an
  extreme number"). A VS engage at a rate past them engages at the limit, said the same way.
- **Changing `VSSEL` during a capture does not stop the capture** (64g(2)(c)). Changing `ALTSEL`
  during a capture (64g(2)(g)) cancels it: the mode returns to `VS` toward the new `ALTSEL`, with a
  flash on the FMA, or to `ALT` at the current altitude when the new `ALTSEL` is behind. Selecting
  another vertical mode during a capture is refused, except `ALT` (64g(2)(f)).
- **`BARO` changes** move the indicated target smoothly and keep the capture (64g(2)(h)),
  because the boundary is indicated (section 3.1).
- **`ALT` pressed** holds the current indicated altitude, rounded to 10 ft, as `APALTREF`. It never
  holds `ALTSEL` (Bill, AER-5808: showing the preselect as the held altitude is the shortcoming
  `APALTREF` fixed).

### 4.5 NAV

Stage 2, built in SITLNAV1 (fix-gateway#595).

- **The law.** A course over ground: the desired track plus an intercept that grows with the
  cross-track error, `TRK = DTK + clamp(k * XTK, -45, +45)` deg, sent at the bank limit. The
  engine already measures cross-track from the fly-by arc during a turn (`FPLXTK`, AER-4715), so
  the law follows the arc the needle follows, and the guidance rules table (`makerplane/briefs/
  flight_plan_plan.md` section 3.3.1) stays the only place a turn rule lives. The turn lead
  accounts for the inner loop's slow roll-out (AFC8b), from the next leg's course.
- **Engage and arm.** `NAV` from `HDG` arms (`APLATARM` `GPS`) and captures when the intercept
  would turn onto the leg; `NAV` with the airplane already near the leg engages at once.
- **Loss of guidance** (`FPLCRS` or `FPLXTK` old or bad, `SUSP`, `VECTORS`, OBS, end of plan) drops
  to `ROL`, wings level holding the track, with `APMSG` saying why. Never a held stale course.
- **The MAP's suspend is the one `SUSP` flown** (GOMISS3, fix-gateway#863; Bill's option 2 on
  GOMISS1, pyEfis `docs/going_missed_spike.md`). With `FPLSUSPMAP` 1 NAV flies FROM the MAP on the
  final course's extension, the path the needle already reads there (guidance rules table, MAP
  row), and stays on through Fly the missed, so it flies the missed's first leg from where the
  engine starts it. Before, the suspend dropped NAV to wings level before the pilot acted, and a
  NAV press made late after Fly the missed armed on a turn it was no longer closing on and waited
  (GOMISS1 n1). The pilot's `SUSP` and vectors are still a loss, and HDG takes over at a press
  (hazards GM-2, GM-3).
- **A coded heading in the missed approach is flown** (MISSHDG1, fix-gateway#899). Bill flew the
  KHKY ILS RWY 24 missed on 2026-12-31: climb to 1,700 ft, turn right heading 340, join 094 to
  BZM, hold. The engine stopped at the heading leg (`VECTORS`, NAV dropped to wings level, the
  plan never moved on), and GPS was coupled again about four and a half minutes after the climb
  began. In cycle 2613, 1,130 of 10,165 missed approaches, at 426 airports, contain a heading leg,
  and 1,121 of the 1,134 such legs are a `VI` followed by a `CF`. Guardrail 4 ("the box never
  invents a heading") was written for legs that end on ATC's word. This heading, and its end,
  are coded. Section 4.5.1 is the design.
- **Which navigator: decision D4.** The guidance computer reads the `GPSSRC` select outputs
  (`GPSCRS`, `XTRACK`), not `FPL*` directly, so NAV follows whichever navigator the HSI shows
  (`doc/flightplan_keys.md`, "GPSSRC"). With `GPSSRC` 0 it has the engine's arc and next-leg
  course. With `GPSSRC` 1, an external navigator, it has the desired track and cross-track only, so
  it flies the needle with no turn anticipation of its own: the external box sequences its own
  turns. The recommendation is to allow NAV under `GPSSRC` 1 on that basis and annunciate it as
  `GPS`. SITLNAV1 refuses NAV under `GPSSRC` 1 until this is ruled.
- **As built (SITLNAV1, AER-8624; `doc/plugins/guidance.md`, "NAV").** k is set by a look-ahead
  time, `nav_lookahead_s` (20 s): the intercept is atan(XTK / (GS x 20 s)), so it reaches 45 deg at
  0.72 nm at 130 kt and a small cross-track decays with a 20 s time constant, slow beside the inner
  loop's heading response. "The next leg's course" is the engine's own `FPLCRS` from turn start: the
  engine moves the desired track to the next leg there and measures `FPLXTK` from the arc, so no
  key carries the next leg's course earlier, and reading it from the slot block would be the
  reconstruction the engine-state rule forbids (roadmap section 9, "Governing rule"). The turn lead is therefore the engine's
  (`d_ta` at its 15 deg `turn_bank_deg`), and the inner loop's late roll-in and gentle roll-out
  are absorbed by the bank margin above it (about 20 deg at 130 kt) and by the cross-track term.
  Since ROLLIN1 the roll-in is slower by design (5 deg/s), so the engine starts the turn earlier
  by the roll-in lead, GS x bank / (2 x rate), 0.054 nm at 130 kt, and measures the needle from
  the leg into the fix until the arc starts (guidance rules table, row 2).
  On the stand-in at 130 kt: peak cross-track 0.10 nm through a 90 deg turn, 0.02 nm through a
  60 deg turn. The capture (armed) is within that 0.72 nm reach, closing; NAV engages at once there.
  Under `GPSSRC` 1 it is refused, "NAV refused: external navigator", and NAV engaged drops to ROL
  when the pilot selects it.
- **`VOR`** (a VOR radio on the HSI) uses the same law on the radio's course and deviation, with
  the deviation converted to a cross-track by distance where DME exists, and an angular law where
  it does not. It comes with the later stage (section 12), because its capture and station
  passage cases are the approach work's too.
- **As built, en route `VOR` (VORNAV1, AER-9148, fix-gateway#717; `doc/plugins/guidance.md`, "NAV
  on a VOR").** Brought forward from section 12 after Bill, on the bench 2026-12-25, found NAV
  refused with a VOR on the HSI for a GPS reason. NAV now follows `NAVSRC`: the GPS flies the plan
  as above, a VOR radio flies its `COURSE` and `CDI`, shown `VOR`, and the GPS plan is never flown
  while a radio is on the HSI. A localizer is refused ("no approach mode", CAP-503); a supplemental
  receiver (`NAVSUPP`, SDRVOR3) is coupled and said at the press (Bill, AER-6245). No key carries a DME distance, so the law is
  angular: 3 deg of intercept per deg off the course, clamped to 45, as a course over ground, so
  the wind correction is the inner loop's. Near the station NAV holds the course: cued by the
  needle's rate, by its time to go, by TO/FROM changing, or by a flag with the needle centred; after
  a passage the gain grows with the time flown outbound, so the law's time constant stays at the
  GPS law's 20 s. A changed source, a retuned radio, or a flag past 2 s away from the station drop
  to ROL with `APMSG`; a flag that flickers is lost on the clock of its first flag. The one held
  course without guidance is the cone: a flag with the needle centred on the TO side is held for up
  to 60 s, because without DME it cannot be told from a lost signal there, and `APMSG` says
  "NAV1 flagged: holding course" while any flag is flown through (Safety and Compliance,
  AER-9200). Localizer and glideslope stay with the coupled approaches of section 12.

#### 4.5.1 Heading legs in the missed approach (MISSHDG1; Safety and Compliance reviews this section)

**Which legs.** A `VI` (heading to an intercept), or a `VA` (heading to an altitude) whose
altitude the engine can read, in a missed-approach segment (`FPLSkKIND` 5), followed by a `CF`,
with a turn direction of `L`, `R`, none or `E` (either). Every other vector leg stays `VECTORS`
as before: a `VM` or `FM` (they end on ATC's word), a heading leg followed by anything other than
a `CF`, and every heading leg outside a missed approach. SIDs are a later item if Bill wants them.

**What the engine publishes** (`doc/plugins/flightplan.md`, "Heading legs"). `FPLPHASE` is
`HEADING` and `FPLSTATE` stays `LEG`. `FPLCRS` is the coded heading, magnetic, and stays good.
The cross-track, needle, TO/FROM and distances are flagged failed, because there is no path to
deviate from. The slot's position is only a point on the heading, so `WPLAT`/`WPLON` and the
FROM point are flagged failed too. `FPLTURN` is the coded turn direction while that turn is owed:
from the start of the leg until the track is within the short way of the heading, that is, less
than 150 deg the coded way round or less than 30 deg past it. After that it reads `""` for the
rest of the leg, also across a restart. A drift or an overshoot past the heading is never read as
a 330 deg turn.

**What NAV does.** On `FPLPHASE` `HEADING` NAV sends the inner loop `HDG` at `GPSCRS` made true,
through `laws.heading_to_fly` with `FPLTURN`'s direction, as HDG turns a bug turned past 180 deg
(4.3). `APLAT` stays `GPS`, and `APMSG` says "NAV: heading 340" once per heading leg, never over
another message. The wording on the FMA and the HSI is MISSHDG2's: a display reads `FPLPHASE`
`HEADING` and `FPLCRS`, and reconstructs nothing. A NAV press during a heading leg engages at
once, because there is no path to arm on. An armed NAV stays armed and does not capture a heading
leg, so a pilot flying HDG with NAV armed is never turned onto the coded heading without a press.
The lateral monitor (7.2) judges the heading flown against the heading, not the track, so a
crosswind's drift is not read as a mistrack. NAV requires `FPLTURN` on a heading leg: old, bad or
never written, NAV is refused or dropped ("no coded turn"), never turned the short way. The
engine writes `FPLTURN` before `FPLPHASE` rises to `HEADING`, and lets `FPLPHASE` leave `HEADING`
only after the next course and cross-track are written; NAV reads `FPLPHASE` before and after the
course keys, as it reads `FPLSUSPMAP` (Architecture, AER-9639). Since no order of these writes
makes the switch atomic, a read across an edge can pair `HEADING` with the climb's course on the
way in or the next course on the way out: NAV flies and says a heading only once `GPSCRS` has
read the same, within 0.5 deg, on two cycles running, and holds its last target for a cycle that
differs (Architecture, #908). That costs one or two 10 Hz cycles at each edge. With no `FPLTURN` in the database
every heading leg stays `VECTORS`.

**Where the leg ends.** A `VA` ends at its altitude, as a `CA` does, and the `CF` is then flown
from wherever the aircraft is. A `VI` ends where its track meets the `CF`'s course:

- The engine predicts where the track meets the course from the ground track (`TRACK`), once
  the track has held within 2 deg for 3 s and within 30 deg of the heading: the heading is then
  being flown, and the wind is in the track. A track that is never that quiet (chop, a loose
  heading hold, a drift over 30 deg) is judged from its mean once it has settled: the circular
  means of the two halves of the last 10 s within 5 deg of each other, which a turn at 3 deg/s
  never is. Before either, while the aircraft is still turning to the heading, the prediction is
  along the heading and can only start the turn onto the course. It never judges a failure.
- **The bound** (Safety and Compliance, AER-9651, R1). A heading that will not meet its course
  is judged within 10 s of its track settling, however it wobbles. And whatever the track does,
  120 s into the heading leg's hold (the turn to the heading done), a leg that has not closed on
  its course over the last 20 s is judged diverging. Nothing holds a heading past the course
  coupled and unannounced.
- The turn onto the course is a fly-by turn at the point the track meets it, with the lead any
  fly-by turn takes (`turn_anticipation_nm` at the 15 deg nominal bank, and the roll-in lead,
  ROLLIN1), at any intercept angle up to 160 deg. `MAX_FLYBY_TURN_DEG` is a limit on turns at a
  fix. Flown over instead, a 125 deg intercept at 130 kt overshot the course by 0.9 nm. From turn
  start the leg is a line along the track to that point, the course is the `CF`'s, and the needle
  is measured from the turn's arc, as at any fly-by fix (AER-4715). NAV is then flying a track
  again, and the leg sequences at the turn's bisector.
- The leg also ends at once if the aircraft crosses the course, whatever the angle, or is within
  0.3 nm of it on an intercept of 45 deg or less. This covers the 35 `VI` legs in cycle 2613 that
  are within 5 deg of their course, most straight on from the runway (KABE ILS 06: heading 063,
  then 063 to MUDRE). NAV's intercept there is at most 23 deg at 130 kt.

**When the heading will not meet the course** the leg becomes `VECTORS` as before: `FPLSTATE`
`SUSP`, NAV drops to wings level with `APMSG` "NAV lost: VECTORS", and `FPLMSG` says why, e.g.
"HDG 340 NO INTERCEPT BZM: PAST FIX". The reasons are: past the fix (the track meets the course
beyond it, or the aircraft reaches the course beyond it); diverging (the track is parallel to
the course or leads away from it); too wide (past 160 deg); or a wrong turn (the turn onto the
course is not the `CF`'s coded direction). Only reaching the course past its fix is judged at
once; the rest wait for a judged track, steady or settled, within the bound above. Being abeam-past the fix is not itself a failure: on an
intercept over 90 deg the track runs back along the course as it closes, and KHSA ILS RWY 18's
heading leg starts 4 nm past STENN's abeam and meets its course 2 nm before STENN. Nothing is sequenced or turned
on a guess. The engine latches the state for the leg, across a restart, until the pilot acts.
The pilot's ways out are those of any vector leg: HDG, activating a leg (the `CF` is then an
intercept of its course), or RESUME, which does the same.

**Hazards.** Proposed rows, for Safety and Compliance's review on the MISSHDG1 PR. Severities are
theirs, and are provisional like section 14's. Safety and Compliance's proposal (AER-9651): HL-1
Haz (as AP-2's wrong-way turn; a missed approach's turn side is its protected side); HL-2 Haz
until the bound's tests land, then Maj once announced (`VECTORS`, "NAV lost", `FPLMSG`); HL-3 Maj
(bounded by the needle); HL-4 Maj (AP-5's misleading cue); HL-5 Maj. The closed-loop tests are
`tests/plugins/guidance/test_nav_heading_leg.py` (KHKY ILS RWY 24 and KHSA ILS RWY 18 from cycle
2613, 80, 130 and 180 kt, calm and 25 kt across the heading from each side, through the guidance
computer and the stand-in inner loop) and `tests/plugins/flightplan/test_heading_leg.py` (the
engine alone).

| Row | Failure | Mechanisms | Mitigation here | Test |
|---|---|---|---|---|
| HL-1 | Turn the wrong way to the heading | Coded direction lost or not read; a turn of about 180 deg flown the short way; an engage mid-leg after the pilot has turned past the heading, turned all the way round. Residual: on an unsteady track a crossing of the course sequences without the too-wide and wrong-turn checks (only past-the-fix); the aircraft is then on the coded course, so it is a wide or wrong-way turn onto the course, not off it, and the bound above narrows it | `FPLTURN` carries the coded direction while the turn is owed, and NAV flies it as HDG flies a long-way bug; a turn that is done is never owed again, also after a restart; an unreadable direction leaves the leg `VECTORS`; NAV requires `FPLTURN` | KHSA's coded left turn of 172 deg in every matrix case; `test_a_coded_turn_the_long_way_is_owed_until_the_short_way_is_the_coded_way`; `test_a_drift_past_the_heading_is_not_a_turn_owed`; `test_a_heading_leg_with_an_unreadable_turn_stays_vectors` |
| HL-2 | Heading held past the course | The intercept point mispredicted (wind, a wrong track); a cycle that jumps across the course; the turn lead missed; **the track never quiet** (turbulence, a loose heading hold); **a drift over 30 deg**; a `VA` whose altitude has failed (`alt_ft` None) never ends, the same as a `CA` on `dev`, so no change is owed here | The prediction is from the judged ground track; the leg ends at once on a crossing; the bound above (judged within 10 s of settling, and the 120 s not-closing backstop); at a failure the leg is `VECTORS`, NAV drops with `APMSG`, and `FPLMSG` says why | the matrix (the course joined in every case); `test_crossing_the_course_ends_the_leg_at_once`; `test_a_wobbling_diverging_track_is_judged_within_the_settling_time`; `test_a_settled_track_drifting_over_30_deg_is_judged`; `test_a_leg_never_judged_and_not_closing_is_ended_by_the_backstop`; `test_a_track_still_turning_is_never_judged` (no verdict mid-turn); `test_diverging_is_judged_only_on_a_steady_track` credits only that the verdict is not early |
| HL-3 | Missed intercept: overshoot, or the course joined past its fix | A wide intercept flown over; a fast turn with too little lead; the track meeting the course beyond the fix; a turn onto the course started on the heading-only prediction, before the track is judged (the wind not yet in it) | Fly-by at any intercept up to 160 deg with the engine's turn lead; past the fix, or too wide, it does not join and says so | the matrix (worst needle after the capture, below the table); `test_past_the_fix_it_says_so_and_goes_vectors` |
| HL-4 | A heading leg where the procedure has none, or the wrong leg flown | A `VM`/`FM` or a SID heading treated as a heading leg | Only `VI`/`VA` then `CF`, in a missed segment | `test_vm_and_fm_in_the_missed_still_give_no_guidance`; `test_a_heading_leg_not_followed_by_a_cf_stays_vectors`; `test_a_heading_leg_outside_a_missed_approach_stays_vectors` |
| HL-5 | The pilot cannot take over | NAV re-engaging on its own; an armed NAV turning the aircraft | HDG and a leg activation work as before; an armed NAV never captures a heading leg | `test_hdg_takes_over_on_the_heading_leg`; `test_armed_nav_does_not_capture_a_heading_leg` |

**The matrix's results** (the worst needle, as a fraction of TERM's 1.0 nm full scale, from the
turn onto the course to the hold; every other case reached the hold with NAV never lost and no
leg activated). KHKY: 0.10, 0.10 and 0.27 at 80 kt (calm, and 25 kt across from each side); 0.23,
0.38, 0.07 at 130 kt; 0.62, 0.77, 0.47 at 180 kt. KHSA: 0.10 and 0.10 at 80 kt calm and 25 kt
from the west; 0.22, 0.04, 0.38 at 130 kt; 0.61, 0.46, 0.76 at 180 kt. KHSA at 80 kt in 25 kt
from the east does not meet STENN's course before STENN (the test's own geometry agrees): the
engine says "HDG 010 NO INTERCEPT STENN: PAST FIX" and NAV drops. The values over 0.5, all at
180 kt, are NAV's law cutting inside the turn's arc: it banks to 25 deg while the arc is sized at
the engine's 15 deg, as on any fly-by turn of that size and speed. It is not an overshoot.
A turn onto the course that ends past the course's fix (KHSA at 130 kt, 25 kt from the east)
sequences that fix in the same cycle, so the course leg never reads FROM.

### 4.6 LVL

The control-head plan, section 5.7: "LVL is one press, always. It ignores focus, needs no
confirmation, and works from any screen that has the head."

- **LVL engages the autopilot if it is off**, and flies wings level and zero vertical speed. The
  recommendation is the GFC 500's behaviour; it is a safety cue, so decision D5.
- Lateral: `TRK` re-taken from the current track at every 2 Hz send, so the inner loop is always
  asked for "no turn", until the bank is under 3 deg; then the track is held. Vertical: `VS 0`,
  then `ALT` at the altitude where the vertical speed passes zero. `VS 0`'s limit is fixed at the
  press, never re-taken from the airplane: re-taken, it followed a climb up and never stopped it
  (SITLAP1's SITL rehearsal, 3.1's F10). At target level it is the altitude at the press. At
  attitude level, where our law flies 0 fpm and does not come back (ATTX1) and the target is the
  provider's bound (9.11), it is the altitude where our 0.2 g arrest is expected to stop:
  `|vs| x lag + vs^2 / 2a`, with the inner loop's capture lag (`laws.arrest_ft`; ATTBOUND1).
- `LVL` stays annunciated on both axes until the pilot selects another mode.
- LVL keeps the inner loop's full roll rate: the 5 deg/s roll command of 4.3 (ROLLIN1) applies
  to every other lateral mode, never to the recovery.
- LVL is the one request accepted outside the engage envelope (4.2). From an unusual attitude the
  inner loop's own attitude controller does the recovery, within its roll and pitch limits; how
  well ArduPlane recovers from 60 deg of bank in the SR22 is not measured, so SITLAP1's "LVL from a
  bank" run is the first evidence.
- **In LVL, the envelope monitor tests the trend, not the limit** (Safety and Compliance review,
  F6). Otherwise LVL engaged at 50 deg of bank would be disengaged 2 s later, mid-recovery, by the
  envelope monitor of section 9.6. Switching the monitor off in LVL would leave a recovery that
  goes the wrong way unwatched. So in LVL, bank and pitch must move toward level at no less than
  the recovery's expected rate, and reach the normal envelope within a time bound. SITLAP1's "LVL
  from a bank" run measures that bound. A recovery that diverges, or misses the bound, gets the
  hardware release of section 9.5.

### 4.7 IAS, and the throttle

`GUIDED_CHANGE_SPEED` was not probed in AFC8 or AFC8b. A bigger question sits under it:

**In every AFC8b segment ArduPlane held the throttle.** SITL drove X-Plane's throttle, and its
TECS controller traded pitch and power together (AFC8b: "SITL had the throttle at its trim (0.58)
within 1.3 s"). A GA installation has pitch and roll servos only; the pilot owns the throttle. Then
the inner loop can control height or speed with pitch, not both. VS and ALT with a fixed throttle
fly a speed that the power sets, and a VS climb at too little power slows toward the stall (section
9.7). None of AFC8b's VS or ALT numbers were taken that way, and the finding reaches further than
IAS. Four other things in this brief rest on throttle-on numbers: the capture's tau (4.4), the
mistrack windows (7.2), and D7's yardstick (section 11). The fourth is the risk of a real
installation giving ArduPlane the throttle, which the implementation refuses (3.4).

So IAS stays out of `APCAPS`, and **row THR0 probes ArduPlane as a pitch-only inner loop** with
the throttle held where a pilot would set it, before SITLAP1's numbers are taken as the design's.
If ArduPlane's TECS cannot fly pitch-only cleanly, that is a driver for decision D7 (our own inner
loop), and the ArduPlane implementation stays a bench tool.

**Design state, THR0 (AER-8617, 2026-12-22; report in maos-workspace `makerplane/briefs/thr0_pitch_only_inner_loop_spike.md`): it cannot.**
With the throttle a pass-through of the pilot's lever, TECS still computes a throttle demand. That
demand drives nothing, so the energy error it should remove never goes away, and its integrator
winds to its limit (`TEC3.I` pinned at -0.500 in SITL's log). The demand clips at idle, and while
it is clipped TECS freezes its height demand (`AP_TECS.cpp` 1295-1302 at fb773567). The pilot sees
the FMA read `VS -500` with `ALT` armed and the airplane stay level. A climb flies; **a descent
after a level hold does not start at all**. On SITL's model, stock pitch-only flew VS +500 at 78%
of the rate, VS -1,000 at 26%, VS -500 after a hold at 0%, and held 239 ft above the commanded
altitude.

- **No parameter cures it on the SR22.** `TECS_SINK_MIN 5` (FGCCI's `inner_loop.parm`) helps only
  a descent flown seconds after a climb, before the integrator has wound; after a hold it does
  nothing. `THR_MIN -100` is inert without reverse thrust. `TECS_INTEG_GAIN 0` matched the
  throttle-on numbers on SITL's model, but on X-Plane's SR22 (session `ce316327b61d`) it flew VS
  +500 at 52%, VS -1,000 at 26% and VS -500 at 24%, with a lag of 26-57 s and no descending
  capture. The integrator clamp is recomputed from the instantaneous demand (`AP_TECS.cpp`
  780-792), so a saturated proportional term still drags a zero-gain integrator to its limit, and
  the same gain scales the pitch loop's integrator (`:1077`). Either fix is a change to TECS's
  code (section 10).
- **IAS on pitch works pitch-only on both models**: `GUIDED_CHANGE_SPEED` at `TECS_SPDWEIGHT 2`
  held a 10 kt step within 0.12 m/s on the SR22. It still stays out of `APCAPS`: the mode switch is
  a parameter write in flight, it is a different TECS mode from the VS and ALT the guidance
  computer flies, and FGCSPD's protection does not exist yet (section 6).
- **As built (ILOOP5, AER-9382, fix-gateway#761).** IAS is the guidance computer's own law, not
  ArduPlane's: offered only over an inner loop that flies our pitch (`PATT`) and holds an `IAS`
  target as its bound, as X-Plane's and the bench box do. The rate is FGCSPD's energy law toward
  `IASSEL` over 10 s, with an integral for the inner loop's tracking (`speed.Hold`), and the flight-path law (3.6.4)
  flies it. `IASSEL` is held inside FGCSPD's limits less their cautions, and IAS is refused, or
  dropped to VS at the rate it last held its speed at (never more climb or descent than the
  airplane has then), whenever FGCSPD's cross-check cannot confirm the airspeed (9.7). With `ALT` armed the rate never goes away from `ALTSEL`, and a speed that rule costs is said
  ("IAS: add power", "IAS: reduce power"; AERO's option (2), the thresholds in `laws.IAS_SHORT_*`
  for Safety and Compliance); the capture is 4.4's. Through ArduPlane it stays out: `GUIDED_CHANGE_SPEED` is TECS's own law, and
  nothing here would cross-check its pitot (`doc/plugins/guidance.md`, "IAS").
- **FGCCI flies the failing case** (THR0a, fix-gateway#654): its inner-loop sequence holds `ALT`
  for 60 s and then descends at 500 fpm. The stand-in passes it. On ArduPlane SITL it is a known
  failure, reported in the CI job and not failing it, so the gate states ArduPlane's limit and a
  future inner loop has to pass it (Bill, 2026-12-22, AER-8680). If ArduPlane ever flies it, the
  job fails until the entry is removed (`tests/sitl/run.py` `KNOWN_FAILURES`).

## 5. Flight director commands

- **With the autopilot engaged**, `FDROLL` and `FDPITCH` are the inner loop's commanded attitude
  (`ILROLL`, `ILPITCH`), so the bars show what the inner loop is actually steering, roll-out and
  all. A flight director that showed our own law's opinion while the inner loop flew something
  else would disagree with the airplane.
- **With the flight director on alone** (row FGCFD), the guidance computer computes the commands
  from its own laws: bank from the lateral target as a heading error times a gain, clamped to the
  bank limit, less the bank the inner loop flies past a command; pitch from the vertical target as
  a flight path law (ATTLAW1, below), clamped to +/-15 deg. The same laws run while engaged, and
  the monitor compares them with the inner loop's commands (section 7.2): a large difference means
  one of them is wrong.
- **The pitch law** (ATTLAW1, fix-gateway#772; `laws.fd_pitch`, `doc/evidence/attlaw1/`). The
  vertical speed wanted moves toward the mode's at no more than 0.1 g, and 0.25 g in `LVL` and
  `ALT`, which stop a climb or descent, and slows over its last second (AC 25.1329-1C CHG 2 para
  64g(2)(d) and 64h(1)(a)2 ask for an acceptable acceleration limit and give no number; para
  100b(5)(b) puts a pilot's recovery at about 0.5 g at most). The pitch is a trim, plus that
  rate's flight path angle, plus 2 s of the rate the path moves at, plus 1 deg per deg of path
  error. The error is measured from the path wanted passed through a 2.5 s lag, the response an
  airplane can give, so it is what the airplane does that it was not expected to. The path flown
  is `VPATH` while an inertial source writes it, else the vertical speed's: an indicator lags
  (X-Plane's `vh_ind_fpm` by about a second), and a law closed on it alone pulls past level.
  `VPATH` is against the ground (`atan2(VS, GS)`) and the law against the air, so with a valid
  `GS` the path flown is `GS * tan(VPATH)` at the true airspeed (ATTLAW3): read raw, a 45 kt
  headwind started the trim degrees out, and `LVL` from ATTX1's dive climbed to +624 fpm. The
  trim, the angle between the pitch and the path, starts on the airplane (no step in the bars) and
  integrates on the vertical speed, the rate the pilot selected, at 0.6 deg/s per deg of an error
  clamped to 1 deg, only within 50 fpm of the mode's rate: it takes out the steady error a changing
  speed or the inner loop's own error leaves, and a large change winds it no faster than a degree's
  worth. A gate at 1 deg in place of the clamp froze a trim that started more than about 2 deg out,
  as engaged in a pull, and `LVL` climbed away (AERO, on fix-gateway#780). `LVL` asks for
  0 fpm until the climb or descent has stopped, not for the altitude at the press, which in ATTX1
  asked for a climb while the airplane still went down. Engaged on an inner loop that does not
  fly our pitch (target level on pitch), the law only runs beside it for the comparison, and its
  trim follows the airplane.
  Flown on X-Plane against ATTX1: the `LVL` recovery from -2,000 fpm peaked at +65 fpm (ATTX1
  +1,114, then -546) and lost 176 ft (146); the rate held within 1.8% on the indicator (2.6%);
  a new rate takes about 10 s to 90% (4.6 s, with a 15% overshoot).
- **The bank law leaves room for the inner loop's overshoot.** An inner loop states the fraction
  of a commanded bank it flies past it (`BANK_OVERSHOOT`), and the roll command's limit is the
  bank limit divided by one plus that. X-Plane's servos hold about 7% past (0.7 to 1.1 deg at
  15, 26.8 at 25 in ATTX1); they state a tenth. The targets still go at the full limit.
- **The flight director's state** (FGCFD, AER-8622): `FD` with the autopilot off turns it on or
  off. An engage turns it on, it stays on while the autopilot is engaged ("FD stays on while AP is
  engaged"), and after any disconnect it stays on in the modes the autopilot had, its bars from our
  own laws. The gains: the turn-rate law of 3.6.4 in bank (1 deg per deg of heading error from
  about 145 KTAS up, less below; ILOOP4); in `ALT`, the height to go over the
  capture's tau, to at most 1,000 fpm (`laws.fd_roll`, `laws.fd_pitch`, `laws.rate_to_fly`);
  engaged at attitude level, 3.6.4's `tau_h`, 5 s, to 500 fpm (ALTTAU1).
- **Stale is removed, not frozen**: `FDROLL`/`FDPITCH` keep their 1 s tol, and the guidance
  computer writes them only from fresh `IL*` keys. When the inner loop goes quiet the bars go
  (`doc/autopilot_keys.md`, "Stale is removed, not frozen").
- AC 25.1329-1C para 28a(1)(c) (page 18): "Failure of a selected FD should be clearly
  annunciated." A selected flight director whose commands go old shows the head's "no autopilot
  data" state, and `APMSG` says "FD: no command". Bars taken away for air data lost (3.6.4,
  FDAIR1) show the same state, and `APMSG` says "Air data lost".

## 6. An honest `APCAPS`

`APCAPS` is the intersection of three lists, recomputed at every write:

1. **What the guidance computer has built and enabled** (per stage, below).
2. **What the inner loop says it can fly** (`ILCAPS`): `HDG` needs `HDG`; `NAV` needs `TRK`; `ALT`,
   `VS` and `LVL` need `ALT` and `VS`; `IAS` needs `IAS` and `PATT` (4.7).
3. **What the installation feeds**: `NAV` only with a navigator on the bus; nothing at all with
   `ILCAPS` old.

| Stage | `APCAPS` |
|---|---|
| 1 (SITLAP1) | `AP,LVL,HDG,ALT,VS,DISC` |
| 2 (SITLNAV1) | adds `NAV` |
| FGCFD | adds `FD` |
| ILOOP5 | adds `IAS` over an inner loop at attitude level in pitch, with a stall speed and a second source of airspeed |
| later stage (section 12) | `APR`, `VNAV` |

`TRK` stays out while D6 defers it, and `YD` while there is no yaw axis. The head greys every other
key (the control-head plan, section 5.7: "partial is annunciated as partial"). Widening `APCAPS`
beyond the MAVLink source's `AP,NAV,DISC` is the FIX-adjacent change the backlog item names as
Bill's: it changes what the head offers against an ArduPlane.

## 7. Verification: command against state

AFC8, items 1 to 3: a heading request with param3 = 0 and an altitude request with ArduPlane's own
rate both came back `MAV_RESULT_ACCEPTED` and did almost nothing. An acknowledgement is not
evidence. So the guidance computer verifies every request in two steps, and never reads an ACK.

### 7.1 Did the inner loop take it

Within **2 s** of a request (two ArduPlane heartbeats, four 2 Hz sends):

- `ILENG` is true after an engage, and false after a disengage;
- `ILLAT` / `ILVERT` echo the target sent, to within 1 deg and 20 ft.

If not, the request is refused: the mode is not annunciated, `APMSG` says what did not take ("HDG
not taken by the inner loop"), and the state keys keep showing what the inner loop is flying. A
target that stops echoing while engaged is handled as a mistrack (7.2).

### 7.2 Is the airplane doing it

The response is checked on **the EFIS's own sensors**: `ROLL`, `PITCH`, `TRACK`, `ALT`, `VS` and
`IAS` from the bus, as the installation's AHRS and air data write them, not the inner loop's
estimates. **That makes the check independent of the inner loop only when those keys come from
another source** (Safety and Compliance review, F1). The `mavlink` plugin is a registered writer of
`ROLL`, `PITCH`, `ALT`, `IAS`, `TRACK`, `VS` and `HEAD` (`writers.yaml`; `Mav.py` writes `ROLL`
and `PITCH` from ArduPilot's `ATTITUDE`). So an installation can use the flight controller as its
AHRS, and then every monitor compares the inner loop with itself. A wrong attitude estimate would
then be a two-axis malfunction that no monitor sees and the PFD agrees with: the single-AHRS case
of AC 23.1311-1C para 8.3.2. Two rules follow:

- **`AP` and `LVL` are refused when any monitored key's writer is the inner loop's own source**,
  with "Monitor not independent" on `APMSG`. It is a check on the configuration at start and on
  each engage, against the writers the gateway has loaded, not a runtime guess. It sees the
  single-AHRS case only where the provider's own plugin writes the display's keys; a provider that
  reads the display's AHRS off the bus passes it. What a provider declares of its own attitude is
  on `ILMON` (`OWNATT`, 9.13). Bill extended this refusal on 2026-12-28 (AER-9300): at attitude
  level, outside a simulator's provider, one that does not declare `OWNATT` is refused too (9.13).
- **The monitors ignore a value written before its source's first real message.** The `mavlink`
  plugin writes a valid 0 to `ROLL` and `PITCH` on every connect (`on_loss` `writes_zero` in the
  register). Without this rule, a monitor reads a level airplane after a reconnect, until the first
  `ATTITUDE` arrives.

| Request | Expected within | Mistrack when |
|---|---|---|
| heading or track change > 5 deg | bank toward the target of at least half the bank the law commands for the change (the turn-rate law's small-error gain, 0.5 to 1 deg per deg, up to the limit; 1 deg per deg on a provider that flies the target; section 5, 3.6.4) within 5 s. Bill, 2026-12-28 (HDGMON1): half the limit was never reached on a change under about twice that, flown correctly (ATTEXIT1) | bank the wrong way for 2 s, or no bank toward it after 5 s |
| heading or track hold | within 5 deg of the target | off by more than 10 deg for 10 s |
| NAV's moving target (its intercept winding back toward the course): moved more than 2 deg, until it has stayed within 2 deg for 10 s | banked toward it, at least 3 deg | bank the wrong way for 2 s, or not banked toward it for 5 s; the hold row applies only once it is steady. HDG is unchanged (Bill, AER-8623, 2026-12-22) |
| vertical speed | within 30% or 200 fpm of the target (the larger) after 15 s | outside that for 10 s, or the wrong sign for 5 s |
| altitude hold | within 100 ft | more than 200 ft off for 5 s |
| vertical target, early (APMON1): ALT, LVL holding its altitude, and VS, `VS 0` included | the rate away from the held altitude, or from the target's rate, closing | more than 300 fpm away and grown by 100 fpm over the last 1 s, for 0.7 s; or more than 300 fpm away and not closed by 50 fpm over the last 1 s, for 3 s. Neither while the pitch has moved 0.3 deg or more against it over that second, nor before the rate away has first been under 300 fpm since the target was set (a target never reached is the rows above). Held until under 300 fpm. "ALT mistrack: diverging -786 fpm, check pitch" |
| LVL's arrest (APMON1; 4.6), from a climb or descent of 500 fpm or more at the press | 200 fpm less than the worst since the press, within 4 s of the bank coming under 30 deg, and held so for 1 s | not so reduced at 4 s, nor while the pitch is moving toward level (0.3 deg over 1 s) with the rate no longer growing 150 fpm a second, which holds it off to 7 s; judged again if an arrest grows back past the worst: "LVL mistrack: descent not reducing, check pitch", said once |
| any | the inner loop's commanded attitude within 5 deg of the FD law's (section 5; built in FGCFD) | more than 10 deg apart for 3 s |
| attitude level, per axis: the command as flown (ATTSEAM1, 9.11 item 4) | pitch or bank within 3 deg of `ILPITCH` or `ILROLL` passed through `(s+1)^-2`; the row above compares one law with itself and is not judged on that axis | more than 5 deg off for 3 s, judged against the band between the command and its `(s+1)^-2` response; replayed on ATTX1, never more than 5 deg outside it (built by ATTBOUND1, 9.11 item 4) |

The windows come from AFC8b: steady banks within 0.7 deg of the command, VS within 5% climbing and
14% descending with a scatter of about 72 fpm, altitude within 1.1 m in a hold, a 5.8 s lag. All
of those were taken with ArduPlane on the throttle, so THR0 re-measures them pitch-only. They
are proposals, tuned in SITLAP1 against the stand-in and SITL, and fixed by decision D5. A mistrack
gives `APMSG` and a CAS caution, `AP MISTRACK` (section 9.6). It does not disengage by itself: a
mistrack in turbulence is not a failure.

**Design state, THR0 (AER-8617, 2026-12-22): the windows need no change.** With the one setting
that flew on SITL's model, every VS and hold sample after 15 s was inside them in every run at a
40-50% lever. Stock pitch-only ArduPlane trips the VS window on every descent and the hold window
after one, and on the SR22 even that setting tripped the VS window on all three rates. So the
windows detect the pitch-only failure (section 4.7) as built: SITLAP1's xp3 reported it as
`VS mistrack: +4 fpm, not -200`. While ArduPlane is the pitch-only inner loop, FGCMON should
expect `AP MISTRACK` on descents, and that is the monitor working, not a nuisance trip.

**The early rows, APMON1 (fix-gateway#815, `doc/evidence/apmon1/`).** The VS and hold rows
above say a wrong law at 12 s at the earliest, and out of ALT and in LVL nothing before the release
(APMEAS1, 9.11). AC 23-17C counts the altitude lost from the pilot's recognition, which a "reliable
failure warning system" can give, so the early rows are that warning: a caution, never a disconnect,
said once on `APMSG` and raised as `AP MISTRACK`, which pyEfis's CAS window shows and sounds with
the caution tone until it is acknowledged (CAS4). They read only `ALT`, `VS` and `PITCH`, so they
judge a wrong law at either level.

- **Why a rate that grows, or does not close.** No correct hold asks for a rate away from its
  target, and a rate away that a disturbance gave it is closed again. An ALT press in a climb, a
  capture, a VS change and a recovery all close it. A wrong law grows it (-10 deg: about 250 fpm/s),
  or settles into a steady rate away (-2 deg out of ALT: 500 fpm, not growing).
- **Why the pitch gate.** On the rate alone, in MIL-F-8785C's vertical gust on ATTSIM1's model, the
  row tripped up to 3 times a minute in light turbulence and up to every 7 s in low-moderate. A
  correct law fights a gust, so its pitch moves against the rate away; a wrong law's pitch moves
  with it, or holds. With the gate, 320 min of light to low-moderate turbulence (sigma 0.77 to
  3.0 m/s; up to 0.63 g at the 99th percentile) gave no trip, and no calm-air wrong law was said
  later (`doc/evidence/apmon1/sweep.md`). A pause in place of a reset of the two holds was tried
  for turbulence and moved no time.
- **Flown on X-Plane** (runs m2 and m3): a -10 deg law planted out of ALT was said at 3.5 and 3.6 s,
  9 and 10 ft below, and pyEfis showed the `AP MISTRACK` line, the caution marker and the message.
  ALT pressed at -1,800 fpm, flaps 50% and back at 104 KIAS, throttle changes and three VS changes
  raised nothing. The first flight, m1, found that the row never judged on the gateway's
  wall-clock cycle; that is fixed, with a test on a jittered cycle.
- **A target not yet reached is not judged**: a VS the airplane cannot fly, or an ALT press still
  arresting the climb or descent, waits for the rate away to come under 300 fpm once. Before that
  the window rows judge it, as before.
- **The capture and the speed protection are not judged**, as before: the capture flies its own
  shaped rate, and FGCSPD flies its bound and says so.
- **On a coded vertical path** the row applies to the path's own rate when a mode that flies one is
  built (`APR`, `GP`; section 12). There is none yet.

| APMEAS1's case (-10 deg law), calm air | Caution at | Below the target then | Mode's existing first alert |
|---|---|---|---|
| ALT hold, 145 KTAS | 3.4 s | 16 ft | none before the release at 10.6 s |
| VS -500, 145 KTAS | 3.3 s | 18 ft | 12.2 s |
| VS -1,000, 145 KTAS | 3.2 s | 18 ft | 12.5 s |
| ALT at 95 KIAS | 3.8 s | 17 ft | none before the release at 11.3 s |
| VS -500 at 95 KIAS | 3.8 s | 17 ft | 12.6 s |
| LVL from ATTX1's hand-over | 4.0 s | 203 ft below the press | none before the release |

**What the LVL row buys, and no more.** A healthy LVL from ATTX1's hand-over keeps descending harder
for about 2 s (the pitch lags the command by 2.1 s on X-Plane's SR22, and the VSI the height by
1 s), so the row cannot speak before 4 s without tripping on a healthy recovery. A -10 deg law there
is said at 4.0 s, 203 ft below the press: from it, the loss is 368 ft at 1 s and 0.25 g, against
644 ft from the release. A law that arrests part of the descent (-2.5 or -5 deg) is not caught by it,
and is left to the bounds (9.11). LVL low is still not supported (9.12).

**In turbulence** (the reviews of fix-gateway#847; `doc/evidence/apmon1/`), the times above are calm
air's. A gust can hold the airplane up against a wrong law, and nothing on the sensors diverges until
it lets go: out of ALT the -10 deg law was said at 2.0 to 11.8 s across light to low-moderate seeds
(medians 4.2 to 8.0 s); in the two late seeds traced, within about a second of the sink starting
to grow once the gust let go. In
LVL, 69 of 72 turbulent -10 deg laws were said (63 at 4.0 s) and three released first; no healthy
LVL of 72 was said. A single 200 fpm dip no longer counts as the arrest (AERO, C1).

The moving-target row came from the X-Plane soak (FGCMON, run xp2): NAV wound its intercept track
back toward the course at about 1 deg/s, the airplane followed 9 to 11 deg behind in a steady bank
toward it and joined the line with no overshoot, and the hold row raised `AP MISTRACK` for 4.4 s.
Lagging a moving target is not a mistrack while the airplane turns after it.

### 7.3 What the verification needs

The response check needs valid attitude, track and air data. With any of them old, bad or failed,
`AP` and every mode change are refused ("No attitude: AP not available"), and an engaged autopilot
gets the `AP MISTRACK` caution with "Monitor lost: attitude". The guidance computer does not
disengage the autopilot because its own monitor lost an input: the inner loop has its own sensors
and may be flying well, and the pilot decides. **At attitude level that no longer holds**: a law
input lost means no command, and the provider lets go within 1.0 s (3.6.1).

## 8. Source selection

Before this brief two sources wrote the autopilot state keys, one at a time per installation:
X-Plane's adapter (`sim: [xplane]`) and the MAVLink adapter (`writers: [mavlink]`)
(`src/fixgw/database/writers.yaml`, the `AP*` and `FD*` lines). The guidance computer is a third.
FGCSRC (D6, Bill, 2026-12-19) retired the MAVLink adapter, so today the guidance computer is the
one live writer and X-Plane's adapter the sim writer.

- **One autopilot source per installation, enforced at start.** `fixgw.autopilot.Adapter` gains a
  claim: the first source to open takes the state keys, and any other stays off with a log line
  naming the holder ("guidance: autopilot source off: mavlink already writes the autopilot keys").
  Today the rule is only a sentence in `doc/autopilot_keys.md` ("Turn on one autopilot source at a
  time"); the claim makes a second source a start-up error, not two writers fighting on the FMA.
- **With the guidance computer on, the MAVLink plugin is the inner loop, not a source.**
  `inner_loop: true` in `connections/mavlink.yaml` turns its `IL*` implementation on (FGCSRC
  removed its AFC7 adapter, so the plugin writes no `AP*` key in any role). ArduPlane in a mode
  we did not set (the transmitter's switch, a failsafe) then reaches the pilot through the
  guidance computer: `ILENG` goes false with `ILMSG` "ArduPlane mode
  FBWA", and the guidance computer writes `APENG` false and an `AUTO` disconnect with that message.
- **With the guidance computer on, X-Plane's autopilot adapter is off**, and on the sim bench
  X-Plane's own autopilot is off too: that is AFC8b's external-controller session kind.
- **The register.** `guidance` joins `writers` for every `AP*` and `FD*` key, beside `mavlink`.
  Two live writers of one key is the debt the ARCHG3b check counts, and a compute `select` does not
  fit a whole autopilot. SITLAP1 added an exclusive-source entry in the register (`kind:
  claimed`, the claim above, named), ruled under ORG-019. FGCSRC retired AFC7's direct state
  writing (decision D6): `mavlink` left `CLAIMED_WRITERS` in `tools/check_key_writers.py`, so
  `guidance` is the only live writer again. The class and the runtime claim stay: the grant is
  closed, and the claim keeps the guidance computer and X-Plane's adapter apart.
- **Two lanes.** Only the quorum leader's guidance computer commands (section 2).

## 9. Disconnect and failsafe (Safety and Compliance reviews this section)

### 9.1 The requirement

Bill's ruling D5 (2026-10-26): "A direct disconnect of some form is a must-have." The control-head
plan, section 5.7, proposes four layers around it, drafted by Claude for Bill's review, not
Bill's requirement: a stick switch wired to the servos or the autopilot computer, never through
fix-gateway or pyEfis; a master switch or breaker that removes servo power; servos a pilot can
overpower; and servos that disengage when commands stop. The on-screen `DISC` is a convenience
only. This section shows how the design meets each layer, **before any servo moves an aircraft**.

The criteria behind the layers, for reference:

- 14 CFR 25.1329(a) requires quick disengagement controls on the control wheels; (l) says the
  autopilot "may not create a potential hazard when the flightcrew applies an override force". Part
  25 does not govern an Experimental airplane; it is the clearest statement of what a flight
  guidance system is expected to do.
- AC 25.1329-1C para 27b(3) (pages 16-17): the quick disengagement control is within reach of the
  thumb on the wheel, locatable without looking, and does not cause an unintended control input.
  Para 27b(2) (page 16): a disengagement warning, visual and aural, which "should continue until
  silenced by ... activation of the autopilot quick disengagement control". Para 30b (page 21):
  override, with or without automatic disengagement, must not leave a hazard when the force is
  released.
- AC 23.1309-1E Appendix 1, page A1-7, row "Autopilot, inability to disengage with A/P disconnect
  switch": "The pilot is assumed to overcome the servo slip clutches in both pitch and roll and
  able to maintain control of aircraft. Minor if the circuit breaker to disconnect the autopilot is
  readily available in flight."

### 9.2 Layer 1: the stick disconnect switch

- **It acts in hardware.** A momentary switch under the thumb opens the servo clutch power (or the
  servo power) through a relay that latches open, so the servos release whatever any software is
  doing: fix-gateway hung, pyEfis frozen, the inner loop wrong. Its shape is AFC6b's
  (fix-gateway#372), the bench servo item; this brief sets what it must do, not its wiring.
- **It fails toward release** (Safety and Compliance review, F9). Clutch power needs an energised
  path, so a lost coil supply, a broken wire or a lost supply all release. A mechanically latching
  relay that holds closed with no power fails the wrong way and is not acceptable. The part is
  AFC6b's choice; this is the requirement on it.
- **It is also an input to the inner loop**, so the cause reaches the pilot. With ArduPlane that is
  the RC channel APDISC1 watched (`disc_switch_channel`, `RC_CHANNELS`, active at
  `disc_switch_pwm`), and the inner loop's own disengage on it. That watch lived in the AFC7
  adapter, which FGCSRC retired; the inner loop does not read the channel yet, so until it does a
  press shows as an `AUTO` disconnect ("ArduPlane mode MANUAL"). Moving it is FGCDISC's. The disconnect alert then follows
  APDISC1 unchanged: a pilot disconnect is `PILOT`, a tone and a flashing `AP` for about five
  seconds; anything else is `AUTO` and waits for a second press of the same switch. That second
  press is exactly what AC 25.1329-1C para 27b(2)(b) names as the way to silence the warning.
- **Re-engaging after a switch press** needs the relay reset, which the next `AP` press does
  through the inner loop only after the switch is released. A switch held down keeps the servos
  released. That software path to re-close the relay is itself a mechanism of an uncommanded
  engage (row AP-9), so FGCDISC shows no software path closes it while the switch is held.

### 9.3 Layer 2: the master switch

A dedicated, labelled switch within reach that removes power from the servos and the clutch relay
together. It is the backstop for a stuck switch or relay. It is installation hardware; the build
row checks that the servo wiring offers it (row FGCDISC).

**A switch, not a pullable breaker** (Safety and Compliance review, F8). The two FAA sources
disagree here. AC 23.1309-1E Appendix 1 (page A1-7) credits a circuit breaker "readily available in
flight". AC 25.1329-1C para 27b(4), Note (page 17), says "use of circuit breakers as a means of
disengagement is not considered acceptable". A breaker is hard to find by feel in an upset, and
nothing proves it works until it is pulled, which is the "latent failure" para 27b(4)(a) asks about.
The brief follows the stricter source.

**Both disconnects get a preflight test**, which closes that latent failure. On the ground: engage,
press the stick switch, and check the release shows on the FMA (section 9.5). Engage again, throw
the master switch, and check again. FGCDISC writes that test as a procedure, and the FHA credits
this layer only with it.

### 9.4 Layer 3: servos a pilot can overpower

A slip clutch or torque limit on every servo, set so the pilot can overpower it by hand. It is a
requirement on whichever servo AFC6b chooses, and it is what the Appendix 1 row assumes. Hobby
servos fail it: they neither declutch nor slip (the control-head plan, section 5.6a). An override
must not leave a hazard when released (AC 25.1329-1C para 30b(2), page 21): the inner loop must not
wind up its integrators against a pilot holding the controls. ArduPlane's integrators are the
software form of the stored force in section 9.9. Its behaviour under a sustained override is not
measured; FGCDISC measures it on the bench servo.

### 9.5 Layer 4: release when commands stop

The release on command loss lives in **the clutch driver**: the box that powers the servo clutches,
level 2's home in AFC6b. It does not live in the inner loop. That placement is Safety and
Compliance's (review F3), and it replaces this brief's first draft, which made level 1 an
inner-loop property that ArduPlane lacks. The clutch driver watches two streams and drops clutch
power when either stops for longer than its timeout (**1 s** proposed, D5):

1. **The guidance computer's heartbeat.** It comes to the clutch driver directly, as a CAN-FIX
   message or a toggled line, carrying a sequence counter. It is sent only from a 10 Hz cycle that
   ran the laws and all three monitors of section 9.6 on fresh inputs, never from a sender thread
   of its own. At attitude level it comes from the same cycle that writes `ILPCMD` and `ILRCMD`, so
   the two cannot disagree about whether the laws ran. So it proves the monitor ran, not only that a process is alive. A dead or hung
   fix-gateway stops it, and so does a guidance computer whose inputs went stale.
2. **The inner loop's command stream.** This covers an inner loop that hangs. What the clutch
   driver watches must be something a halted CPU cannot fake: a sequence counter, a line software
   toggles, or a CAN message. It must not be the servo pulse train. On a typical flight-controller
   microcontroller, hardware timers keep producing the last pulse width with the CPU halted, so a
   hung ArduPlane could keep the servos holding with a perfectly regular pulse train (review F4).

This closes ArduPlane's gap without changing ArduPlane. In GUIDED it holds its last target with
**no timeout** (AFC8: "ALT hold, no commands for 120 s ... The targets have no timeout"), and its
GCS failsafe actions are drone actions (return home, glide, land), none of which releases the
controls. With level 1 in the clutch driver, that no longer matters for any inner loop, and it is
no longer a driver for D7 (section 11).

It also gives the envelope monitor a hardware path. On an envelope exceedance the guidance
computer sends disengage to the inner loop **and stops its heartbeat**, so the clutch drops even if
the inner loop ignores the disengage. The one monitor that trusts no command must not route its
terminal action through the part it protects against.

Two ArduPlane behaviours are **mechanisms to test, not known facts** (review F4). First, whether its
outputs keep pulsing with the CPU halted. Second, what its in-flight watchdog reset does while in
GUIDED: if it resumes GUIDED on the last target, a crash and restart looks to the servo like a gap
of a second or two and then continued flight. Killing a SITL process shows neither, so FGCDISC
tests both on the real controller.

A dead fix-gateway is covered by level 1, and a dead or halted inner loop by level 2. A running but
wrong inner loop is covered by layers 1 and 2, the pilot's hands, and section 9.6.

### 9.6 An autopilot misbehaving on a healthy link

Crew alerting section 10: "CAS cannot see an autopilot misbehaving on a healthy link." This design
sees it three ways, and is honest about what is left:

1. **The response monitor** (section 7.2) compares each request with the airplane's response on
   the EFIS's sensors: a turn the wrong way, a runaway pitch, a heading request that is echoed but
   not flown. It raises `AP MISTRACK`, a caution. Its early rows (APMON1) say a vertical
   divergence within about 4 s of a -10 deg wrong law, where the window rows take 12 s or more.
2. **The attitude comparison.** The inner loop's own attitude (ArduPlane's `ATTITUDE` message) is
   compared with the EFIS's `ROLL` and `PITCH`. AFC8b measured agreement under 1 deg. A difference
   over 5 deg for 2 s means one of the two attitude sources is wrong, and the inner loop is
   steering on its own: a CAS warning, `AP MISCOMPARE`. AC 23.1311-1C para 8.3.2 asks that a
   single AHRS driving both the PFD and the autopilot be mitigated with a comparator. Here the two
   have separate sensors, and this comparison is what makes that separation useful. **That is
   true only while the separation is real**: section 7.2 refuses `AP` when the flight controller
   is also the EFIS's AHRS, because this comparison would then compare `ATTITUDE` with itself and
   could never trip (review F1).
3. **The envelope monitor**, which does not trust the command at all: a bank over the limit plus
   10 deg, or a pitch outside +/-20 deg, for 2 s while engaged. This catches a guidance computer
   that is itself wrong, which the response monitor cannot, because it checks against the same
   command. It sends disengage, stops the heartbeat so the clutch drops in hardware (section 9.5),
   and gives a warning, "AP LIMIT". In LVL it tests the trend toward level instead (section 4.6).

All three run in the same gateway as the guidance computer, so a gateway hang takes them with it
(FHA assumption A6, common cause). That case is the link-lost warning crew alerting already has
(`AP LINK LOST`), plus the heartbeat stopping at the clutch driver. An inner loop that ignores a
disengage is stopped by the heartbeat, the stick switch and the master switch, all of which act in
hardware. The CAS entries are new catalogue lines for crew alerting's owner, with their levels for
Bill (D5). The warnings carry "hands on the controls", which rests on layer 1 existing.

### 9.7 Speed

14 CFR 25.1329(h) asks for "a means ... to avoid excursions beyond an acceptable margin from the
speed range of the normal flight envelope", and AC 25.1329-1C para 57a (page 41) says why:
"reliance on flightcrew attentiveness to airspeed indications alone during FGS operation is not
adequate". With the pilot on the throttle (section 4.7), a VS climb at low power slows toward the
stall, and a VS descent at cruise power can pass the never-exceed speed. ALT and LVL hold an
altitude, so with too little power, or none, they pitch up as the speed decays (Bill, 2026-12-20).
Row FGCSPD adds an under- and over-speed protection to VS, ALT capture, IAS, ALT and LVL: a minimum and maximum speed from the
airframe's limits (the V-speeds the configurator already sets), an `APMSG` and caution as the
margin closes, and a reversion to a pitch that holds the limit speed. On the sim bench the
xplane-bench guards cover it meanwhile. No servo flies an aircraft without it.

**It never acts on `IAS` alone** (review F7). With a blocked pitot and a clear static (FHA ADS-1's
family), indicated airspeed rises with altitude in a climb. An over-speed protection on `IAS` would
then pitch **up** toward a real stall, and an under-speed one would do nothing. So FGCSPD
cross-checks `IAS` against GPS groundspeed corrected for the wind (`WINDSPD`), or against `AOA`
where one is fitted. When they disagree, it annunciates and never commands pitch. Per FHA
assumption A3, the protection is supplementary to an independent stall warning, never the only one.

**As built (FGCSPD, AER-8762, fix-gateway#623; `doc/plugins/guidance.md`, "Speed protection").**
The numbers are Bill's, accepted as proposed on the AER-8762 card (2026-12-23): k 1.3 shared with NAV's
floor, Vne less 10 kt, the three cautions and the 15 kt miscompare. Each is a setting.

- **The limits.** The minimum is k x Vs x sqrt(n), n = 1/cos(bank), with the stall speed and k
  that NAV's bank floor gates on (4.5), one setting each (`stall_vs_kias`, `stall_k`, 1.3), so the
  two agree on how near the stall the airplane is. The stall speed is the larger of
  `stall_vs_kias` and the profile's `IAS` `Vs` and `Vs0`; the maximum is the profile's `Vne` less
  10 kt. A side with no speed is off and the log says which and why. A shipped default never sets
  a limit: a value the package's own init file gives is ignored (STALLPROF1, AER-8909). `AP MIN SPEED` and `AP MAX SPEED`, cautions, show within 5 kt of a limit.
- **The action.** Every cycle the vertical target is bounded by the vertical speed that takes the
  speed to the limit in 10 s on pitch at today's power: total energy at fixed power moves slowly
  beside what pitch trades, so the rate is today's plus V / g times the speed's rate now less the
  rate wanted (`laws.speed_rate`). The ceiling may be a descent: at idle, VS, the capture, ALT and
  LVL give up altitude to hold the minimum speed, and the mode's own target returns as the power
  allows (ALT climbs back to the altitude it held). The floor is never a climb: the over-speed
  protection slows a descent, at most to level, and in ALT and LVL holding it is the caution only.
  The mode shown does not change; `APMSG` says "Min speed: holding 78 kt", and the vertical
  mistrack is not judged while a bound is flown. Drag grows with speed, which the energy balance
  leaves out, so a one-sided integral of the error (at most 500 fpm) takes out the knot or two the
  law alone sat low on SITL.
- **The inner loop must out-sink the airframe at idle** at the minimum speed, or it cannot hold
  it: ArduPlane's default `TECS_SINK_MAX` (5 m/s) capped SITL's glide at 900 fpm against 1,500
  asked, and the speed fell 6 kt under the minimum. FGCCI's parameters now set 10 m/s; the X-Plane
  bench and FGCDISC's controller need the same check. **The inner loop's pitch response sets the
  dip at a power cut.** SITL's plane slows at 0.2 g at idle and ArduPlane takes about 3 s to pitch
  down, so the speed dips to 25-26 kt from a 42 kt cruise, whatever the minimum; one run in six
  on SITL reached the model's stall. The band is entered on the speed 2 s ahead and a new bound is
  sent the cycle it starts, to give the inner loop what time there is
  (`doc/evidence/aer-8762-fgcspd/`). **SITL's plane does not recover coupled.** Nose on ArduPlane's
  -20 deg pitch limit it glides at 28 kt and 970 fpm; its 36 kt glide takes about -37 deg. The
  recovery FGCSPD recorded came after the envelope monitor (20 deg for 2 s, 9.6) disconnected the
  autopilot and ArduPlane's own mode dived; in the runs where the pitch stays inside the envelope
  the autopilot holds 28 kt and ArduPlane's altitude target falls behind the VS ramp
  (`doc/evidence/aer-9089-alt-idle/`). A real airframe at an L/D of 10 slows at about 0.1 g and
  glides at a few degrees nose down; the X-Plane SR22 is where that dip should be measured. IAS (ILOOP5, 4.7) holds `IASSEL`
  inside the same limits, less the 5 kt cautions, and flies only while the cross-check below
  confirms the airspeed. What the cross-check cannot see is lost as real speed under IAS, where
  under VS it leaves the speed alone: an error up to the miscompare's 15 kt (15% against AOA),
  and, without AOA, a drift of 0.1 kt/s or less, which never latches (Safety and Compliance,
  C2 on fix-gateway#856). The independent stall warning (FHA A3) and the pilot are the layers
  behind it; the 15 deg pitch limit is not one.
- **The cross-check.** The ground source is `TAS` against the ground vector less a reference wind,
  not the live wind: `WINDSPD` comes from the wind triangle, which is computed from `TAS`, so the
  live wind absorbs a pitot's error and the check would always agree. The reference follows the
  triangle's wind at no more than 0.1 kt/s, slow beside a blocked pitot (about 30 kt per 300 ft of
  climb at 100 kt) and fast enough for a wind that changes with altitude. It is held while the
  sources are apart or in miscompare (TASGAIN1). The `AOA` source, where
  `AOA`'s `0g` and `Stall` are set, is the airspeed lift implies: Vs x sqrt(n / r), r the AOA's
  fraction of the way from zero lift to the stall. More than 15 kt (15% for AOA) apart for 2 s is
  `AP SPD MISCOMPARE`, a caution, and the protection does nothing until they agree for 10 s. With
  no second source it does nothing too, and says so.
- **Every source must say the speed is at the limit.** A pitot reading low in a descent passes
  the minimum's 5 kt band within about 30 ft, long before the miscompare's 15 kt. So the caution
  and the bounds start only when the highest estimate is near the minimum, or the lowest near the
  maximum. The cost is a real under-speed caught late by the second source's error, at most 15 kt.
- **What it cannot see:** a pitot already wrong before the reference wind was first learned, and
  an error that grows slower than 0.1 kt/s. AOA shares neither blind spot.
- **The held reference wind is a trade (TASGAIN1, Safety and Compliance on fix-gateway#845).**
  Before it was held, the reference kept following the triangle's wind through a miscompare. It
  therefore walked onto a pitot error that was not getting worse. With a pitot a constant 40 kt
  low in VS 0 at 6,000 ft, the miscompare cleared at 270 s. The minimum-speed ceiling then flew
  -350 fpm for the rest of the 15 min, about 3,570 ft lost, still engaged, while the pilot's ASI
  read the same 78 kt and agreed with "Speed low". Held, the reference keeps the miscompare
  latched and the altitude stays within 50 ft (`test_speed.py`,
  `test_a_constant_pitot_error_stays_caught`). The cost is a real wind shear of more than 15 kt
  along the track during a miscompare, or one that starts one. That keeps the protection off and
  annunciated, "Speed protection off: airspeed miscompare", until the pitot and the ground agree
  against the held wind again, possibly for the rest of the flight. That is the fail-safe side: the
  protection is supplementary to the stall warning (FHA A3) and never a lockout. The flight-path
  law's gain error in that state is the shear over TAS, 20% for 20 kt at 100 kt. Not built: AOA
  agreeing with the pitot for 10 s, a wind-free check, could re-seed the reference.
- **The flight-path law's gain (TASGAIN1).** At attitude level the law (3.6.4) turns a rate into a
  flight path with `TAS`. While the cross-check reads miscompare, it takes the TAS the ground vector
  implies with the reference wind instead (`speed.Speed.law_tas`). With no ground vector it takes
  the last `TAS` no second source was apart from. Measured on the blocked-pitot descent (85 KTAS,
  -1,000 fpm, power held): on the pitot's own TAS, which fell to 0, the law flew -2,575 fpm and the
  rate bound released "Rate far from target". On the ground's TAS it flew -1,004 to -1,032 fpm,
  and on the held TAS -1,000 to -1,011 fpm (2 s samples). The steady rate barely depends on the
  gain, because the law compares a path angle wanted with one measured at the same TAS. The
  pitot's 0 failed by saturating that angle. The ground's TAS is the default because it follows the airplane: here 85 to 133 KTAS,
  against a held 81 kt that leaves the loop gain 64% high. The reference wind still follows the
  triangle's at 0.1 kt/s, so the ground's TAS drifts by at most that rate. Until the miscompare
  latches, 2 s after the sources first read 15 kt apart, the law takes the pitot's TAS.
- `APSPD` carries the verdict (0 normal or off, 1 low, 2 high, 3 not trusted) for the three CAS
  lines, as FGCMON's verdicts do: one new key, against the row's "no new FIX key", with its 9.1
  block. It refuses no mode and disengages nothing.

### 9.8 The engaged state comes from clutch power

Only the stick switch tells the software it released (the RC channel APDISC1 watches). Four other
releases would not (review F2):

- the master switch;
- a level-2 release in the clutch driver;
- a relay that drops out;
- a clutch that loses power through a wiring fault.

In each case the servos are free while ArduPlane is still in GUIDED, `ILENG` is true and the FMA
shows `AP` engaged, and the airplane wanders with no disconnect warning. That is AC 23.1309-1E
Appendix 1's "Major, without warning" cell, and AC 25.1329-1C para 27b(2)(a) (page 16) requires a
warning on any disengagement.

So **the engaged state is measured, not believed.** A current or voltage sense on the clutch supply
is reported to the bus. `APENG` is true only while that sense shows clutch power and `ILENG` is
true. Any disagreement between the sense and `ILENG` is an `AUTO` disconnect, with the cause on
`APMSG` ("Clutch power lost"). Until a clutch exists (SITL and simulators), there is no sense, and
`connections/guidance.yaml` says the installation is simulator-only.

### 9.9 Out of trim at a release

The design has pitch and roll servos, no pitch trim servo and no out-of-trim sensing, and the pilot
owns the throttle. So every power change while coupled is held by the pitch servo as a standing
force. Level 1, level 2 and the envelope monitor are all **automatic** releases, and the 1 s
timeout makes a nuisance release (a gateway stall, a restart in flight) a design case, not a rare
fault. Each one releases whatever force the servo was holding, with no warning beforehand (review
F5).

AC 25.1329-1C covers this directly. Para 27b(1)(a) to (c) (page 15) asks that a release in normal
conditions give no more than a minor transient, and that the crew be made aware of "continued
out-of-trim" that could give a significant one. Para 45d (page 28), "bark before bite", asks for an
alert for "significantly out-of-trim conditions". Para 30b(1)(c) (page 21) says nothing may build
up against a sustained override.

Three answers are open, and the brief recommends the second:

- **(a) A pitch trim servo with auto-trim.** It removes the standing force, but brings its own
  runaway hazard and a new FHA row.
- **(b) Out-of-trim sensing.** Servo current, or strain on the servo link, drives a caution,
  `AP TRIM`, so the pilot trims by hand before a release can bite. **Recommended for the first
  slice**: it uses the same servo-side sensing as section 9.8, needs no new actuator, and answers
  para 45d as written.
- **(c) A first slice that states the transient is unbounded,** carried as an FHA residual and a
  flight-test item.

The choice is Bill's (decision D8). Whichever is chosen, FGCDISC measures the stick-force step at a
release after a held power change.

**Ruled: (b).** Bill, 2026-12-25, flying the Beelink bench: "Yes we need an AP TRIM caution"
(fix-gateway#718, APTRIM1). That day the X-Plane SR22 on ArduPlane held 53% of its elevator
travel nose down for 27 minutes against a trim near full nose up, and nothing told the pilot.
The autopilot let go at a gateway restart, and the nose went from level to 27 deg up in 0.7 s
and to 77 deg in 4 s. Built (`doc/plugins/guidance.md`, "Out-of-trim sensing"):

- The inner loop reports the pitch effort it is holding, `ILPEFF` (section 3.3): percent of its
  pitch servo's travel from trim, nose up positive. ArduPlane's elevator output on the bench;
  servo current or link strain on an aircraft, the sensing of section 9.8, scaled the same way.
- The guidance computer writes the verdict, `APTRIM`: 1 trim nose up, 2 trim nose down. CAS
  raises `AP TRIM` with `TRIM NOSE UP` or `TRIM NOSE DOWN`, a caution (para 45d(2): "normally
  a caution or warning"; Garmin's G1000 elevator mistrim is a caution, 190-00595-00 Rev. A,
  page 323, and names the way the servo pushes, which is the way to trim).
- Steady, not a gust or a turn: the effort filtered over 3 s, past 5% for 10 s of level flight
  (wings within 10 deg). In a turn the verdict is frozen and the hold pauses, so turbulence's bank
  excursions do not keep it down. For 10 s after an engage the hold waits: the inner loop is
  capturing.
- The pilot may have no other trim cue (a simulator yoke has no feel), so it is enough to trim by:
  once up it follows the effort on a 0.5 s filter and clears after 1 s inside 2.5%, with no CAS
  hold, so a gust does not read as trimmed and a brisk trim run turns it round rather than putting
  it out.
- Lost data is not trimmed: with the effort invalid while engaged, a caution showing stays.
- It refuses nothing and never holds a disconnect: para 45d(4) prefers the autopilot to stay
  engaged out of trim, and the pilot is told, not locked out.
- The limits are design choices: para 45d(2) asks for thresholds that are not a nuisance, and no
  source gives a number. Measured against Safety and Compliance's line, set before the flights: 4
  s hands off, at most 5 deg and 0.25 g (AC 25.1329-1C: 1 s to recognize, 3 s to react in cruise).
  On X-Plane's SR22 a release hands off pitched the nose up 4.2 deg in 4 s at 4%, 7.5 at 8% and
  24.0 at 20%, about 1 deg per point (APTRIM1 xp3, xp4), so 5%; Bill chose it on the card of
  2026-12-27. On that flight's replay it rises 33 s after the engage, 27 minutes before the
  release. FGCDISC sets them again on the real servo.
- Residual (Safety and Compliance review, fix-gateway#740): a release within about 11 to 20 s of a
  power or trim change (the 3 s filter and the 10 s hold, longer for a change near the limit), or
  within about 20 s of an engage (the 10 s settle first); a standing effort below the 5% limit,
  never announced (a release just under it is about 5 deg nose up at 4 s on the SR22); a change
  made during a sustained turn, announced only after the rollout; and an inner loop that cannot
  sense its effort (no elevator output: elevon, V-tail), which has no AP TRIM, logged only. AP-10
  credits AP TRIM only where the effort is sensed. Automatic trim stays out (CAP-506).

### 9.10 The bench gate before any servo moves an aircraft

Row FGCDISC demonstrates, on the bench servo AFC6b provides and with ArduPlane (or its replacement)
driving it:

- the stick switch releases the servo with fix-gateway stopped, with pyEfis frozen, and with the
  inner loop's CPU halted, which is a debugger halt or a firmware fault injection, never a killed
  process (section 9.5);
- the master switch releases it, and no software path re-closes the relay while the stick switch
  is held (section 9.2);
- the servo is overpowered by hand at every position, and nothing jumps when the hand lets go;
- stopping the guidance computer's heartbeat releases the servo within the level-1 timeout, and
  halting the inner loop's CPU releases it within the level-2 timeout;
- what ArduPlane does after a watchdog reset while in GUIDED is recorded (section 9.5);
- **for each of the five releases** (stick switch, master switch, level 1, level 2, a dropped
  relay), the FMA shows the disconnect with the right `APDISC` cause, from the clutch-power sense
  (section 9.8), not only that the servo releases;
- the stick-force step at a release after a held power change is measured (section 9.9);
- the preflight test of section 9.3 is written as a procedure and run.

Until that row is done, the guidance computer drives SITL and simulators only, and its
`connections/guidance.yaml` says so in its header.

### 9.11 What moves at the attitude level, and what replaces it (ATTSEAM1)

**The property that moves.** At target level, a provider sent `VS -500 6000` does not descend
through 6,000 ft, and one sent `HDG 090 25` turns the short way to 090, even if the guidance
computer goes wrong afterward: the limit rides in the target, and the provider's own law honours
it (4.4). At attitude level the provider flies the pitch and bank it is sent. A wrong law, a frozen
input or a stuck value is followed through `ALTSEL`, or into a wrong-way turn, until something else
acts. Two more checks go with it:

- **Section 7.2's FD-law row is empty.** It compared the inner loop's commanded attitude with the
  FD law's, so that one of two laws being wrong would show. At attitude level they are the same.
- **The bars no longer cross-check the autopilot.** A wrong law moves both together (AP-5).

**What replaces it**, in four parts. None is a law in the provider. Items 1 and 2 are
**requirements on every attitude-level provider, firmware included** (ILOOP6), each declared
on `ILMON` as `BOUNDS` and `LIMITS` (9.13); for the
gateway-hosted ones they are written once, in `fixgw.inner_loop.Bounds`, which
`InnerLoop._bounded` runs for X-Plane's provider and the stand-ins (**built by ATTBOUND1**; a test
for each bound and limit in `tests/test_inner_loop_bounds.py`, end to end in
`tests/plugins/guidance/test_bounds.py`). They protect against a wrong law, not a wrong target: a
guidance computer that sends a wrong limit defeats them, as it did at target level. Each applies
only on an axis the provider flies at attitude level. **Our core's box (ILOOP2, `fixgw.ilbox`)
runs them since ILBOUND1** (AER-9634): every command goes through the same `Bounds` on the box's
own read of X-Plane, before the C core's own limits, so item 2's per-target bank clip and
vertical-speed limit hold, and the core keeps its fixed 60 deg clamp behind them. The core's pitch
slew gained item 2's lead step (`pitch_step`, 1.5 deg; not in a recovery, nor after one or the
AOA limit until caught up). Before ILOOP6 the bounds move into the core itself. What the
conformance suite still measures short: see 9.13's table.

1. **Bounds, from the targets the provider is still sent** (3.6.3). All numbers are proposals for
   D5, and each trip lets go of both axes, which the guidance computer shows as an `AUTO`
   disconnect with the reason on `APMSG`.
   - *Altitude.* More than **100 ft past a `VS` limit** in the direction of its rate, **or 200 ft
     from an `ALT` target or a `VS 0`'s limit** (the hold row's mistrack, 7.2), still moving away
     at more than 50 fpm: "Past selected altitude". `VS 0` holds its limit as `ALT` holds its
     altitude, so it takes `ALT`'s band. LVL's `VS 0` limit at attitude level is where our arrest
     is expected to stop (4.6), and the airplanes differ from that estimate by more than 100 ft:
     from ATTX1's hand-over, ATTSIM1's SR22 stopped 70 ft past it and ATTLAW1's stand-in 13 ft
     short. A wrong law that keeps LVL descending is released 200 ft past it. **The bound judges a
     vertical target from 3 s after it changes, plus the time to stop the rate the airplane had
     then at 0.1 g**: when FGCSPD hands `ALT` back after a glide at idle, the airplane is far below
     it and still descending, and the law needs that long to turn it round (a test flies it).
   - *Rate.* The vertical speed more than 1,000 fpm from what the held `VS` target asks for 10 s:
     "Rate far from target". What it asks is its rate, or less within reach of its limit
     (`|limit - h| / 5 s`, `doc/own_inner_loop.md` step 1), so levelling at the limit is not a
     rate error. It closes the case of a `VS` toward a distant `ALTSEL`. **The 10 s is paused, not
     reset, while the error closes at 100 fpm/s (0.05 g) or faster**, and resets only once the
     rate is back inside 1,000 fpm (reset while closing, a rate swinging at 0.1 g around -2,500 fpm
     against VS -500 closed for part of each swing and was never released; paused, it is released
     after 14.3 s: Safety and Compliance on AER-9203), and what the target asks is no more
     than the pitch limits can fly at the provider's TAS. Once ATTLAW2 lifted `rate_to_fly`'s 1,000
     fpm cap, VS 0 to 4,000 at 110 KTAS (21 s at the law's 0.1 g, about 2,950 fpm at +15 deg) was
     released after 10 s while the law flew it correctly. Timing from the target's change instead
     (Safety's C2 candidate) fixed that but released a wrong law in LVL 2.6 s later and 120 ft
     deeper, so a rate that stays off or goes further off is timed from its first second.
   - *Lateral.* Banked more than 5 deg away from the held `HDG` or `TRK` target for 5 s, with the
     error from it grown by more than 10 deg over those 5 s: "Turning away from target". The
     heading judges `HDG` and the track `TRK`, both against the target as it is now, so a target
     that moves is not a turn away. 7.2's wrong-way row is a caution at 2 s; this is the release
     behind it. A bug turned the other way mid-turn leaves the airplane banked away while it rolls
     through (4 s at 5 deg/s from 25 deg), with the heading still moving away by under 10 deg: a
     test holds that case.
   - *Bank.* A command is clipped to `min(|cmd|, limit + 3 deg)`, continuous at the limit (ATTX1
     flew 1.7 deg past a 25 deg limit; XPB-034). **LVL's target carries the mode's normal bank
     limit, not 60 deg** as this section said before ATTBOUND1 (`computer.py` `_lateral`), so that
     clip holds in LVL too. A provider cannot see the mode, so "never steeper" is keyed on its own
     state instead: **banked past the target's limit, or in the state-keyed recovery of item 2, a
     command of the other sign is held within 3 deg of level.** A real recovery only reduces the
     bank, so it is never clipped. A bank command that grows moves no faster than 10 deg/s, twice
     ROLLIN1's 5 deg/s; one that falls is not slowed. The pitch half of LVL's rule, "a pitch
     command away from the normal range", needs no rule of its own: item 2's pitch limits already
     hold every command inside that range.
   - *Speed bounds.* While FGCSPD flies a bound (9.7), the vertical target the guidance computer
     sends carries the bounded rate and the far end of `ALT_RANGE` as its limit (FGCSPD's
     `_protect`, built before ATTBOUND1), so the altitude and rate bounds do not release an
     airplane that is giving up height to hold its minimum speed (AERO). The speed bound's own
     annunciation ("Min speed: holding 78 kt") stands for it. On ATTSIM1, with the throttle cut
     to idle in ALT, the airplane settles at the minimum speed and glides with no disconnect and
     no bound tripped (`test_alt_at_idle_on_attsim1_settles_at_the_minimum_speed_with_no_disconnect`).
     The model's idle is a windmilling prop's negative thrust, fitted to the SR22 POH's 8.8:1 best
     glide; the line from idle to the recordings' throttle is an assumption, since they never moved
     it. Holding 78 kt then takes about 1,100 fpm. **That exposed a defect in `laws.rate_to_fly`**,
     found by AERO (AER-9204): it capped a `VS` target's rate at ALT's 1,000 fpm hold limit however
     far away the limit was, so the law flew 1,000 fpm, the speed bled to 65 kt (1.1 Vs) and nothing
     tripped. The bound is now `|a - h| / tau` uncapped, the form ATTLAW2 (#801) also builds. The
     test's IAS is the model's TAS (`SpeedFlight` writes IAS = TAS at "sea level"): 78 kt there is
     about 69.5 KIAS in the model's own 8,000 ft terms, so the test is not a stall-margin
     measurement.
   - *Air data.* The bounds use the provider's own altitude and vertical speed (X-Plane's: the
     pilot's altimeter and VSI, `altitude_ft_pilot` and `vvi_fpm_pilot`, on its own subscription),
     with its own air-data check, **the same check the guidance computer runs beside it**
     (`monitor.AirData`, ATTLAW2): the provider's VS against a vertical speed no air pressure moves
     (X-Plane's inertial `local_vy`; a stand-in's model rate), the two changes over 5 to 15 s
     disagreeing by more than 300 fpm for 1 s being "Air data lost". It replaced the first build's
     pitch-against-VS form, which ATTLAW2's tests showed trips as the angle of attack changes (a
     nose-high LVL as the speed built, released 8 s in) and which S&C and AERO had already
     rejected for the guidance computer's check on #801. A frozen static port flagged valid would
     otherwise freeze the bound with the law; ATTSIM1 flies that case to the release. The GPS vertical
     cross-check (`doc/own_inner_loop.md` section 4) is for a provider with a GPS of its own, so
     none of the gateway-hosted ones has it. How independent that altitude is of the bus `ALT`
     differs: X-Plane's is the same program's; ArduPlane's is its own barometer, through the
     offset of 3.1; our core's is its own air data on an aircraft, X-Plane's on the bench. On an
     airplane with one static system none of them is independent of the port, and only the
     response check sees a frozen one.
2. **Limits that trust no command**: pitch -10 to +15 deg; 0.2 g of vertical acceleration, which
   is `0.2 / cos(phi)` of load factor about the turn's `1/cos(phi)` (0.22 g at 25 deg of bank, 0.28
   at 45), up to the 60 deg bank where `q_turn` goes to 0; and in the state-keyed recovery
   (`doc/own_inner_loop.md` section 4: pitch outside -10 to +15 deg or bank over 45 deg, until
   both are inside -8 to +13 and 40 deg for 2 s), +0.5 / -0.3 g about 1 g wings-level, with no pull
   past 1 g while the bank is over 30 deg, so the guidance computer's unload at a steep bank is
   not fought. As built, each is a pitch rate on the command, `q = dn g / TAS` (the Euler rate,
   so it bounds the vertical acceleration `h'' = V theta'`, in the same unit as the guidance
   computer's `ARREST_ACCEL_G` at any bank; about 1.5 deg/s at 0.2 g and 145 KTAS), so a step in
   the command is slewed, a wrong command moves the airplane no faster than a normal manoeuvre,
   and the monitors have time. **The command may lead the slew by 1.5 deg**: the law's own lead
   steps its command about 1 deg when a rate change starts, and ATTLAW2's anti-windup read a pure
   slew's lag as a clip. **The recovery's rates are held past its exit until the command has
   caught up**, as the guidance computer holds its own recovery slew: dropping to 0.2 g mid-slew
   clipped the law, and its anti-windup stepped the command 2.7 deg at a time. Both keep 3.6.4's
   rule that the provider's limits enclose the law's shaping. From an attitude outside the limits
   the command starts at the attitude and moves toward them at the recovery's rate, never held
   at the limit on the way. X-Plane's provider applies the same
   limits to what it writes.

   **A vertical-speed limit beside the pitch limits** (VSLIM1, fix-gateway#813). The pitch limits
   alone let the rate grow with the speed: -10 deg is about 2,550 fpm at 145 KTAS and 4,400 at
   250. Bill, 2026-12-28: the guidance layer "should never be able to send a command like a 6,000
   ft/min descent", with 2,500 fpm down and 4,000 up as the defaults (the climb for jets), and
   the limit "in both places as a second layer of safety", because a limit in the guidance
   computer alone does not cover a bug in the same computer. So there are two layers, from one
   pair of values. **Where the pair comes from** (VSLIM2b): the aircraft profile's
   `ap_max_descent_fpm` and `ap_max_climb_fpm`, positive magnitudes that makerplane-data's
   config-pull writes into `preferences.yaml.custom` (VSLIM2), read once at startup by
   `inner_loop.resolve_vs_limits` as `(-ap_max_descent_fpm, ap_max_climb_fpm)`. Each one unset,
   not a number, or outside 2,000 to 2,500 (down; below 2,000 the limit would cap FGCSPD's idle
   underspeed descent, Safety and Compliance on AER-9308) or 500 to 4,000 (up) is the default above,
   `fixgw.inner_loop.VS_LIMITS`, with a warning, so no file can widen a limit past it. The
   guidance computer and each enabled gateway-hosted provider log the pair in effect and where
   each came from ("guidance: VS limits 2,200 fpm down (profile), 4,000 fpm up (default)"). A
   connection file cannot set them. The ILOOP box, a process of its own over netfix, loads no
   preferences and keeps the defaults; the guidance computer's narrower pair still holds what
   it is sent:
   - *The guidance computer* holds what it selects and sends inside them: `VSSEL` written back at
     the limit and said (4.4), a VS engage at the limit, and every vertical target, the speed
     protection's bound included (`computer.py` `_limit_target`; FGCSPD asks for at most 2,000
     fpm, so with the defaults it is never held).
   - *Every gateway-hosted provider* refuses a `VS` target past them, at either level, as it
     refuses a line that does not parse (`InnerLoop._on_request`, said on `ILMSG`).
   - *At attitude level, the provider's own rate* (`Bounds._pitch`): the pitch command is held
     within the pitch that flies the limits **plus 250 fpm** at the angle of attack the airplane
     has now (its pitch less its path, from its own TAS and its inertial rate `geo`, else its
     VSI: a VSI lags, and a lagged rate reads the path high as the nose goes down). The margin
     leaves the guidance computer's own law flying a selection at the limit unclipped (its
     overshoot at 2,500 fpm was 75 fpm on ATTSIM1's SR22). **A clip, never a release**, inside
     the pitch limits: the slews still move the command, so it pulls no faster than the band or
     the recovery's rates, and not at all past 30 deg of bank in a recovery. A dive pressed into
     LVL is pulled toward the limit, never let go: from -4,500 fpm at -15 deg on ATTSIM1 it
     recovers as it did before, losing the same 265 ft. A clip of a command pushing the nose
     further down is said on `ILMSG` ("Command clipped: descent rate"); one already raising it,
     a recovery slower than the limit, is only logged. **The clip limits the altitude's rate, not
     the air path's angle** (AERO on AER-9280): in vertical air the angle-of-attack estimate is off
     by the air's movement, but the clip flies that estimate plus the limit's path, so the inertial
     rate it holds is the limit whatever the air does. **The descent limit yields while the TAS is
     more than 1 kt below the highest it has been since the clip began**: a wrong law's dive gains
     speed, while a sink the nose did not make (a downdraft, flown at FGCSPD's minimum speed) must
     not be met by a pull that bleeds the speed further. The first build keyed the yield on 1 kt
     in 2 s, a rate of 0.5 kt/s, and a slower steady bleed never tripped it: in a 2,000 fpm
     downdraft at 95 KTAS the clip held -2,755 fpm and the speed fell to 67 kt (Safety and
     Compliance on AER-9279, AERO on AER-9280, both by sim). Keyed on the speed at the clip's start,
     the same sim holds within 1.7 kt of 95 kt in downdrafts of 2,000 to 3,500 fpm. The episode
     ends once the command has been back above the limit for 2 s, and a clip that resumes after a
     yield inside it is logged, not said (said 9 to 27 times in 2 minutes before). The climb limit
     needs no yield: it lowers the nose.
   - *Measured* (`tests/plugins/guidance/test_bounds.py`): the pitch law replaced by one asking
     -10 deg in VS -500 toward a distant `ALTSEL`, at 250 KTAS on the stand-in and 190 on ATTSIM1,
     peaks at 2,750 and 2,766 fpm, **inside the item's stated margin of 300 fpm past the limit**,
     and the rate bound lets go as before; on `dev` the stand-in reached 4,446 fpm. ALT at idle
     on ATTSIM1 and the healthy LVL from ATTX1's hand-over are not clipped. **In X-Plane**
     (`doc/evidence/vslim1/`, s6), `VSSEL` -2,500 flew -2,463 to -2,536 fpm, and -6,000 entered was
     held at -2,500 on the bus, said, and flown at -2,471 to -2,535, with no clip and no release.
   - *Not covered.* **No rate-bound release for a wrong law under a selection of about -1,750 to
     -2,500 fpm** (Safety and Compliance on AER-9279): it is clipped near -2,750, under 1,000 fpm
     from the selection, so the rate bound never trips, and the airplane flies up to about 1,000
     fpm deeper than selected until the altitude bound or the pilot acts; the clip is said on
     `ILMSG`. The 250 fpm margin is measured on two models; VSLIM2 re-measures it with the
     profile's limits, at the airframe's top descent TAS. A frozen inertial reference reads the path as level, and the limit then lets
     the pitch down to the pitch limits only; the air-data check is what sees that. A real
     emergency descent flown by hand is not limited: nothing is engaged. One flown on the
     autopilot is, by design, at 2,500 fpm; the pilot disconnects for more. **A capture from the
     limit fails on X-Plane's SR22** (BACKLOG CAPRATE1): it passed `ALTSEL` by 125 ft against 4.4's
     50 ft budget and the rate bound released it, on `dev` as on this branch. VSLIM1 leaves that
     rate selectable (`dev` took 30,000 fpm); it did not make the capture worse. Safety and
     Compliance's condition for the flight-test plan: before an attitude-level provider flies an
     aircraft, CAPRATE1 has landed or selections are held to the highest rate shown to capture
     within 50 ft. **Clips:** each is logged; a command outside a limit (bank, pitch) is
   also said on `ILMSG`. A rate clip is only logged: until ATTLAW2 moves the guidance computer's
   own shaping inside these limits (3.6.4), a normal arrest can touch them. **The guidance
   computer's arrest in ALT and LVL moved from 0.25 g to the 0.2 g band** (`laws.ARREST_ACCEL_G`):
   at 0.25 g the provider clipped it and the law's trim wound against a pitch the airplane was
   not flying, and LVL from ATTX1's hand-over on ATTSIM1 rose to +334 fpm, past ATTLAW1's 300.
   The consequence, measured on the stand-ins: an LVL pressed inside the engage envelope (ATTX1's,
   from -9 deg and -1,900 fpm) loses 161 ft on ATTLAW1's stand-in and **249 ft on ATTSIM1's SR22**,
   where ATTX1 pulled 0.5 g in X-Plane and lost 146; ALT pressed in a -1,000 fpm descent stops
   45 ft past, where it stopped 35 ft past at 0.25 g and ATTX1 41 ft. 0.5 g for every LVL press would need the guidance computer to tell the provider it is
   in a recovery: a D5 question for Bill.
3. **Command loss, unchanged in its outcome.** No command for 1.0 s lets go (3.6.1). The clutch
   driver's two streams still release in hardware (9.5). In a simulator a dead gateway is
   ATTWDOG1's.
4. **The monitors, re-aimed.** The response monitor gains an attitude row (7.2,
   `monitor.Response`, built by ATTBOUND1): per axis flown at attitude level, the attitude flown
   against the command as flown (`ILPITCH`, `ILROLL`, after the provider's clip) and that command
   passed through the required response `(s+1)^-2` (3.6.1), a mistrack at more than 5 deg for
   3 s. **As built, the attitude is judged against the band between the command and its required
   response**, not the response alone: 3.6.1 makes `(s+1)^-2` the slowest a provider may be, and
   judged against the response alone a provider faster than it was flagged (a stand-in that
   answers in a cycle sat 8 deg ahead of it on a 5 deg/s roll; X-Plane's roll ran ahead of it by
   more than 5 deg for 1.45 s at both HDG roll-ins). The FGCFD row is not judged on such an axis:
   there it compares one law with itself. Replayed on ATTX1's recording
   (`doc/evidence/attx1/flight/truth.jsonl.gz`, 20 Hz), the attitude never left the band by more
   than 5 deg, so it does not trip. Against the raw command, LVL's recovery sat over 5 deg off for
   5.0 s and would have tripped (both are tests). For D5 (AERO): 5 deg of pitch is about 1,300 fpm at 145 kt, which the VS and
   hold rows catch sooner, so this row is for a provider that does not fly what it says. On
   pitch it could take 3 deg if the bench shows X-Plane's pitch tracking well inside that. The envelope monitor (9.6 item 3) and the attitude
   comparison (item 2) are unchanged. The altitude-hold, VS and wrong-way rows, computed from the
   targets and not from the law's output, now judge our law, and they are what still catches a
   wrong law moving the bars while engaged.

**What is left, for Safety and Compliance.** A wrong law that stays inside the bounds and limits,
and close enough to the mode's response that no row trips, is flown: AP-2's "guidance computer
bug" with the provider's law no longer between it and the surface. The worst cases, **measured
by ATTBOUND1 on ATTSIM1's model** (`doc/evidence/attbound1/`, `residual.py`): the pitch law replaced
by one asking -10 deg, flown through the provider's limits until a bound lets go; then the model
flying the last command through the recognition time (X-Plane holds what it was last written), and
a 0.25 g pull-out from the rate reached. **Both are worse than the estimates from the reviews on
fix-gateway#777**, mostly because the airplane's pitch lags the command (2.1 s on X-Plane's SR22),
which the estimates left out.

These are after ATTLAW2 merged. Before it, at `c46da8f9`, ALT released at 11.6 s and VS at 16.1 s.
The slew's 1.5 deg step lets the wrong law start about a second sooner, so each bound trips about a
second earlier, and the losses changed by under 10 ft.

- **From ALT hold at 145 KTAS and 8,000 ft**, the altitude bound lets go after **10.6 s**, 205 ft
  below, descending at about 2,650 fpm (154 KIAS, -9.7 deg). The loss is **about 420 ft with 1 s of
  recognition and 520 ft with 3 s** (estimated 8 s, 350 ft and 440 ft), ending in an out-of-trim
  release (AP-10). The first caution is the hold row's, at 200 ft for 5 s.
- **In VS toward a distant `ALTSEL`** (-500 or -1,000 fpm toward 3,000 ft from 8,000), the rate
  error passes 1,000 fpm about 5 s in and the rate bound lets go **15.0 s** in, **300 to 360 ft below
  the path** it should have flown, descending at about 2,770 fpm, held there by VSLIM1's limit
  (176 to 183 KIAS). With the recognition time and the pull-out, **510 to 580 ft below the path
  with 1 s and 570 to 660 ft with 3 s** (estimated 13 s, 3 s and about 400 ft before the
  pull-out; before VSLIM1 the rate reached about 2,960 to 3,000 fpm, and 550 to 610 and 620 to 690
  ft). The ALT and LVL cases below did not move with the limit: at 145 KTAS and 95 KIAS their rate
  stays under it until the release. The speed rises on the pilot's
  power, past the model's fitted 140 KIAS, and the over-speed protection is FGCSPD, in the same
  guidance computer as the wrong law.

- **A wrong law in LVL is the worst of the three** (Safety and Compliance on AER-9203, C1; added to
  `residual.py`). From ATTX1's hand-over (-9.4 deg, -1,946 fpm, 95 KIAS), a law asking -10 deg
  from the press is released after **6.1 s**, 252 ft below the indicated altitude at the press,
  **460 / 560 ft** with recognition and the pull-out. But the release is the guidance computer's
  accelerometer air-data check (ATTLAW2), not a bound, and on air data that is healthy: that
  check takes the path as the pitch, so in a dive at a held pitch it sees no vertical
  acceleration while the VS goes on building with the speed (a finding for ATTLAW2). The
  provider's own bounds alone release it on the rate after 10.1 s, 430 ft below, **650 / 740
  ft**, and that is the figure to plan on. A law asking -2.5 deg, under the rate bound, is
  released by the altitude bound after 20.6 s, 380 ft below; 410 and 430 ft. A healthy LVL from the same point loses 249 ft. LVL is the button a
  disoriented pilot presses, so a release there hands a diving, out-of-trim airplane to the pilot
  who just asked for help.

The bounds that set these are D5's: a shorter rate time, or a smaller altitude band, shortens both
at the cost of releasing more real manoeuvres. For D5: a bust at FGCSPD's 2,000 fpm, released at
100 ft with a 0.25 g pull-out, totals about 200 ft with a 1 s recognition time and about 270 ft with
3 s (AERO), against the capture's 50 ft budget.

**The same cases by AC 23-17C's count (APMEAS1, `doc/evidence/apmeas1/`).** The figures above let
the wrong law fly until a bound releases it and then add the pilot's time. AC 23-17C counts from
the pilot's recognition, "through a deviation of the airplane from the intended flight path,
abnormal control movements, or by a reliable failure warning system", plus 3 s in climb, cruise and
descent or 1 s in manoeuvring and approach, and makes the loss the basis of the minimum approach
altitude. It sets no obstacle-clearance line; its one height rule, for coupled ILS approaches, is
Figure 1's continuation (the wheels above a line "sloping upward at 29:1 from a point 15 feet above
the runway threshold"), which takes over when `APR`/`GP` exists. Re-counted on the same model, with
nothing changed but the approach stand-ins' throttle, trimmed for each case:

| Case, at the AC's delay | From what the system said before APMON1 | From APMON1's caution (measured) | From an assumed VSI 500 fpm off | From an assumed pitch 5 deg off |
|---|---|---|---|---|
| ALT hold, 145 KTAS, 3 s | 517 ft (the release; no alert first) | 141 ft (3.4 s) | 147 ft, not credited in cruise | 203 ft, not credited in cruise |
| VS -500, 145 KTAS, 3 s | 542 ft (`AP MISTRACK` at 12.2 s; 565 before VSLIM1's limit) | 177 ft (3.3 s) | 177 ft | 253 ft |
| VS -1,000, 145 KTAS, 3 s | 483 ft (`AP MISTRACK` at 12.5 s) | 197 ft (3.2 s) | 197 ft | 299 ft |
| ALT at 95 KIAS, as at an MDA, 1 s | 402 ft (the release; no alert first) | 51 ft (3.8 s) | 58 ft | 49 ft |
| VS -500 at 95 KIAS, as on a path, 1 s | 419 ft (`AP MISTRACK` at 12.6 s) | 75 ft (3.8 s) | 82 ft | 68 ft |
| LVL, law at -10 deg, bounds alone, 1 s | 644 ft (the release) | 368 ft (4.0 s) | 322 ft from "no recovery 3 s after the press", not credited | |

At a 0.25 g pull-out; the 0.5 g figures (AC 25.1329-1C para 100b(5)(b)) are in the evidence. Read
against APMUH1's limitation, 200 ft AGL on approach and 500 ft AGL otherwise, with twice the loss
(AC 25.1329-1C para 101b(4)(d)4(bb), for a system "not failure protected (that is, not
fail-passive)", a transport rule taken for scale): **nothing is supported on what the system
annunciates today**, and **on a pilot who sees the VSI 500 fpm off, 116 to 164 ft on approach and
354 to 396 ft in descent are supported; nothing in cruise ALT**. Safety and Compliance credits that
recognition in descent and, for the method only, on the approach stand-ins (AC 25.1329-1C para
100b(3)(c)), and refuses it in cruise ALT, where the method credits an altitude alerter and ALT has
none, and in LVL. Descent does not hold at 5 deg of pitch (508 ft). What is short is the warning: a
caution 3 to 4 s in would be the AC's "reliable failure warning" and would put those losses on a
measurement, provided its own failure is covered (AC 23-17C para 3b(4)), it is measured against
the wrong law most critical for it, and it sounds on approach; in cruise ALT it must be a rate or
trend caution. LVL is not supported low on any row. The approach rows are the stand-in at 95 KIAS on
a trimmed throttle, with no flaps and at the fit's 8,000 ft.

**With APMON1's caution** (fix-gateway#815, `doc/evidence/apmon1/ac23_17c_loss_after.md`, the same
script re-run): the system now says each case within 3.2 to 4.0 s, so its "alert" rows sit at or a
little before the "VSI 500" rows, and the loss from them is a measurement of the system rather than
an assumption about the pilot: in calm air on the model, 141 ft in cruise ALT, 177 to 197 ft in
descent, 51 to 75 ft on the approach stand-ins, at a 0.25 g pull-out. Twice those are 282, 354 to 394
and 102 to 150 ft, under APMUH1's 500 and 200 ft. **In turbulence they are not all under it**
(`doc/evidence/apmon1/turbulence_loss.md`, six seeds a level): out of ALT at 145 KTAS twice the
loss reached 482 ft in light and 584 ft in low-moderate (4 of 18 seeds over 500), and at 95 KIAS
242, 300 and 318 ft (6 of 18 over 200). LVL stays at 368 ft in calm air (736 doubled). What crediting
the caution still needs is in 9.12.

**Safety and Compliance's verdict** (AER-9203, at fix-gateway#805 `c46da8f9`): pass for the
gateway-hosted providers, no number moved, because nothing here flies an aircraft. Its sensitivity
runs on the same model: a 7 s rate time takes the VS and LVL cases 100 to 140 ft shallower, and a
5 s one 210 to 230 ft, but a flat 5 s **releases the healthy LVL from ATTX1's hand-over**; a 100 ft
ALT band takes ALT to 286 / 389 ft. Even the tightest leaves ALT above a 250 ft required obstacle
clearance (FAA Order 8260.3G para 3-2-1.c, VOR/DME and LOC), so ALT hold at an MDA would bust
obstacle clearance before the release. Its conditions, **owed before any attitude-level provider
couples in an aircraft**, for D5 and Bill:

- **C1.** The LVL row is in this residual (above). D5 also weighs whether LVL releases at all on a
  bound trip, or falls back to a provider-held wings-level, constant-pitch hold, the protection the
  provider's own law gave LVL at target level.
- **C2.** No attitude-level vertical coupling where twice the loss, counted from a credited
  recognition, exceeds APMUH1's limitation for that use (ALT at an MDA or step-down fix, LVL low),
  unless D5 brings the measured loss under it. Candidates: the provider flies the vertical at target level on an approach;
  or the rate time is armed from the target change, as the altitude bound is, and then shortened
  (it shortens VS, and makes LVL later, so LVL needs C1's answer).
- **C3.** The air-data check's flap case: flap extension in ALT lowers the nose at a near-constant
  VS and could raise a nuisance "Air data lost". It is measured on a provider that models flaps
  (X-Plane's SR22), or shown not to trip. ATTSIM1 has no flaps.
- **On ATTLAW2:** the law's TAS gain is bounded or taken from a source the pitot does not feed, with
  a blocked-pitot test that stays inside the rate bound with no release. **Built by TASGAIN1**
  (9.7, "The flight-path law's gain"): the ground vector's TAS while the cross-check reads
  miscompare.

Two notes from the same review, no change: a vertical target whose value changes every cycle is
never judged by the altitude bound (no ALT mode does that today; one that does needs a test), and a
wrong law holding under 5 deg of bank away turns about 0.5 deg/s with no release, left to the
display and 7.2's wrong-way caution.

**The simulator exemption.** ATTX1 lets a provider that declares itself a simulator's
(`SIMULATOR = True`) skip the "Monitor not independent" refusal (7.2), because there the airplane,
its servos and the sensors are one program. Claude made that change in ATTX1 without a ruling.
Safety and Compliance and Architecture reviewed it on fix-gateway#777 and accept it for simulators,
on the conditions below. **Bill accepted it on 2026-12-26** (in session, after those reviews:
"accept ... the simulator exemption"), as stated here: for simulators only, on these conditions.
Nothing in `src/` reads `writers.yaml` at run time, and the register must not become run-time
config (a bench edit would grant the exemption), so ATTKEYS1 makes the tie a CI check:

- **Per monitored key, not the whole check.** The refusal is waived for a monitored key only
  where that key's own writer is a `sim` writer (`ROLL` from `xplane`). A simulator provider
  beside a non-sim attitude source is still checked. Built by ATTKEYS1 (`computer.py`
  `_independence`): at run time a key is waived when the inner loop declares itself a simulator
  and every writer of that key in the database is the inner loop's own plugin.
- **A `tests/arch` check.** Every class that sets `SIMULATOR = True` lives in a module the
  register lists only as `sim:` on the keys it writes, in no `writers:` list, and that opens no
  serial, CAN or MAVLink output (`tests/arch/test_simulator_exemption.py`, ATTKEYS1). The run
  time keeps the class attribute.
- **The log line and status text stay**, so the skip is never silent.

### 9.12 Limitations: the minimum use heights (APMUH1)

**The limitation.** Disengage the autopilot below **200 ft AGL during approach operations** and
below **500 ft AGL during all other operations**. Bill's ruling, 2026-12-28 (fix-gateway#814):
"Discontinuing autopilot use below 200' agl on approach and 500' agl in all other conditions is also
reasonable and should be documented, but not enforced by the code." It is a limitation for the
pilot, not a lockout. "All other operations" includes the climb after takeoff: the autopilot is not
engaged below 500 ft AGL (AC 25.1329-1C para 110b(1) states the takeoff figure as an engagement
height). **No code enforces it:** the guidance computer reads no height above the ground, refuses no
engage and releases nothing on height. The same text is in the pilot-facing autopilot page, pyEfis
`docs/wiki/Autopilot.md`, "Limitations". "Approach" today means VS, ALT or NAV flown on an approach
segment: the guidance computer has no coupled approach mode yet (`APR`, `GS`, `GP`; section 12).

**Why a published height.** A certified autopilot states the heights below which it is not used, and
takes them from the altitude lost in a malfunction:

- AC 23-17C, Systems and Equipment Guide for Certification of Part 23 Airplanes and Airships,
  2011-11-17, the section on 23.1329, para 3b(3) (pages 255-256): "Altitude losses resulting from
  the simulated malfunctions are to be measured accurately and presented in the limitations section
  of the AFM or approved manual material." Its NOTE: the approach loss "provides the basis for
  establishing the minimum approach altitude during autopilot-coupled approaches", measured "from
  the altitude at which the malfunction is induced to the lowest altitude observed during the
  recovery maneuver".
- The same AC, para 2b(1) and 2b(2) (page 253), sets the recognition delays: three seconds
  "following pilot recognition of an autopilot system malfunction, through a deviation of the
  airplane from the intended flight path, abnormal control movements, or by a reliable failure
  warning system in the climb, cruise, and descent flight regimes", and one second "in maneuvering
  and approach flight regimes".
- For a coupled ILS, Figure 1's continuation, para b (page 261), sets the height instead: the lowest
  test altitude from which the wheels stay above a line "sloping upward at 29:1 from a point 15 feet
  above the runway threshold" "is considered the minimum height for use". It applies when `APR` with
  `GS` or `GP` is built, not today.
- AC 25.1329-1C Chg 2 (2026-02-13), para 110a and 110b (page 88): a minimum use height, where one is
  needed, goes in the AFM limitations section; otherwise the height loss goes in the procedures
  section, as a height loss in cruise and a minimum use height or height loss on approach. Para
  101b(4)(d)4(bb) (page 84), for a system that is "not failure protected (that is, not
  fail-passive)", which this one is: the approach minimum use height is the greater of 50 ft and
  "two times the height loss". That is a transport rule, taken here for scale.
- For comparison, the Garmin GFC 500 in a Textron 172 (AFMS 190-02291-02 Rev. 9, section 2,
  Limitations, page 2-1): "The autopilot must be disengaged below 200 feet AGL during approach
  operations and below 800 feet AGL during all other operations."

None of these binds an Experimental airplane. They are the method a certification would use, and the
figures below are read against it.

**The measured basis, as it stands.** The heights are Bill's. What has been measured does **not yet
support them**, and this table says where. It is the stand-in model (ATTSIM1's fitted SR22, no
flaps, at 7,200 to 8,100 ft), with the pitch law replaced by one asking -10 deg, and a 0.25 g
pull-out. "From the release" is 9.11's count above (`doc/evidence/attbound1/residual.py`): the fault
flies until a bound lets go, then the delay. "From a credited recognition" is AC 23-17C's count,
APMEAS1 (fix-gateway#816, `doc/evidence/apmeas1/`), at the AC's delay for the regime, from the
earliest cue Safety and Compliance accepted in its review of that work (fix-gateway#817,
2026-12-28). "From APMON1's caution" is the same count from the moment the system itself says it
(fix-gateway#815, `doc/evidence/apmon1/`), measured, not assumed; it is not yet credited (below).
The twice columns take twice the loss.

| Use, limitation | Case | From the release | From a credited recognition | Twice that | From APMON1's caution, calm air | Twice that | Supported? |
|---|---|---|---|---|---|---|---|
| Cruise, 500 ft | ALT hold, 145 KTAS, 3 s | 520 ft | 517 ft: the release; nothing was annunciated before it, and AC 25.1329-1C para 100b(3)(c)1 credits cruise recognition to an altitude alert, which ALT has not got | 1,034 ft | 141 ft, at 3.4 s, 16 ft below | 282 ft | **On the caution, once credited**; not on a pilot's scan |
| Descent, 500 ft | VS -500 and -1,000 toward a distant `ALTSEL`, 145 KTAS, 3 s | 630 to 690 ft | 177 to 198 ft, from the VSI 500 fpm off the selected rate, 3.2 to 3.3 s in (para 100b(3)(c)2) | 354 to 396 ft | 177 to 197 ft, at 3.2 to 3.3 s | 354 to 394 ft | Yes, on the pilot's scan; and on the caution, once credited |
| Approach, 200 ft | ALT at 95 KIAS, as at an MDA, 1 s | 402 ft (the release) | 58 ft, from the VSI 500 fpm off, 4.0 s in | 116 ft | 51 ft, at 3.8 s | 102 ft | On the caution, once credited, which a single pilot needs (below); the scan is accepted for the method only |
| Approach, 200 ft | VS -500 at 95 KIAS, as on a path, 1 s | 535 ft (the release) | 82 ft, from the VSI 500 fpm off, 4.0 s in | 164 ft | 75 ft, at 3.8 s | 150 ft | As the row above |
| Manoeuvring, 500 ft | LVL from ATTX1's hand-over, bounds alone, 1 s | 650 ft | 644 ft: the release; no pilot cue is credited to a pilot who has just pressed LVL | 1,288 ft | 368 ft, at 4.0 s | 736 ft | **No**; a healthy LVL from there loses 249 ft by itself |

**What that means.** Before APMON1 no use was supported on what the system annunciated: in ALT and
in LVL nothing was said before the release (ALT at 10.6 to 11.3 s, LVL at 6.1 to 10.0 s). With its
caution, every ALT and VS row has a recognition the system gives within 3.2 to 3.8 s, and twice the
loss from it is under the limitation **in calm air on this model**: cruise ALT included, which had no
supported row before. **In modelled light to low-moderate turbulence it is not**: twice the loss
from the caution passed 500 ft in 4 of 18 cruise ALT seeds (to 584 ft) and 200 ft in 6 of 18
approach seeds (to 318 ft), the caution coming later where a gust held the airplane up and the sink
then growing faster (9.11). LVL is not supported, at 736 ft doubled in calm air and 1,487 ft in modelled moderate turbulence (99th percentile of 300 seeds; ILMON1, `doc/evidence/ilmon1/tier_loss.md`). **So the 200 ft and
500 ft figures are still not demonstrated**: the caution is measured on the stand-in model, is not
yet credited, and does not carry them in turbulence. Since 2026-12-30 they are Hard IFR's target
only; every installation today is one-gateway and flies 9.13's published heights (500 ft on
approach, 800 ft otherwise, 1,500 ft for LVL).

Safety and Compliance's review of fix-gateway#847 accepts the thresholds and the level: the existing
`AP MISTRACK` caution, with the CAS caution tone repeating until acknowledged, meeting APMEAS1's
condition (c) with no voice. **What crediting APMON1's caution still needs** (that review's C1 to C5;
APMEAS1's conditions a to c and B3):

- **(a) Its own failure covered.** Not built. The caution runs in the guidance computer, on the same
  `ALT`, `VS` and `PITCH` the other rows read, with no pre-engagement or continuous self-check of
  its own (AC 23-17C para 3b(4)); a latent failure of it puts the loss back on the release rows.
  The monitors' independence from the guidance computer (9.6) is a separate open point, not
  answered by the caution.
- **(b) The wrong law most critical for it.** Measured on the model
  (`doc/evidence/apmon1/sweep.md`): a law that settles into a steady rate away is caught by the
  second arm (-2 deg out of ALT at 145 KTAS: 6.8 s, 33 ft below; -1.5 deg: 9.0 s, 36 ft). A law
  that sinks at under 300 fpm is not caught by it, and is left to the hold row and the bound
  (released at 200 ft): -1 deg out of ALT at 145 KTAS was 149 ft below after 120 s, nothing said. A law that pitches against the divergence while losing it, a weak law
  rather than a wrong-way one, is held off by the pitch gate and is likewise left to the window
  rows.
- **(c) Aural on approach.** The caution is the existing `AP MISTRACK` CAS line, so pyEfis sounds
  the caution tone with it, repeating until it is acknowledged, on a panel with a CAS window and
  audio (CAS4). It is one line for every response row: a divergence while an earlier
  `AP MISTRACK` is still up and acknowledged sounds nothing new. Whether that is enough, or the
  divergence needs its own line and a voice, is Safety and Compliance's call; a new line is crew
  alerting's catalogue and a 9.1 amendment.
- **C1. Detection and loss in turbulence.** Twice the loss from the caution under 500 ft in cruise
  and 200 ft on approach in every light and low-altitude moderate seed, with no nuisance trip; it is
  not, today (above). A pause in place of a reset of the holds moved no time: the late cautions are
  a gust holding the airplane up, not a timer. Moderate turbulence on approach may not be supportable
  at 200 ft, which would be a stated limitation for Bill.
- **C2. A self-check** (a, above), drafted as its own backlog item: continuous, saying when the rows
  cannot judge while engaged; and before engagement, a synthetic divergence through the rows to
  `APMISTRK` without sounding.
- **C3. A new cause sounds again** (c, above): a response row that starts while `AP MISTRACK` is up
  and acknowledged must sound the tone again; and a credited approach use needs the panel's CAS
  aural configured, said in the limitation.
- **C4. B3 on X-Plane.** The -10 deg law out of ALT, and the nuisance cases, in X-Plane's own
  turbulence: the caution time and the trip rate. The model's gust does not pitch the airplane; a
  real one does, which opens the gate more often (AERO) and moves the gate's pitch reference.
  AERO lists the go-around, the climb after takeoff and a trim runaway for the same bench run.
- **C5. A coded vertical path near the ground** (`APR`, `GP`): the level is reviewed again; a
  caution tone may not be enough there.
- **(b), the sensor side.** The gate reads the EFIS's `PITCH`. A drifting pitch source that the inner
  loop also flies would show the nose rising against a sink that a wrong attitude causes, and hold
  the row off; whether the air-data check or the attitude comparison covers that, per inner loop, is
  owed (Safety and Compliance).

**Before the 200 ft figure is treated as demonstrated**, all of these are shown:

1. **The loss on approach, on the provider that will fly the aircraft,** in approach configuration
   and at approach speed, near the ground, with the most critical wrong law for the monitor that
   catches it (not only -10 deg slewed at 0.2 g). The stand-in rows above are ALT and VS at 95 KIAS
   on a trimmed throttle at 8,000 ft with no flaps.
2. **A credited recognition that is the system's, not the scan's.** A single pilot levelling at an
   MDA is looking outside, so on approach the recognition is APMON1's caution, aural as well as
   visual, at its measured time; and the caution's own failure is covered as AC 23-17C para 3b(4)
   (pages 256-258) asks before it credits a monitor: a fault analysis of "a monitor failure,
   combined with an autopilot malfunction" (para 3b(4)(a)2.(aa)), and a pre-engagement check of the
   monitor, which all three of its alternate means call mandatory, with engagement inhibited until
   the check passes (means 2 and 3; a pilot-activated check earns no credit without a lockout, means
   1). Beyond the method, the caution also checks itself continuously in flight, since a monitor
   that fails after engagement is the case a pre-engagement check cannot see.
3. **Twice that loss at or under 200 ft,** so a loss of 100 ft or less; and once a coupled approach
   with a vertical path exists, the 29:1 line of AC 23-17C Figure 1's continuation in its place.

The 500 ft figure needs the same in cruise ALT, where the warning must be a rate or trend caution
(an altitude alert at 100 ft gives 337 ft, 674 ft doubled), and an answer for LVL, which no pilot
cue can carry (ATTUSE1's C1). No climb is measured: every 9.11 case is a nose-down wrong law. In the
climb after takeoff, where the 500 ft figure is the engagement height (AC 25.1329-1C para 110b(1))
and AC 23-17C para 3f(3)(a) asks for the climb's loss as well, the critical fault is nose-up, and
what it costs is the margin to the stall rather than height: the airplane is still climbing when the
speed runs out. The stand-in model has no stall, so that case needs a model with one, or the X-Plane
bench, and is measured as speed and stall margin at the release or at a credited recognition,
against the minimum-speed bound (backlog APMEAS2, drafted). Closing any of these by changing a bound
or a law is ATTUSE1's, not this section's. The traceability matrix of APTRACE1 (pyEfis#1065, pyEfis
`docs/safety/`) carries a minimum-use-height row that points here.

**Per tier.** These heights are the Hard IFR row of 9.13's tier table, its target, not established.
The one-gateway (Soft IFR) installation, which is every installation today, has its own, higher,
figures there, published on 2026-12-30: 500 ft on approach, 800 ft otherwise, 1,500 ft for LVL.

### 9.13 The provider monitoring contract and the tiers (ILMON1)

**Why.** An inner-loop provider is an interface the guidance computer plugs into. `ILCAPS` says
which axes and levels a provider flies (3.6.3), and 9.11 says in prose that its items 1 and 2 are
"requirements on every attitude-level provider, firmware included". What monitoring a provider
brings was declared nowhere, so the guidance computer could not know it, a builder could not read
it, and a third party writing a provider had no contract to meet. Bill, 2026-12-28 (fix-gateway#820):
"I'm thinking like a Java 'Interface' is a contract we implement where we expect certain things to
be in place. So we can implement our monitoring as best we can on our guidance computer laws. But
then we expect (require?) code that plugs in to that provider to bring its own independent
monitoring pattern to the table. This might include independent physical sensors."

The guidance computer's monitors share a process, a processor and most sensor values with the law
they watch (9.6). They catch a wrong law. They do not survive a hung gateway or a wrong shared
sensor. What covers those is outside the gateway: the provider's own bounds on its own processor
and sensors, and a second gateway lane.

**The declaration: `ILMON`.** Every provider writes, on a key of its own beside `ILCAPS`, the words
it brings, comma-separated, from this vocabulary (`fixgw.inner_loop.MON`):

| Word | The provider | What it covers |
|---|---|---|
| `BOUNDS` | runs 9.11 item 1 (altitude, rate and lateral bounds) itself, on its own state | a wrong law, with the guidance computer's monitors wrong too |
| `LIMITS` | runs 9.11 item 2 (pitch, bank, load-factor and vertical-speed limits) itself, trusting no command | the same |
| `OWNATT` | flies on attitude from sensors of its own, not the source that writes the display's `ROLL` and `PITCH` | a wrong display AHRS; AC 23.1311-1C para 8.3.2's comparator half |
| `OWNADC` | flies on altitude and vertical speed from an air-data transducer of its own | a failed transducer or air-data computer. Not a blocked port: on one pitot-static system both read the same wrong value |
| `OWNSTATIC` | has that transducer on a static source of its own (an onboard barometer open to an unpressurised cabin, not plumbed to the static line) | a blocked static port, offset but with a usable rate |
| `INERTIALV` | checks its air data against a vertical speed no air pressure moves (inertial, or GPS), as `monitor.AirData` does | a blocked static port, which a second transducer on the same line cannot see |
| `SIM` | is a simulator's | nothing: names 9.11's simulator exemption on the bus |

- **Declared nothing is nothing brought.** `ILMON` not written, old, empty or a word outside the
  vocabulary credits nothing (`inner_loop.declared`). A provider from before the key, or a third
  party's that does not know it, is a provider with no monitoring of its own.
- **Only what is true as built.** A word is declared only when the provider does all of it (`LIMITS`
  is all of item 2, the vertical-speed limit included). Proving a declaration true is the
  conformance suite's (ILMON2, below), not this item's.
- **`SIM` grants nothing.** The exemption of 9.11 stays on the class attribute (`SIMULATOR`) tied to
  the register by `tests/arch/test_simulator_exemption.py`. A word on the bus could be written by
  anything, so the waiver never reads it.
- **Why a key of its own and not `ILCAPS` words** (a FIX-key contract change; Architecture ruled
  for the key on AER-9310, roadmap 9.1 by MAOS-DESIGN#77): words added to `ILCAPS` would change an
  existing key's vocabulary under its name, where a new key leaves every `ILCAPS` reader as it was;
  the providers write `ILCAPS` empty while their feed is not fresh (`xplane_inner`, `ilbox`), and a
  declaration of what a provider is built with must not vanish with it; and the guidance computer
  can read a provider in another process (our core's box over netfix, ILOOP2) only from the bus,
  never from its class.

**What each shipped provider declares** (a test for each: `tests/plugins/xplane/test_xplane_inner.py`,
`tests/ilbox/test_host.py`, `tests/plugins/mavlink/test_mavlink_inner_loop.py`,
`tests/plugins/guidance/test_tiers.py`):

| Provider | `ILMON` | Why not the rest |
|---|---|---|
| X-Plane's (`xplane_inner`) | `BOUNDS,LIMITS,INERTIALV,SIM` | its attitude, altimeter and VSI are the same program's as the `xplane` plugin's `ROLL`, `ALT` and `VS` |
| The stand-ins at attitude level | `BOUNDS,LIMITS,OWNATT,INERTIALV,SIM` | a model: its own attitude is its state plus a planted error, apart from the sensors a test writes; the air-data check's reference is the model's own rate |
| The stand-ins at target level | `SIM` | 9.11's items are attitude-level requirements |
| Our core's box (`ilbox`, bench) | `BOUNDS,LIMITS,OWNATT,SIM` | since ILBOUND1: items 1 and 2 through `Bounds` on its own read of X-Plane. `OWNATT`: its attitude is its own socket's, never the bus's `ROLL` and `PITCH` (Bill, 2027-01-01, on AER-9634); on the bench both are one simulator's, so independent only in name (S&C 11 on #731) until ILOOP6's own IMU. Its air data is X-Plane's: no `OWNADC` |
| ArduPlane (the MAVLink role) | `OWNATT,OWNADC`, each dropped where the plugin writes the display's keys: both with `ahrs` (`ROLL`, `PITCH`, `ALT`, `VS`), `OWNADC` with `airspeed` (`IAS`) or `pressure` (`AIRPRESS`) | it flies targets, so 9.11's items do not apply; nothing in it checks the barometer against its EKF's rate; where its barometer's port is open is the installation's |

**The tiers.** The tier is a property of the installation, set once in the guidance plugin's
config (`monitoring_tier: sim | soft_ifr | hard_ifr`, `soft_ifr` when absent, anything else stops
the start). It is not a switch in flight: the system does not know the weather. It sets how low
the autopilot is used, not how low an approach is flown: "pilots do hand-fly approaches to 200'"
(Bill, 2026-12-28). "Soft IFR" is Bill's word (2026-12-28; `makerplane/product/PERSONAS.md` says
"Night or light IFR"). He turned the airline order round, so the best-equipped installation earns
the ordinary figure and a lesser one flies higher, as a personal minimum ("Hard IFR is an honest
200' decision height approach. Soft IFR could be going missed at 800' voluntarily"). Against the
personas (Product, AER-9312): **Sim** is the flight simulator pilot (P9); **Soft IFR** is every
one-gateway installation, so P1 (RV-8 day VFR), P2 (night or light IFR) and P4 (Saberwing light
IFR), a day VFR airplane included; **Hard IFR** is P3 and P5, once the two-lane build exists.

| Tier | Gateway | The provider must bring | Recommended | The last monitor |
|---|---|---|---|---|
| Sim | one | nothing (9.11's simulator exemption) | | not applicable |
| Soft IFR | one | on an axis flown at attitude level, `BOUNDS` and `LIMITS` | `OWNATT`, `OWNADC`, `INERTIALV` | the pilot, with the early caution (APMON1, fix-gateway#815) |
| Hard IFR | two lanes | Soft IFR's, and `OWNATT`, `OWNADC`, `INERTIALV` | `OWNSTATIC` | the second lane, and the provider |

The guidance computer reads no lane state: the lanes are CERT13b to CERT13e's, and this item adds
no lane mechanism. So a Hard IFR installation is short of its second lane until a lane key exists,
and says so (below), and flies the Soft IFR heights until then. The tiers change no protection:
the same monitors run in every tier. Hard IFR stays selectable, so a builder sees on the bench what
a provider is short of (Product, AER-9312).

**At engage: two refusals, and engage and say so for the rest.** Bill ruled on AER-9300,
2026-12-28, after Architecture, Safety and Compliance and Product reviewed this section: refuse the
two cases below, and keep his default for every other cell ("engage and say so would be my reaction
until proven otherwise. The FAA might disagree."). When an `AP` or `LVL` is pressed, the guidance
computer picks the levels and holds `ILMON` against them before it sends `ENG`
(`Guidance._contract_refusal`):

| On an axis flown at attitude level, a provider that | Is | `APMSG` |
|---|---|---|
| declares no `BOUNDS` or no `LIMITS` | refused | "AP refused: servo controller has no limits of its own" (which is missing is logged) |
| declares both, but no `OWNATT` | refused: 7.2's refusal, extended | "AP refused: servo controller has no attitude sensor of its own" |

"LVL refused: ..." for a press of `LVL`. **The words are the pilot's, not the design's** (Bill,
2026-12-29, AER-9326, after his plain-words ruling of 2026-12-28 for GOMISS1 and NOPT2): the message
line names the box as the pilot knows it, the servo controller, says what is missing and what it
means, and carries no "inner loop", "lane", "tier" or "bounds".

- **Why the first.** 9.11 makes the bounds and limits requirements on every attitude-level provider,
  because at that level nothing else stands between a wrong law and the surface. Measured (below), a
  wrong law in LVL on such a provider gets no alert and no release within 60 s, about 3,000 ft, and
  the loss from the first alert rises 33 to 245 ft in every other case. AC 23-17C para 3b(4), for
  crediting a monitor, has its alternate means 2 and 3 inhibit engagement until the monitor's check
  passes. Safety and Compliance (AER-9311): catastrophic in instrument conditions, and no published
  height mitigates it.
- **Why the second.** 7.2's refusal sees the single-AHRS case of AC 23.1311-1C para 8.3.2 only where
  the provider's own plugin writes the display's `ROLL` and `PITCH`. A provider that reads them off
  the bus passed it, and then the autopilot, the flight director and the monitors all agree with a
  display AHRS that fails while reading valid: a coherent wrong picture, with only the standby to
  show it. The writer check stays beside it: the check is evidence, and the word is shown by
  ILMON2's `OWNATT` section (below), on the rig. Not extended at target level: a target-level
  provider's attitude loop is its own, and the same section flies a turn on it with the display's
  attitude wrong.
- **The exemption is the provider's, not the config's.** Both refusals are waived only for a
  simulator's provider, `SIMULATOR` on the holder of the inner-loop keys (9.11, `_sim_inner`). Never
  the config's `monitoring_tier: sim`, which is one line in `guidance.yaml`, and never the bus word
  `SIM`, which anything could write. A Sim tier with a provider that is not a simulator's is refused
  as any other installation would be.
- **No fallback to target level.** The attitude-level providers hold their targets as bounds and
  do not fly them (`xplane_inner`, `ilbox`), so flying such an axis at target level would engage a
  provider that is not flying. The whole `AP` or `LVL` is refused instead.
- **What it costs.** No shipped aircraft configuration: `xplane_inner` is a simulator's, and
  ArduPlane flies targets (with `ahrs` on, 7.2 already refuses it). **Our core's box (`ilbox`)
  could not fly attitude level on the bench from ILMON1 until ILBOUND1** (2027-01-01): it runs over
  netfix with no `SIMULATOR` and declared only `SIM`. It now declares `BOUNDS`, `LIMITS` and
  `OWNATT` and engages at the soft IFR tier (`test_the_shipped_box_engages_at_the_soft_ifr_tier`);
  a box declaring only `SIM` is still refused (`test_a_box_that_declares_only_sim_is_still_refused`).
- On `dev` an undeclared attitude-level provider engaged with nothing said
  (`test_an_undeclared_provider_at_attitude_level_is_refused` fails there).

Every other shortfall engages, and is said once on `APMSG` and logged; what is only recommended is
logged and on the plugin status, not said:

| Tier, and what is short | `APMSG`, once at the engage |
|---|---|
| Soft IFR: a simulator's provider at attitude level with no bounds or limits (the only one not refused) | "AP on: servo controller has no limits of its own" |
| Hard IFR, today (no lane key) | "AP on, not Hard IFR equipped: no backup computer", then what the provider lacks ("servo limits", "own attitude sensor", "own air data", "air data cross-check"), "+N" past 64 characters |
| Sim: a provider that does not declare `SIM` | "AP on: config says simulator, servo controller is real" |
| any tier met | nothing |

The plugin status carries the full line ("Monitoring tier": the tier, met or what is short, what was
declared, what is recommended and not brought) until the next engage. Where the words go on the
glass beyond `APMSG`'s line, and whether one stays up, is a look for Bill; none is proposed. A
provider that withdraws a word while engaged lets go within 1 s, with the reason on `ILMSG`
(ILMON2's declaration section holds it to that); the guidance computer does not yet act on a
changed `ILMON` itself (below). Every cell and its FAA source goes into APTRACE1's matrix (pyEfis `docs/safety/`).

**The minimum use height per tier**, documentation and not enforced, like 9.12: the heights below
which the pilot disengages, from the loss in a malfunction counted by AC 23-17C's method (its
recognition delays; the 0.25 g pull-out is APMEAS1's, not the AC's) on each tier's configuration,
so a pilot can set a personal minimum from it. The pilot may hand-fly below
any of them. `doc/evidence/ilmon1/tier_loss.py` re-runs APMEAS1's cases per tier on ATTSIM1's
fitted SR22, counted from **the first thing the system says or does** (an `AP MISTRACK` alert or a
release), not from a pilot's scan, which 9.12 does not credit to a single pilot; then the regime's
delay, the fault flying on, and a 0.25 g pull-out. Twice the loss is AC 25.1329-1C para
101b(4)(d)4(bb)'s rule, taken for scale as in 9.12. Full tables:
`doc/evidence/ilmon1/tier_loss.md`.

| Tier | Approach, ALT or VS coupled: twice the loss | All other operations, ALT and VS: twice the loss | LVL: twice the loss | Supports, AGL |
|---|---|---|---|---|
| Sim | | | | not applicable |
| Soft IFR, met (bounds and limits in the provider) | calm 103 to 149 ft; 99th percentile in moderate turbulence 460 ft | calm 283 to 393 ft; 99th percentile 787 ft | calm 735 ft; 99th percentile 1,487 ft | **500 ft on approach, ALT or VS coupled; 800 ft otherwise, ALT and VS; 1,500 ft for LVL**, each the 99th percentile of twice the loss over 300 seeds of modelled moderate turbulence. **Published** (Bill, 2026-12-30, below) |
| Soft IFR, not met (a provider that brings nothing) | calm 198 to 210 ft | calm 423 to 435 ft | calm 735 ft | no height: such a provider is refused at attitude level (above). The cost of not meeting the tier, not a minimum |
| Hard IFR | not measured: no lane model | not measured | not measured | **not established; Soft IFR's heights apply until the second lane exists** |

- **Re-run from APMON1's early caution** (fix-gateway#847, `AP MISTRACK` on divergence), which
  `tier_loss.py` counts as the first cue: in calm air it comes 3.2 to 4.0 s into each case. Before
  it, the first cue was the release or the old mistrack, 6 to 15 s in, and the figures were 900 ft
  on approach and 1,300 ft otherwise.
- **Every case is flown in turbulence** (Safety and Compliance on fix-gateway#850): MIL-F-8785C's
  vertical gust as APMON1 merged it (`test_divergence.Turbulent`), calm, light, low-altitude
  moderate and moderate, 100 seeds a level and 300 at moderate, all in `tier_loss.py`. **A figure
  is the 99th percentile of twice the loss at the worst level, over 300 seeds, the largest over the
  cases it covers, up to the next 100 ft.** Doubling is the margin. The worst of N seeds is not a
  bound: it grows with N (cruise ALT: 686 ft doubled at 20 seeds, 997 ft at 300), so a stated
  percentile replaces it. In plain words, about one wrong-law event in a hundred in modelled
  moderate turbulence loses more than half the figure, and none of the 300 lost more than the
  figure itself: the largest losses are 255, 498 and 787 ft against 500, 800 and 1,500. The
  percentile is a risk level, and so Bill's to accept.
- **LVL has its own figure.** With the law wrong, LVL pressed from ATTX1's hand-over (-1,946 fpm,
  114.6 KTAS at 7,984 ft) loses up to 787 ft in modelled moderate turbulence before the pull-out
  ends; its 99th percentile is 1,487 ft doubled, against 787 ft doubled for ALT and VS. A pilot presses LVL in an upset, so the figure
  says LVL pressed below it may not recover in time with the law wrong; a healthy LVL from there
  loses 249 ft by itself (9.11). Folding LVL into "otherwise" would raise every ALT and VS figure
  700 ft for one mode. LVL was not measured at approach speed.
- **The caution is measured, not credited.** Crediting it needs its own failure covered (a
  self-check, APMON2), X-Plane turbulence (APMON3) and the rest of 9.12's list. The figures assume
  the caution works: with it failed and nothing said, the loss is back on the release, about 900 ft
  on approach and 1,300 ft otherwise in calm air (the run before APMON1). Both are above the 200 ft
  and 500 ft limitation the pilot page carries today.
- APMUH1's 200 ft on approach and 500 ft otherwise (9.12) are Hard IFR's design target, in prose
  and not in the table: a number in a limitations table is read as a usable figure (Product).
- The figures are on the stand-in model, cruise configuration, no flaps, at 8,000 ft.
- The LVL rows have the guidance computer's air-data check out, as Safety and Compliance planned on
  in 9.11: with it in, it releases for a reason that is not the fault.
- Where a tier is not met, the heights of the tier the installation does meet apply. An undeclared
  provider at attitude level meets none: that is the case the refusal above is for.
- **Published.** Bill held these heights on 2026-12-28 until APMON1's caution was measured, and on
  2026-12-30 (AER-9300) ruled to publish them now, with the caveat that the caution has no
  self-check yet (APMON2), and to keep LVL's figure apart. They are in the pilot-facing autopilot
  page (pyEfis `docs/wiki/Autopilot.md`, "Limitations"), worded as guidance for a personal minimum
  from a measured malfunction loss, not an approved limitation, with their basis on one line:
  planning figures from a model (SR22, clean, 8,000 ft), at the 99th percentile in modelled
  moderate turbulence, counted from the caution, which is not yet credited. Every installation
  today is one-gateway, so for every installation they replace 9.12's 200 ft and 500 ft, which stay
  Hard IFR's target.

**The conformance suite (ILMON2, fix-gateway#821).** A declaration is a claim until a provider passes
`tests/inner_loop_conformance.py`, one section per word and two every provider owes (the
declaration, and command loss, 3.6.1 and item 3 of 9.11). It plays the guidance computer through
the bus only (`ILCMD`, `ILPCMD`, `ILRCMD` out; the `IL*` keys and the display's sensors in), so the
same cases run on a provider in the gateway, behind netfix, or behind MAVLink on SITL. Each
bound trips and its near miss does not; each limit holds against a command far past it, and a
command inside it is flown as sent; command loss lets go in its time and a shorter gap does not; an
own-sensor word is shown by failing the display's copy of that sensor while it reads valid and
seeing the provider still fly. A section owed that fails, or that cannot run on the rig, fails the
provider; a section not owed is measured and reported, not counted. The page for an author outside
the project is `doc/inner_loop_conformance.md`; the reports are in `doc/evidence/ilmon2/`:

| Provider | Declares | Verdict | Measured, not declared |
|---|---|---|---|
| X-Plane's (`xplane_inner`) | `BOUNDS,LIMITS,INERTIALV,SIM` | pass | own attitude and air data pass on the rig, which fails only the display's copy |
| The stand-ins, attitude / target level | `BOUNDS,LIMITS,OWNATT,INERTIALV,SIM` / `SIM` | pass | |
| Our core's box (`ilbox`), behind its netfix parent | `BOUNDS,LIMITS,OWNATT,SIM` (ILBOUND1) | **fail, on three timings** | Passes every other bound and limit, the bank row (40 deg commanded on a 20 deg limit: under 23) and own attitude. Misses: the rate bound lets go 17.0 s and 11.7 s after the rate is 1,000 fpm off, against 10 +/- 1, and a dive reaches -2,820 fpm against -2,800. The suite's pitch law chases the lagged bus VS and the pitch follows at item 2's 0.2 g slew, so the true VS swings past the law's rate (-2,092 on -1,600) and back inside the band, and the rate bound resets or pauses as written. For Safety and Compliance to rule: the rule, the check, or the box (`test_gap_the_boxs_rate_timing_and_dive`) |
| ArduPlane (the MAVLink role), on SITL in CI | `OWNATT,OWNADC` | the CI job's (`sitl-conformance`) | |

What the suite cannot show: that a provider's own sensor is independent of the display's on an
aircraft. It fails the sensor only on the display's copy, so a pass says the provider does not fly
on the display's keys, not where its own sensor's air or attitude comes from. Nor does it show
what the provider flies on once its own sensor fails: the rig keeps that sensor healthy, so a
provider that falls back to the display's keys then passes, and is again exposed to the wrong
picture the word rules out. That is the installation's and the provider's author's, and
certifying it is out of the suite's scope.

**Not covered.** A provider whose monitoring changes in flight (a sensor of its own lost) is
judged at the next engage only; it must let go itself (the suite holds it to 1 s). The guidance
computer acting on a fresh changed `ILMON` (never on a stale one, Safety and Compliance), and
closing the window in which a contract refused at the last gate has had `ENG` (up to `take_s`,
AER-9321), are run-time changes to the guidance computer and not in the suite; both are a
follow-on.
Hard IFR's lane, and so its row, waits on CERT13's lanes. No climb case (APMEAS2). On the SITL
bench ArduPlane's IMU and barometer are X-Plane's, so the MAVLink role's `OWNATT,OWNADC` is true
there only in name and it does not declare `SIM`; a `sitl` option that declares `SIM` and drops the
`OWN*` words would make the bench honest (Safety and Compliance, a follow-on; no airplane is
affected).

## 10. ArduPilot: its code of conduct, and its licence

- **The code of conduct.** `CODE_OF_CONDUCT.md` in ArduPilot/ardupilot (Rev 1.0, 2 January 2018;
  last changed in commit 7ceb7c31, read 2026-12-18), under "Our Pledge": "ArduPilot is NOT
  certified for use in applications where ArduPilot is effectively in control of human lives.
  Members of the development team must not knowingly assist in projects where ArduPilot will be in
  control of human lives. 'In control of human lives' includes but isn't limited to manned
  aircraft."
- **What that means for us.** It binds ArduPilot's development team, not its users. It is not a
  licence term: the licence is the GNU GPL version 3 (GitHub reports `GPL-3.0` for the repository),
  with no added terms. So it is not a legal limit on this project. It does mean **no upstream
  support for anything flown in a manned aircraft**: a bug that shows in our airplane is ours to
  find and fix, and we should not ask ArduPilot's developers for help with it as a manned
  application. Use as a SITL inner loop on a simulator bench is outside the clause.
- **The GPLv3 obligations apply only if we distribute ArduPilot's firmware.** Running the official
  SITL binary on our bench, or a builder flashing ArduPlane onto their own controller, distributes
  nothing of ours. If this project ever ships ArduPlane firmware (a pre-flashed controller, an
  image in a release, a configurator that flashes a build we host), then GPLv3 section 6 applies:
  the corresponding source with it, and for a "User Product" the "Installation Information" needed
  to install a modified version. fix-gateway talks to ArduPlane only over MAVLink with `pymavlink`;
  it links none of ArduPilot's code, so its own licence (GPL-2.0-or-later) is unaffected.
- **Certification groundwork.** ORG-016 asks for what is cheap now and expensive to retrofit. An
  inner loop whose developers will not support manned use cannot supply the development evidence
  (requirements, reviews, structural coverage) that DO-178C-style groundwork needs for the part of
  the autopilot that moves the controls. That is a driver for decision D7, not a reason to stop
  using ArduPlane on the bench.

## 11. Our own inner loop (D7)

**The question:** keep ArduPlane as the inner loop, or build our own on its own microcontroller with
its own IMU, behind the interface in section 3. It was set for the real-servo stage (AFC6b).

**Ruled, 2026-12-25 (Bill, in session, flying the Beelink bench; ILOOP1, fix-gateway#720):** build
our own now, pitch axis first, and prove it in the simulator, so that hardware validation starts from
known good software. "Yes we should start the inner loop now if that is the next step to add this
functionality. ... We shouldn't wait for hardware validation to try to fix it." The flight that day
showed the pitch-only failure of 4.7 on the glass: with -1,000 fpm selected, ArduPlane flew between
about -120 and -900 fpm in waves. The design is `doc/own_inner_loop.md`. The first slice is our pitch
with ArduPlane's roll, as one box behind the same interface (ILOOP2, fix-gateway#721). The guidance
computer does not change. Nothing moves a servo in an aircraft before FGCDISC (9.10).

What drives it:

- **No upstream support in a manned aircraft** (section 10).
- **Certification groundwork under ORG-016.** Our own inner loop can be written to a process from
  the start; ArduPilot's history cannot be.
- **A GA inner loop uses a small share of ArduPilot**: roll and pitch attitude hold, a heading or
  track capture at a bank limit, altitude and vertical speed on pitch, perhaps airspeed on pitch.
  No mission engine, no multicopter code, no arming logic, no RC. The rest is weight we would have
  to show is inert.
- **Not a driver any more: release on command loss.** ArduPlane has no "release" failsafe, but
  with level 1 in the clutch driver (section 9.5) no inner loop needs one. This bullet was a driver
  in the first draft; Safety and Compliance's review (F3) removed it.
- **Pitch-only control with the pilot's throttle** (section 4.7). THR0 (AER-8617) showed TECS
  cannot do it as shipped and cannot be tuned to: its throttle integrator winds up, and a descent
  after a level hold never starts. Ours would be built for it. **This is now a driver.**
- **Per-airframe tuning**, which ArduPlane's AUTOTUNE does today: AFC8b found the stock gains far
  off (roll feed-forward 0.24 to 0.95, pitch 0.60 to 1.36) and AUTOTUNE fixed both axes in 3.9
  minutes. Ours would need a tuning method of comparable effort for a builder, which is real work.

**The roll rate it must keep (ROLLIN1).** The guidance computer's 5 deg/s roll command reaches the
inner loop only as a moving bank limit and, rolling back, an aim ahead on one side (4.3). So our
inner loop must fly a lateral target at no more than a bank limit that moves every 0.1 s; bank to
the limit for a heading error of 2 deg per degree of the limit or more; ask no more than 1 deg of
bank per degree of error near the target; and roll at 5 deg/s or more, unlimited for LVL. The
list is kept with the guidance plugin (`doc/plugins/guidance.md`, "Roll rate").

**The yardstick.** Our inner loop replaces ArduPlane only when it matches AFC8b's numbers on the
same X-Plane bench session: steady bank within 0.7 deg of the command and no overshoot in the three
turns; VS within 5% climbing and 14% descending; an altitude hold within 1.1 m for 120 s; a lag no
worse than 5.8 s. Those numbers were taken with ArduPlane on the throttle (section 4.7). An inner
loop of ours that flies pitch-only is judged like for like: against ArduPlane's pitch-only numbers
from THR0, re-flown in the same session as ours, so neither side is measured against numbers the
other never had to meet. THR0's pitch-only numbers (section 4.7; report in
maos-workspace `makerplane/briefs/thr0_pitch_only_inner_loop_spike.md`) are that baseline: stock, a descent after a hold does not
start; with `TECS_INTEG_GAIN 0` on the SR22, VS at 24-52% of the rate and a lag of 26-57 s. Its kit
(`thr0_fly.py`, with `--throttle-on` for the control) flies ours and ArduPlane in one session
and scores both with one analyzer. **ArduPlane SITL stays the inner loop for SITLAP1 (fix-gateway#594) and SITLNAV1
(fix-gateway#595)** whatever is decided.

## 12. A later stage

Named here, designed in their own items, and not in `APCAPS` until then:

- **Coupled approaches (CAP-503):** `APR` with `LOC` and `GS` from a VOR/LOC radio, `GPS` and `GP`
  for LPV and LNAV/VNAV, back course (`BC`). They need the capture laws for a localizer's angular
  deviation, glidepath capture from below, the mode compatibility rules of AC 25.1329-1C para 31,
  and the approach phases the flight plan engine already annunciates. `VOR` NAV (4.5) comes with
  them. **Designed in `doc/coupled_approaches.md`** (APRILS1, AER-9629, fix-gateway#900): the
  localizer and glideslope laws, the switch from GPS, the reversions, the hazard rows APR-1 to
  APR-8 and the build items APRLOC1 onward. Not built.
- **`VNAV`**, from the engine's vertical profile.
- **The unprobed speed and wind cases:** `GUIDED_CHANGE_SPEED`; the SR22 at other speeds than 110
  KIAS (AFC8b flew one); a second AUTOTUNE; wind (AFC8b's Clear preset gave 2.9 kt), including a
  crosswind's effect on HDG against TRK and the NAV intercept; turbulence against the mistrack
  windows of section 7.2.
- **A yaw damper** (`YD`), which needs a rudder servo.

## 13. Build rows

Each row is one repo and one PR unless it says otherwise. Product drafts the rows that do not exist
yet into the backlog; SITLAP1 and SITLNAV1 exist and are ready. Order: FGC1, SITLAP1, FGCCI, THR0,
SITLNAV1, FGCMON, FGCFD, FGCSPD, FGCDISC; FGCSRC after SITLNAV1.

| Row | Size | What | Architecture | Depends on |
|---|---|---|---|---|
| **FGC1** | M | The inner-loop interface and its first two implementations: the `IL*` keys (D1) or the in-process class; the stand-in inner loop for tests; the MAVLink plugin's `inner_loop: true` implementation (section 3.4); the one-source claim in `fixgw.autopilot.Adapter` (section 8); the import check of 3.5; the refusal of an inner loop with a throttle output (3.4); the filtered datum offset (3.1) | New keys `ILCMD` and six `IL*` state keys, each one writer, internal to the autopilot, with a roadmap 9.1 block; the MAVLink plugin gains a second role and writes no `AP*` key in it; `Adapter` gains a process-wide claim on the state keys | D1, this brief |
| **SITLAP1** (fix-gateway#594) | M | The `guidance` plugin, stage 1: AP, ROL, HDG, ALT, VS, capture, LVL, DISC; verification (7.1, 7.2 windows logged, not yet alerting); `APCAPS` stage 1; FD from the inner loop's commands; disengage on command loss and on the link going old; the refusal of `AP` when the monitor is not independent, and the first-message rule (7.2); LVL's trend bound measured (4.6); a change of leader disengages (2). X-Plane bench session commanded only through the head's request path | A new live writer of the `AP*`, `FD*` and `APCAPS` keys under section 8's claim; an external writer of `VSSEL` (D2) with an `echo` cell; reads `HEADBUG`, `ALTSEL`, `VSSEL`, `MAGVAR`, `BARO` and the EFIS's attitude and air data | FGC1, D2, D3 |
| **FGCCI** | S | The SITL-only outer-loop CI gate: ArduPlane SITL on its own flight model, headless, in a fix-gateway CI job (about 10 minutes, AFC8). A scripted `APCMD` sequence (engage, two HDG turns, VS to a preselect with capture, ALT, LVL from a bank, DISC) with assertions on the state keys, the capture overshoot and each verification; the same sequence against the stand-in. The official SITL binary is fetched and pinned by hash, not vendored | CI only; no runtime change. Fetching the official binary in CI distributes nothing (section 10) | SITLAP1 |
| **THR0** | S | Spike: ArduPlane as a pitch-only inner loop with a fixed, pilot-set throttle, on SITL's model and then on the X-Plane bench: VS, ALT capture and hold, and `GUIDED_CHANGE_SPEED` for IAS. Re-measures the capture lag, the overshoot and the mistrack windows pitch-only (4.4, 7.2), and gives D7's like-for-like numbers (11). Report only | None; report in maos-workspace | SITLAP1 |
| **SITLNAV1** (fix-gateway#595) | M | NAV through the `GPSSRC` select outputs, the roll-steering law and turn lead, loss-of-guidance reversion | Reads `GPSCRS`, `XTRACK`, `GPSTF`, `GPSSRC`, `FPLSTATE`, `FPLPHASE` and `GS`; the next leg's course is `FPLCRS` from turn start (4.5); no new key | SITLAP1, D4 |
| **FGCMON** | M | The monitor as alerts: `AP MISTRACK`, `AP MISCOMPARE` (attitude, and the altitude offset of 3.1), `AP LIMIT`, the envelope disengage with the heartbeat stopped, LVL's trend test, and "monitor lost" (sections 3.1, 4.6, 7.2, 7.3, 9.5, 9.6). The FHA rows of section 14 land in pyEfis with it | New CAS catalogue entries (crew alerting); the guidance computer reads the inner loop's attitude (an `IL*` addition, or the MAVLink attitude keys behind the interface) | SITLAP1, D5 |
| **FGCFD** | S | The flight director alone: FD on with the autopilot off, commands from our own laws; the autopilot engaging into the FD's modes; `FD` into `APCAPS` | `FDENG` becomes independent of `APENG`; no new key | SITLAP1 |
| **FGCSPD** (fix-gateway#623) | M | Under- and over-speed protection in VS, capture, IAS, ALT and LVL, from the configured V-speeds, cross-checked against groundspeed with wind or `AOA`, and annunciation only when they disagree (section 9.7) | Reads the V-speed configuration keys, `GS`, `WINDSPD`, `WINDDIR` and `AOA`; new CAS entries from one new key, `APSPD` | THR0, FGCMON |
| **FGCDISC** | M | The bench gate of section 9.10 on AFC6b's bench servo: the clutch driver's two-stream release (9.5), the clutch-power sense (9.8), the out-of-trim answer D8 picks (9.9), the fail-to-release relay (9.2), and the preflight test (9.3) | Hardware on the agents' bench. Probably two keys: the clutch-power sense and the guidance heartbeat, if it goes over the bus rather than a line; each needs a 9.1 block and Bill's FIX-key ruling | AFC6b (fix-gateway#372), FGCMON |
| **ILOOP2 to ILOOP6** | | Our own inner loop (D7): `doc/own_inner_loop.md` section 9 lists the items, as rescoped by ATTSEAM1 | | ILOOP1, ATTSEAM1 |
| **ATTKEYS1** | M | The attitude keys (3.6.1) and `ILCAPS`'s `PATT`/`RATT` (3.6.3); the level picked per axis at engage, and the disconnect on a change; the release from the keys' age, once, in `InnerLoop`, either key letting go of both (with a test that stops one key only); the pair taken on the `ILRCMD` write, with a test that a provider seeing only the `ILPCMD` half flies the previous pair; the 0.2 s law age (3.6.1); `ILPITCH` and `ILROLL` written at 10 Hz or faster; the stand-in at both levels; `xplane_inner` moved to the keys and `ATT` retired from `ILCMD`; the new meanings of `ILENG`, `ILROLL`, `ILPITCH` in `writers.yaml` and `inner_loop.py`; the simulator exemption per key, with its `tests/arch` check (9.11) | Two new keys (`ILPCMD`, `ILRCMD`), `writers: [guidance]` and no `sim` writer, with a roadmap 9.1 amendment (Architecture, ORG-019); `ILTCMD` and `ILYCMD` reserved in prose | D10, ATTSEAM1 |
| **ATTBOUND1** | M | 9.11 items 1, 2 and 4 in `InnerLoop` and in `xplane_inner`: the altitude, rate, lateral and bank bounds, the speed-bound target, the provider's air-data response check, the limits with both load-factor bands, the attitude mistrack row against the modelled response; the two worst cases of 9.11's residual measured on ATTSIM1's model | Inside the inner-loop interface module and the guidance plugin; no key | ATTKEYS1, ATTSIM1 |
| **ATTLAW1** (fix-gateway#772) | M | The vertical law tuned through an attitude loop: the rate held while the speed changes, a large error settling, the capture's lag per provider, the bank's margin; each provider's response checked against 3.6.1's requirement; the laws of 3.6.4's VS, ALT and HDG rows | Inside `laws.py`; no key | ATTX1 |
| **ATTLAW2** | M | Steps 1 and 2's protections into the guidance computer (3.6.4): every anti-windup clamp, with `theta_I` back-calculated from `ILPITCH`; the ALT entry clamp; step 1's slews; the air-data response check, added beside the provider's; the recovery's unload-roll-pull order and its band | Inside the guidance plugin; no key | ATTLAW1, ATTKEYS1 |
| **ALTTAU1** (AER-9254) | S | ALT's hold at attitude level on `tau_h`, twice the flight-path loop's lag (5 s), to 500 fpm (3.6.4); the target-level comparison law unchanged | Inside the guidance plugin; no key | ATTLAW2 |
| **ATTAP1** | M | ArduPlane as an attitude provider: `SET_ATTITUDE_TARGET` in GUIDED from the MAVLink role, its `GUIDED_TIMEOUT` fallback confirmed in SITL, the 9.11 limits, FGCCI at both levels (the descent after a hold is expected to pass at attitude level) | The MAVLink role offers `PATT,RATT`; no key | ATTKEYS1 |
| **ATTWDOG1** (#773), **ATTSIM1** (#774), **XPSYNC2** | S, M, S | A dead gateway in the sim (3.6.5); a fast model in CI; panel sync in `attitude` (3.6.6) | Drafted; no key | ATTX1 |
| **FGCSRC** | S | Retire AFC7's direct state writing once the guidance computer flies SITLAP1 and SITLNAV1 (D6), or keep it as a standalone drone-mode source | Removes `mavlink` from the `AP*` writers; the register's exclusive entry goes | SITLNAV1, D6 |

## 14. FHA rows for Safety and Compliance

pyEfis `docs/safety/fha_avionics_stack.md` (edition 6, 2026-12-10) has no autopilot row. These are
proposed for it. The severities are Safety and Compliance's (review on fix-gateway#616, AER-8414),
and they are **provisional**: the authority cells depend on AFC6b's servo torque. They follow the
FHA's method (IFR, Class I, AC 23.1309-1E Appendix 1). The Appendix 1 "Autopilot" row (page A1-6)
gives "Minor, with warning. Major, without warning" for a loss, and "Major, single axis and limited
authority. Hazardous, multiaxis and limited authority. Catastrophic, if authority is unlimited" for
a malfunction without warning. This design is two-axis, so its malfunction cell is Hazardous at
best. The other rows read are "Display of flight guidance commands" and "Autopilot, inability to
disengage with A/P disconnect switch" (page A1-7).

| Row | Failure | Mechanisms | Sev. (provisional) | Mitigation proposed here |
|---|---|---|---|---|
| AP-1 | Loss of the autopilot, annunciated | Guidance computer stopped, inner loop or link lost, gateway hang; **at attitude level, a law input lost for 1 s** (3.6.1) | Min, with a visual and aural warning (APDISC1's tone; AC 25.1329-1C para 27b(2)) | `AP LINK LOST` (crew alerting 10); `AUTO` disconnect; the clutch driver's release (9.5) |
| AP-1u | Loss of the autopilot, not annunciated | Disengaged with the alert never set; the FMA off the screen; **a hardware release the software does not see** (master switch, level 2, a relay, a wiring fault) | Maj | APDISC1's latch from the source; the FMA is required (plan 5.5); the engaged state from clutch power (9.8) |
| AP-2 | Uncommanded or wrong control: hardover, turn the wrong way, runaway pitch, a request echoed but not flown | Guidance computer bug; inner loop fault; a wrong attitude estimate in the inner loop; **the flight controller also the EFIS's AHRS**, so no monitor is independent; servo sense reversed at installation; LVL failing to recover; **at attitude level, a wrong flight-path law flown with no provider law between it and the surface, in pitch or as a wrong-way turn** (9.11) | Haz; Cat until limited authority is shown | Response monitor, attitude comparison, envelope monitor (9.6); at attitude level, the provider's altitude, rate and lateral bounds and its limits, and the attitude mistrack row (9.11); the vertical-speed limits held twice, by the guidance computer on what it selects and sends and by the provider, which refuses a `VS` target past them and at attitude level holds its own rate within 300 fpm of them (VSLIM1, 9.11 item 2); the independence refusal (7.2); layers 1-3. Limited authority is credited only when FGCDISC shows the clutch breakaway force is within what a pilot can hold, and a hardover at that torque, from cruise and at Vne, is recoverable within the structural limits after a recognition time of at least 1 s (AC 25.1329-1C, page 77) |
| AP-3 | Unable to disengage with the disconnect switch | Relay or wiring fault; inner loop ignoring disengage | Min if the pilot can overcome the clutches in both axes and a disconnect is readily available in flight (the App. 1 note); otherwise as AP-2 | Master switch (9.3), credited only with its preflight test; overpowerable servos (9.4) |
| AP-4 | FMA shows a mode not being flown | Annunciating a request; a stale state shown as current; **a new quorum leader commanding its own modes** | Maj (no App. 1 row; treated like a misleading guidance cue) | The head-asks rule; verification 7.1; stale removed (contract); a change of leader disengages (2) |
| AP-5 | Flight director cue misleading | Bars from a stale or wrong command; **at attitude level, a wrong law moving the bars and the autopilot together** (9.11) | Maj (App. 1, "Autopilot guidance or flight director cue on display") | Bars from the inner loop's own command; 1 s tol; FGCFD comparison at target level only; at attitude level, while engaged, the target-referenced response rows (7.2: wrong-way bank, VS of the wrong sign, the hold window), and with the flight director alone the pilot, as before |
| AP-6 | Two guidance computers command at once | Network partition giving two quorum leaders (proposed GW-6) | As AP-2 | Leader-only commanding (section 2); GW-6 to close before two lanes fly servos |
| AP-7 | Speed excursion while coupled | VS or capture at the wrong power with the pilot on the throttle; **ALT or LVL hold with too little power, or none, pitching up as the speed decays**; **a blocked pitot (ADS-1) fooling the protection**; NAV's bank floor adding load factor and induced drag at low speed (ALT or LVL hold at fixed power) | Haz; Cat until FGCSPD is tested | FGCSPD with its cross-check (9.7) in VS, the capture, IAS, ALT and LVL hold, supplementary to an independent stall warning (FHA A3). For the bank floor only: it opens only above k x Vs x sqrt(n), k >= 1.3, on the larger stated Vs, with IAS valid, which bounds its contribution to 1.75% of stall speed (SITLNAV1; AER-8655). Not credited against the other mechanisms |
| AP-8 | Altitude bust | Capture law late for the airframe's lag; `ALTSEL` changed mid-capture; **a frozen `ALT` zeroing the datum offset**; **at attitude level, the target's limit no longer flown by the provider**; **at attitude level, a frozen static port chased by our law** | Maj; at attitude level Maj only with an air-data response check credited, otherwise Haz (Safety and Compliance, #777) | Lag-led law, target never past `ALTSEL` (4.4); the filtered offset and its miscompare (3.1); at attitude level, a bust bounded at 100 ft (VS) or 200 ft (ALT) and ending in an `AUTO` release (AP-10), with the provider's and the guidance computer's air-data response checks (9.11, ATTLAW2) |
| AP-9 | Uncommanded engage | A replayed request after a restart; **the software path that re-closes the clutch relay** | Maj, provisional (overpowerable servos keep it there) | AFC9: the line on `APCMD` at start is never acted on; no relay close while the switch is held (9.2) |
| AP-10 | Transient at an automatic release, from out-of-trim | A standing pitch force from a power or trim change, released by level 1, level 2 or the envelope monitor; at attitude level also by a law input lost for 1 s and by the provider's bounds (9.11) | Haz until D8's answer is measured | D8 ruled (b): `AP TRIM`, a caution, so the pilot trims before a release can bite (9.9, APTRIM1); not credited until FGCDISC's stick-force measurement. Residual: a release within about 11 to 20 s of a power or trim change (the 3 s filter and the 10 s hold, longer for a change near the limit), or within about 20 s of an engage (the 10 s settle first); a standing effort below the 5% limit, never announced (a release just under it is about 5 deg nose up at 4 s on the SR22); a change made during a sustained turn, announced only after the rollout; and an inner loop that cannot sense its effort (no elevator output: elevon, V-tail), which has no AP TRIM, logged only. AP-10 credits AP TRIM only where the effort is sensed |
| AP-12 | Autopilot engaged with its monitor lost (7.3) | An attitude or air-data input old or bad | Maj, provided the caution stays up as long as the condition | `AP MISTRACK` "Monitor lost"; the pilot as the remaining detection |

ATTSEAM1 changes no severity, with Safety and Compliance's condition on AP-8. It adds the
attitude-level mechanisms to AP-1, AP-2, AP-5, AP-8 and AP-10,
and its mitigations (9.11) are credited only with their tests in ATTKEYS1 and ATTLAW2. Safety and
Compliance reviews both on fix-gateway#757's PR.

There is no AP-11. Safety and Compliance listed the not-independent monitor as AP-11 only so it
would not be lost, and asked for it to be folded into AP-2, where it now is.

No row credits a mitigation without its test (FHA section 1). The rows go in with FGCMON at the
latest, with Safety and Compliance as reviewer.

## 15. Decisions for Bill

None of these is needed to merge this brief. Each is asked by the build row that needs it, as a
card on that row's issue, with this section as the record.

| # | Decision | Recommendation | Asked by |
|---|---|---|---|
| D1 | Carry the inner-loop boundary on the bus as `ILCMD` and six `IL*` keys? (A FIX-key change) | Yes: the inner loop is a box, and a later inner loop of our own talks over CAN-FIX | FGC1 |
| D2 | What vertical mode does AP engage in? | `VS` at the current rate, synced to `VSSEL`: the least disturbance, and an acceptable basic mode (4.2) | SITLAP1 |
| D3 | Widen `APCAPS` against an ArduPlane as stage 1 does? | Yes, exactly per section 6's table | SITLAP1 |
| D4 | What does NAV mean under an external navigator (`GPSSRC` 1)? | Fly its needle, no turn anticipation of ours, annunciated `GPS` (4.5) | SITLNAV1 |
| D5 | The safety cues: LVL engaging the autopilot; the bank limit; the capture overshoot budget; the verification windows; the 1 s command-loss timeout; the CAS levels for `AP MISTRACK` (caution), `AP MISCOMPARE` and `AP LIMIT` (warning) | As proposed in sections 4.3, 4.4, 4.6, 7.2, 9.5, 9.6. The 1 s timeout now sits in the clutch driver (9.5) | SITLAP1 (LVL, bank, capture), FGCMON (the rest) |
| D6 | Retire AFC7's direct state writing once the guidance computer flies both stages? | Yes: one live writer, and AFC7's drone modes reach the pilot through the guidance computer as foreign modes | FGCSRC |
| D7 | Keep ArduPlane, or build our own inner loop? | **Ruled 2026-12-25: build our own now**, pitch first, simulator only, judged like for like against ArduPlane pitch-only (section 11, `doc/own_inner_loop.md`) | ILOOP1 (fix-gateway#720) |
| D8 | How is out-of-trim at an automatic release handled: an auto-trim servo, out-of-trim sensing with an `AP TRIM` caution, or a stated unbounded transient for a first slice? | Out-of-trim sensing with the caution (9.9). **Ruled (b)**, Bill, 2026-12-25 (fix-gateway#718); built by APTRIM1 | FGCDISC; asked by APTRIM1 |
| D9 | Move the inner-loop seam from targets to commanded pitch and bank? | **Ruled 2026-12-26: yes**, "and leave room for future optional throttle control" (Bill, in session). It amends D1's vocabulary, not its principle. Section 3.6; the design record is ATTSEAM1 (fix-gateway#757), with section 9.11 | ATTX1 (the first slice), ATTSEAM1 |
| D10 | Mint `ILPCMD` and `ILRCMD`, and reserve `ILTCMD` and `ILYCMD` in frozen decision (g)? (A FIX-key change) | **Ruled 2026-12-26: yes**, as the card's accept label: `ILPCMD` and `ILRCMD` are minted, and frozen decision (g) stands in the card's words (accepted for Bill in session, "Go with your recommendations"; AER-9084). The 0.3 s tol and the provider's bounds stay D5 proposals | ATTSEAM1, by card |

The scope ruling the backlog item names (Bill deferred the guidance computer to its own brief) is
this document.

## 16. Sources

- AFC8 and AFC8b: `makerplane/briefs/afc8_arduplane_sitl_xplane_spike.md` (maos-workspace), its
  "Recommendation for the guidance-computer brief" and "AFC8b: the live run"; evidence in
  `makerplane/briefs/afc8_evidence/`.
- The control-head plan: `makerplane/briefs/autopilot_control_head_plan.md`, sections 3, 5.2,
  5.5, 5.6, 5.6a, 5.7 and 6.
- Crew alerting: `makerplane/briefs/crew_alerting.md`, sections 10 and 11.
- This repo: `doc/autopilot_keys.md`; `src/fixgw/autopilot.py`; `src/fixgw/autopilot_names.py`;
  `src/fixgw/plugins/mavlink/autopilot.py` (at `dc4f52d`, before FGCSRC);
  `src/fixgw/database/writers.yaml`;
  `doc/key_writers.md` ("Writers by class"); `doc/flightplan_keys.md` (`GPSSRC`, `FPLXTK`).
- The FHA: pyEfis `docs/safety/fha_avionics_stack.md`, edition 6, 2026-12-10.
- 14 CFR 25.1329, paragraphs (a), (h), (i), (j) and (l) (2025 edition, title 14 volume 1, in the
  maos-workspace FAA corpus).
- AC 25.1329-1C, Approval of Flight Guidance Systems, 2014-10-27: paragraphs 27a(5) and 27a(6)
  (page 14), 27b(1) (page 15), 27b(2) (page 16), 27b(3) (pages 16-17), 27b(4) and its Note (page
  17), 28a(1) (page 18), 30b (page 21), 45d (page 28), 57a (page 41), 64g (pages 47-48), and the
  1 s recognition time for a hardover (page 77). The paragraphs Safety and Compliance's review
  added were re-read against the document for this revision. **Fetched from faa.gov for this brief; it is not in the maos-workspace
  corpus**, and should be added.
- AC 25.1329-1C Chg 2, 2026-02-13 (in the corpus), for 9.12: paragraphs 100b(3)(c) (page 77),
  101b(4)(d)4(bb) (page 84), 110a and 110b (page 88).
- AC 23-17C, Systems and Equipment Guide for Certification of Part 23 Airplanes and Airships,
  2011-11-17, the section on 23.1329: paragraphs 2b(1) and 2b(2) (page 253), 3b(3) and its NOTE
  (pages 255-256), 3b(4) (pages 256-258), 3f(3)(a) (page 259), and Figure 1's continuation, para b
  (page 261). **Fetched from faa.gov (`AC_23-17C.pdf`) for 9.12; it is not in the maos-workspace
  corpus.**
- Garmin AFMS 190-02291-02 Rev. 9, GFC 500 Autopilot in Textron 172 Series, section 2, page 2-1
  (static.garmin.com), for 9.12's comparison only.
- AC 23.1309-1E, Appendix 1, pages A1-6 and A1-7 (in the corpus).
- AC 23.1311-1C, paragraph 8.3.2 (in the corpus).
- ArduPilot `CODE_OF_CONDUCT.md`, Rev 1.0, last changed in commit 7ceb7c31, read 2026-12-18;
  ArduPilot's `mode_guided.cpp` as read in AFC8.
- Pilot-side support, from the corpus: FAA-H-8083-25C page 2-31, "managing the autopilot means
  knowing at all times which modes are engaged and which modes are armed to engage" (the FMA and
  the head-asks rule); FAA-H-8083-3C page 5-16, upset recovery step 1, "Disconnect the wing leveler
  or autopilot (if equipped) ... immediately" (the stick switch).
- Searched (the maos-workspace corpus, by "autopilot") and silent on design criteria for GA mode
  logic: the AIM (2026-07-09), which mentions autopilots only as consumers of AHRS and GPS data;
  FAA-H-8083-15B and FAA-H-8083-16B (its "Autopilot Modes" describes transport-category use, not
  design); FAA-H-8083-3C beyond upset recovery; 14 CFR 23.2500 and 23.2510, which are
  performance-based and do not mention an autopilot. AC 23.1311-1C is used only for its AHRS
  paragraph.
- The Garmin GFC 500 pilot's guide was not read for this brief. Where the text says "the GFC 500's
  behaviour" it is from the control-head plan and common pilot knowledge, and SITLAP1 checks it
  against the guide before building LVL and ROL.
