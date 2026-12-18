# Flight guidance computer: GA mode logic and the flight director over a swappable inner loop (BRF33)

**Status:** design brief, 2026-12-18, AVIONICS (AER-8406, backlog BRF33, fix-gateway#450).
Design only. Nothing here is built, and no key named here exists yet unless the text says it does.
**Safety and Compliance reviews** section 9 (disconnect and failsafe) and the FHA rows in section 14.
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
   clutch power, a master switch, servos a pilot can overpower, and release on loss of commands at
   two levels. No servo moves an aircraft before all four are shown on a bench. A misbehaving
   autopilot on a healthy link is caught by a monitor that compares the command with the airplane's
   response on the EFIS's own sensors, and by envelope limits that do not trust the command.
8. **ArduPlane is the inner loop for the SITL stage** (SITLAP1, SITLNAV1). Its code of conduct
   says it is not for manned aircraft, which is not a licence limit but does mean no upstream
   support (section 10). Whether to replace it with our own inner loop is a later decision for
   Bill, at the real-servo stage, against AFC8b's numbers (section 11).

## 2. Where it runs

- **A fix-gateway plugin**, `src/fixgw/plugins/guidance/`, with `connections/guidance.yaml`, off
  by default like every autopilot source. The control-head plan named this home (section 5.6,
  "a fix-gateway plugin that implements the mode logic and writes the same state and FD keys. The
  head and displays don't change").
- **It subclasses `fixgw.autopilot.Adapter`**, so it inherits the request channel (AFC9: one
  `"<seq> VERB"` line is one request, no replay at start), `APMSG`, and the disconnect latch with
  its cause (APDISC1: `PILOT` clears itself after `pilot_disc_s`, `AUTO` waits for the stick
  switch or `DISC`). It adds the mode logic, the laws and the monitor. The X-Plane and MAVLink
  sources are the precedent (`plugins/xplane/autopilot.py`, `plugins/mavlink/autopilot.py`).
- **It runs its laws at 10 Hz and sends inner-loop requests at 2 Hz.** 2 Hz is the rate AFC8 and
  AFC8b ramped targets at, and it gave the numbers in section 4. Each 2 Hz send also proves the
  guidance computer is alive (section 9, item 4).
- **Only the quorum leader commands**, as the MAVLink source does today
  (`plugins/mavlink/autopilot.py`, "Only the quorum leader commands the flight controller"). A
  follower runs the laws and the monitor silently, so a hand-over does not start from nothing. A
  network cut that makes two leaders makes two guidance computers command at once: that is FHA
  GW-6 (proposed in the FHA, section 8, entry "2026-12-11: two lanes, slice 1"), and it must be closed before two lanes
  fly servos (section 14, row AP-6).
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
  ArduPlane implementation converts: its own target is its own current altitude plus the
  indicated error, recomputed at every 2 Hz send. A pilot change to `BARO` during a capture then
  moves the target smoothly, which is what AC 25.1329-1C para 64g(2)(h) (page 48) asks of a capture.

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

### 3.3 Carried as keys (proposed; decision D1)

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

Each `IL*` state key has one writer, the inner-loop implementation; `ILCMD` has one, the guidance
computer. They are internal to the autopilot: no display reads them, and the register says so. The
alternative is an in-process interface (a Python class the MAVLink plugin registers), which costs
no keys and is quicker for SITLAP1, but cannot cross to a separate inner-loop box without being
redesigned as keys then. New keys need a roadmap 9.1 design-record block, which a session lands in
MAOS-DESIGN once D1 is ruled; the block text comes from this table.

### 3.4 The ArduPlane implementation

The MAVLink plugin implements the interface when `inner_loop: true` is set in
`connections/mavlink.yaml`. It then writes the `IL*` keys and no `AP*` state key (section 8).

| Interface | ArduPlane, per AFC8 and AFC8b |
|---|---|
| engage | GUIDED. The plugin never arms or disarms (AFC7b, Bill's ruling) |
| disengage | the release mode the failsafe work settles (section 9, item 4; SITLAP1 uses MANUAL, as AFC7 does) |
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

### 3.5 The test that the inner loop is swappable

The DoD's test is that a second inner loop could replace ArduPlane without touching the mode
logic, the FMA or the flight director. It is made concrete from the first build row:

- The guidance computer's unit tests run against a **stand-in inner loop**: a plain Python model
  (a first-order heading response at the bank limit, a rate-limited altitude) that writes the
  `IL*` keys. So a second implementation exists on day one, and every mode test passes on it.
- The same mode tests then run against ArduPlane SITL in the CI gate (row FGCCI). A test that
  passes on one and fails on the other has found something ArduPilot-specific that leaked across,
  or a law tuned to one airframe.
- A CI check fails if anything under `plugins/guidance/` imports `pymavlink` or names a MAVLink
  command, an ArduPilot mode or an ArduPilot parameter.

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
| `IAS` | `IAS`, with `ALT` armed | `IAS` at `IASSEL` | **not probed** | not in `APCAPS` until probed (4.7) |
| `LVL` | `LVL` / `LVL` | engage if off; `TRK` re-taken from the current track until the bank is under 3 deg; `VS 0`, then `ALT` | | never refused while the inner loop is engaged or can engage |
| `TRK` | | | | deferred (D6): not in `APCAPS` |
| `APR`, `VNAV` | | | | later stage (section 12): not in `APCAPS` |
| `FD` | `FDENG` | none | | until row FGCFD: not in `APCAPS` (section 5) |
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
- **With the flight director on**, the autopilot engages in the flight director's active modes,
  per para 27a(6) (page 14), once row FGCFD exists.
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
  so it is a setting of the inner loop's in `guidance.yaml`, measured per airframe; AFC8b's number
  is the SR22's under SITL.
- **The target never passes `ALTSEL`.** The `VS` request carries `ALTSEL` as its limit, so even a
  guidance computer that stops mid-capture leaves the inner loop holding `ALTSEL`, not climbing.
- **Overshoot budget: 50 ft** (proposal, D5). AFC8b's capture with no rate limit overshot 4.6 m
  (15 ft) and settled 3.3 m high; the exponential law should do better. SITLAP1 measures it.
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
- **Which navigator: decision D4.** The guidance computer reads the `GPSSRC` select outputs
  (`GPSCRS`, `XTRACK`), not `FPL*` directly, so NAV follows whichever navigator the HSI shows
  (`doc/flightplan_keys.md`, "GPSSRC"). With `GPSSRC` 0 it has the engine's arc and next-leg
  course. With `GPSSRC` 1, an external navigator, it has the desired track and cross-track only, so
  it flies the needle with no turn anticipation of its own: the external box sequences its own
  turns. The recommendation is to allow NAV under `GPSSRC` 1 on that basis and annunciate it as
  `GPS`. SITLNAV1 refuses NAV under `GPSSRC` 1 until this is ruled.
- **`VOR`** (a VOR radio on the HSI) uses the same law on the radio's course and deviation, with
  the deviation converted to a cross-track by distance where DME exists, and an angular law where
  it does not. It comes with the later stage (section 12), because its capture and station
  passage cases are the approach work's too.

### 4.6 LVL

The control-head plan, section 5.7: "LVL is one press, always. It ignores focus, needs no
confirmation, and works from any screen that has the head."

- **LVL engages the autopilot if it is off**, and flies wings level and zero vertical speed. The
  recommendation is the GFC 500's behaviour; it is a safety cue, so decision D5.
- Lateral: `TRK` re-taken from the current track at every 2 Hz send, so the inner loop is always
  asked for "no turn", until the bank is under 3 deg; then the track is held. Vertical: `VS 0`,
  then `ALT` at the altitude where the vertical speed passes zero.
- `LVL` stays annunciated on both axes until the pilot selects another mode.
- LVL is the one request accepted outside the engage envelope (4.2). From an unusual attitude the
  inner loop's own attitude controller does the recovery, within its roll and pitch limits; how
  well ArduPlane recovers from 60 deg of bank in the SR22 is not measured, so SITLAP1's "LVL from a
  bank" run is the first evidence.

### 4.7 IAS, and the throttle

`GUIDED_CHANGE_SPEED` was not probed in AFC8 or AFC8b. A bigger question sits under it:

**In every AFC8b segment ArduPlane held the throttle.** SITL drove X-Plane's throttle, and its
TECS controller traded pitch and power together (AFC8b: "SITL had the throttle at its trim (0.58)
within 1.3 s"). A GA installation has pitch and roll servos only; the pilot owns the throttle. Then
the inner loop can control height or speed with pitch, not both. VS and ALT with a fixed throttle
fly a speed that the power sets, and a VS climb at too little power slows toward the stall (section
9.7). None of AFC8b's VS or ALT numbers were taken that way.

So IAS stays out of `APCAPS`, and **row THR0 probes ArduPlane as a pitch-only inner loop** with
the throttle held where a pilot would set it, before SITLAP1's numbers are taken as the design's.
If ArduPlane's TECS cannot fly pitch-only cleanly, that is a driver for decision D7 (our own inner
loop), and the ArduPlane implementation stays a bench tool.

## 5. Flight director commands

- **With the autopilot engaged**, `FDROLL` and `FDPITCH` are the inner loop's commanded attitude
  (`ILROLL`, `ILPITCH`), so the bars show what the inner loop is actually steering, roll-out and
  all. A flight director that showed our own law's opinion while the inner loop flew something
  else would disagree with the airplane.
- **With the flight director on alone** (row FGCFD), the guidance computer computes the commands
  from its own laws: bank from the lateral target as a heading error times a gain, clamped to the
  bank limit; pitch from the vertical target as the current pitch plus the vertical speed error over
  the true airspeed, clamped to +/-15 deg. The same laws run while engaged, and the monitor compares
  them with the inner loop's commands (section 7.2): a large difference means one of them is wrong.
- **Until FGCFD lands**, `FDENG` follows `APENG`, `FD` is not in `APCAPS`, and the bars show only
  while the autopilot flies.
- **Stale is removed, not frozen**: `FDROLL`/`FDPITCH` keep their 1 s tol, and the guidance
  computer writes them only from fresh `IL*` keys. When the inner loop goes quiet the bars go
  (`doc/autopilot_keys.md`, "Stale is removed, not frozen").
- AC 25.1329-1C para 28a(1)(c) (page 18): "Failure of a selected FD should be clearly
  annunciated." A selected flight director whose commands go old shows the head's "no autopilot
  data" state, and `APMSG` says "FD: no command".

## 6. An honest `APCAPS`

`APCAPS` is the intersection of three lists, recomputed at every write:

1. **What the guidance computer has built and enabled** (per stage, below).
2. **What the inner loop says it can fly** (`ILCAPS`): `HDG` needs `HDG`; `NAV` needs `TRK`; `ALT`,
   `VS` and `LVL` need `ALT` and `VS`; `IAS` needs `IAS`.
3. **What the installation feeds**: `NAV` only with a navigator on the bus; nothing at all with
   `ILCAPS` old.

| Stage | `APCAPS` |
|---|---|
| 1 (SITLAP1) | `AP,LVL,HDG,ALT,VS,DISC` |
| 2 (SITLNAV1) | adds `NAV` |
| FGCFD | adds `FD` |
| THR0 passed, and IAS built | adds `IAS` |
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
estimates. This is what makes the check independent of the inner loop (section 9.6).

| Request | Expected within | Mistrack when |
|---|---|---|
| heading or track change > 5 deg | bank toward the target of at least half the limit within 5 s | bank the wrong way for 2 s, or no bank toward it after 5 s |
| heading or track hold | within 5 deg of the target | off by more than 10 deg for 10 s |
| vertical speed | within 30% or 200 fpm of the target (the larger) after 15 s | outside that for 10 s, or the wrong sign for 5 s |
| altitude hold | within 100 ft | more than 200 ft off for 5 s |
| any | the inner loop's commanded attitude within 5 deg of the FD law's (section 5), once FGCFD exists | more than 10 deg apart for 3 s |

The windows come from AFC8b: steady banks within 0.7 deg of the command, VS within 5% climbing and
14% descending with a scatter of about 72 fpm, altitude within 1.1 m in a hold, a 5.8 s lag. They
are proposals, tuned in SITLAP1 against the stand-in and SITL, and fixed by decision D5. A mistrack
gives `APMSG` and a CAS caution, `AP MISTRACK` (section 9.6). It does not disengage by itself: a
mistrack in turbulence is not a failure.

### 7.3 What the verification needs

The response check needs valid attitude, track and air data. With any of them old, bad or failed,
`AP` and every mode change are refused ("No attitude: AP not available"), and an engaged autopilot
gets the `AP MISTRACK` caution with "Monitor lost: attitude". The guidance computer does not
disengage the autopilot because its own monitor lost an input: the inner loop has its own sensors
and may be flying well, and the pilot decides.

## 8. Source selection

Today two sources write the autopilot state keys, one at a time per installation: X-Plane's
adapter (`sim: [xplane]`) and the MAVLink adapter (`writers: [mavlink]`) (`src/fixgw/database/
writers.yaml`, the `AP*` and `FD*` lines). The guidance computer is a third.

- **One autopilot source per installation, enforced at start.** `fixgw.autopilot.Adapter` gains a
  claim: the first source to open takes the state keys, and any other stays off with a log line
  naming the holder ("guidance: autopilot source off: mavlink already writes the autopilot keys").
  Today the rule is only a sentence in `doc/autopilot_keys.md` ("Turn on one autopilot source at a
  time"); the claim makes a second source a start-up error, not two writers fighting on the FMA.
- **With the guidance computer on, the MAVLink plugin is the inner loop, not a source.**
  `inner_loop: true` in `connections/mavlink.yaml` turns its AFC7 adapter off and its `IL*`
  implementation on. ArduPlane in a mode we did not set (the transmitter's switch, a failsafe) then
  reaches the pilot through the guidance computer: `ILENG` goes false with `ILMSG` "ArduPlane mode
  FBWA", and the guidance computer writes `APENG` false and an `AUTO` disconnect with that message.
- **With the guidance computer on, X-Plane's autopilot adapter is off**, and on the sim bench
  X-Plane's own autopilot is off too: that is AFC8b's external-controller session kind.
- **The register.** `guidance` joins `writers` for every `AP*` and `FD*` key, beside `mavlink`.
  Two live writers of one key is the debt the ARCHG3b check counts, and a compute `select` does not
  fit a whole autopilot. The proposal is an exclusive-source entry in the register (the claim
  above, named), which is Architecture's call under ORG-019. When AFC7's direct state writing is
  retired (decision D6), `guidance` is the only live writer again.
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
  servo power) through a latching relay, so the servos release whatever any software is doing:
  fix-gateway hung, pyEfis frozen, the inner loop wrong. Its shape is AFC6b's (fix-gateway#372),
  the bench servo item; this brief sets what it must do, not its wiring.
- **It is also an input to the inner loop**, so the cause reaches the pilot. With ArduPlane that is
  the RC channel APDISC1 already watches (`disc_switch_channel`, `RC_CHANNELS`, active at
  `disc_switch_pwm`), and the inner loop's own disengage on it. The disconnect alert then follows
  APDISC1 unchanged: a pilot disconnect is `PILOT`, a tone and a flashing `AP` for about five
  seconds; anything else is `AUTO` and waits for a second press of the same switch. That second
  press is exactly what AC 25.1329-1C para 27b(2)(b) names as the way to silence the warning.
- **Re-engaging after a switch press** needs the relay reset, which the next `AP` press does
  through the inner loop only after the switch is released. A switch held down keeps the servos
  released.

### 9.3 Layer 2: the master switch

A switch or a pullable breaker on the panel that removes power from the servos and the clutch
relay together. It is the backstop for a stuck switch or relay, and it is what AC 23.1309-1E
Appendix 1 (page A1-7) credits as "readily available in flight". It is installation hardware; the
build row checks that the servo wiring offers it (row FGCDISC).

### 9.4 Layer 3: servos a pilot can overpower

A slip clutch or torque limit on every servo, set so the pilot can overpower it by hand. It is a
requirement on whichever servo AFC6b chooses, and it is what the Appendix 1 row assumes. Hobby
servos fail it: they neither declutch nor slip (the control-head plan, section 5.6a). An override
must not leave a hazard when released (AC 25.1329-1C para 30b(2), page 21): the inner loop must not
wind up its integrators against a pilot holding the controls. ArduPlane's behaviour under a
sustained override is not measured; FGCDISC measures it on the bench servo.

### 9.5 Layer 4: release when commands stop

Two levels, so that losing either the guidance computer or the inner loop releases the servos:

1. **The inner loop releases when the guidance computer goes quiet.** The guidance computer sends
   at 2 Hz (section 2). An inner loop that has heard no `ILCMD` for **1 s** (proposal, D5)
   disengages and releases. Today ArduPlane in GUIDED holds its last target with **no timeout**
   (AFC8: "ALT hold, no commands for 120 s ... The targets have no timeout"). Its GCS failsafe
   (loss of the ground station's heartbeat) is the candidate mechanism, but its actions are
   drone actions (return home, glide, land), and none of them is "release the controls". So for
   ArduPlane this level is **not yet met**, and row FGCDISC must find or build it before a servo
   moves an aircraft. It is a driver for decision D7.
2. **The servos release when the inner loop goes quiet.** The servo, or the box that drives its
   clutch, releases when its own command stream stops for longer than a short timeout. That is a
   servo-side property, set in AFC6b; it covers an inner loop that hangs.

A dead fix-gateway is covered by level 1: the commands stop. A dead inner loop is covered by level
2. A running but wrong inner loop is covered by layers 1 and 2, the pilot's hands, and section 9.6.

### 9.6 An autopilot misbehaving on a healthy link

Crew alerting section 10: "CAS cannot see an autopilot misbehaving on a healthy link." This design
sees it three ways, and is honest about what is left:

1. **The response monitor** (section 7.2) compares each request with the airplane's response on
   the EFIS's sensors: a turn the wrong way, a runaway pitch, a heading request that is echoed but
   not flown. It raises `AP MISTRACK`, a caution.
2. **The attitude comparison.** The inner loop's own attitude (ArduPlane's `ATTITUDE` message) is
   compared with the EFIS's `ROLL` and `PITCH`. AFC8b measured agreement under 1 deg. A difference
   over 5 deg for 2 s means one of the two attitude sources is wrong, and the inner loop is
   steering on its own: a CAS warning, `AP MISCOMPARE`. AC 23.1311-1C para 8.3.2 asks that a
   single AHRS driving both the PFD and the autopilot be mitigated with a comparator; here the two
   have separate sensors, and this comparison is what makes that separation useful.
3. **The envelope monitor**, which does not trust the command at all: a bank over the limit plus
   10 deg, or a pitch outside +/-20 deg, for 2 s while engaged. This catches a guidance computer
   that is itself wrong, which the response monitor cannot, because it checks against the same
   command. The guidance computer then sends disengage and gives `AP MISCOMPARE`'s warning
   wording for an envelope exceedance, "AP LIMIT".

All three run in the same gateway as the guidance computer, so a gateway hang takes them with it
(FHA assumption A6, common cause). That case is the link-lost warning crew alerting already has
(`AP LINK LOST`) plus layer 4. And an inner loop that ignores a disengage can be stopped only by
the stick switch and the master switch, which is why those are hardware. The CAS entries are new
catalogue lines for crew alerting's owner, with their levels for Bill (D5); the warnings carry
"hands on the controls", which rests on layer 1 existing.

### 9.7 Speed

14 CFR 25.1329(h) asks for "a means ... to avoid excursions beyond an acceptable margin from the
speed range of the normal flight envelope", and AC 25.1329-1C para 57a (page 41) says why:
"reliance on flightcrew attentiveness to airspeed indications alone during FGS operation is not
adequate". With the pilot on the throttle (section 4.7), a VS climb at low power slows toward the
stall, and a VS descent at cruise power can pass the never-exceed speed. Row FGCSPD adds an
under- and over-speed protection to VS, ALT capture and IAS: a minimum and maximum speed from the
airframe's limits (the V-speeds the configurator already sets), an `APMSG` and caution as the
margin closes, and a reversion to a pitch that holds the limit speed. On the sim bench the
xplane-bench guards cover it meanwhile. No servo flies an aircraft without it.

### 9.8 The bench gate before any servo moves an aircraft

Row FGCDISC demonstrates, on the bench servo AFC6b provides and with ArduPlane (or its replacement)
driving it:

- the stick switch releases the servo with fix-gateway stopped, with pyEfis frozen, and with the
  inner loop hung;
- the master switch releases it;
- the servo is overpowered by hand at every position, and nothing jumps when the hand lets go;
- killing the guidance computer releases the servo within the level-1 timeout, and hanging the
  inner loop releases it within the level-2 timeout;
- every one of these shows the right `APDISC` cause on the FMA.

Until that row is done, the guidance computer drives SITL and simulators only, and its
`connections/guidance.yaml` says so in its header.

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

## 11. A later decision: our own inner loop (D7)

**The question, for Bill, at the real-servo stage (AFC6b) and the hardware choice, not now:** keep
ArduPlane as the inner loop, or build our own on its own microcontroller with its own IMU, behind
the interface in section 3.

What drives it:

- **No upstream support in a manned aircraft** (section 10).
- **Certification groundwork under ORG-016.** Our own inner loop can be written to a process from
  the start; ArduPilot's history cannot be.
- **A GA inner loop uses a small share of ArduPilot**: roll and pitch attitude hold, a heading or
  track capture at a bank limit, altitude and vertical speed on pitch, perhaps airspeed on pitch.
  No mission engine, no multicopter code, no arming logic, no RC. The rest is weight we would have
  to show is inert.
- **Release on command loss** (section 9.5): ArduPlane has no "release" failsafe today; ours would
  be designed around one.
- **Pitch-only control with the pilot's throttle** (section 4.7): if THR0 shows TECS does it
  poorly, ours would be built for it.
- **Per-airframe tuning**, which ArduPlane's AUTOTUNE does today: AFC8b found the stock gains far
  off (roll feed-forward 0.24 to 0.95, pitch 0.60 to 1.36) and AUTOTUNE fixed both axes in 3.9
  minutes. Ours would need a tuning method of comparable effort for a builder, which is real work.

**The yardstick.** Our inner loop replaces ArduPlane only when it matches AFC8b's numbers on the
same X-Plane bench session: steady bank within 0.7 deg of the command and no overshoot in the three
turns; VS within 5% climbing and 14% descending; an altitude hold within 1.1 m for 120 s; a lag no
worse than 5.8 s. **ArduPlane SITL stays the inner loop for SITLAP1 (fix-gateway#594) and SITLNAV1
(fix-gateway#595)** whatever is decided.

## 12. A later stage

Named here, designed in their own items, and not in `APCAPS` until then:

- **Coupled approaches (CAP-503):** `APR` with `LOC` and `GS` from a VOR/LOC radio, `GPS` and `GP`
  for LPV and LNAV/VNAV, back course (`BC`). They need the capture laws for a localizer's angular
  deviation, glidepath capture from below, the mode compatibility rules of AC 25.1329-1C para 31,
  and the approach phases the flight plan engine already annunciates. `VOR` NAV (4.5) comes with
  them.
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
| **FGC1** | M | The inner-loop interface and its first two implementations: the `IL*` keys (D1) or the in-process class; the stand-in inner loop for tests; the MAVLink plugin's `inner_loop: true` implementation (section 3.4); the one-source claim in `fixgw.autopilot.Adapter` (section 8); the import check of 3.5 | New keys `ILCMD` and six `IL*` state keys, each one writer, internal to the autopilot, with a roadmap 9.1 block; the MAVLink plugin gains a second role and writes no `AP*` key in it; `Adapter` gains a process-wide claim on the state keys | D1, this brief |
| **SITLAP1** (fix-gateway#594) | M | The `guidance` plugin, stage 1: AP, ROL, HDG, ALT, VS, capture, LVL, DISC; verification (7.1, 7.2 windows logged, not yet alerting); `APCAPS` stage 1; FD from the inner loop's commands; disengage on command loss and on the link going old. X-Plane bench session commanded only through the head's request path | A new live writer of the `AP*`, `FD*` and `APCAPS` keys under section 8's claim; an external writer of `VSSEL` (D2) with an `echo` cell; reads `HEADBUG`, `ALTSEL`, `VSSEL`, `MAGVAR`, `BARO` and the EFIS's attitude and air data | FGC1, D2, D3 |
| **FGCCI** | S | The SITL-only outer-loop CI gate: ArduPlane SITL on its own flight model, headless, in a fix-gateway CI job (about 10 minutes, AFC8). A scripted `APCMD` sequence (engage, two HDG turns, VS to a preselect with capture, ALT, LVL from a bank, DISC) with assertions on the state keys, the capture overshoot and each verification; the same sequence against the stand-in. The official SITL binary is fetched and pinned by hash, not vendored | CI only; no runtime change. Fetching the official binary in CI distributes nothing (section 10) | SITLAP1 |
| **THR0** | S | Spike: ArduPlane as a pitch-only inner loop with a fixed, pilot-set throttle, on SITL's model and then on the X-Plane bench: VS, ALT capture and hold, and `GUIDED_CHANGE_SPEED` for IAS. Report only | None; report in maos-workspace | SITLAP1 |
| **SITLNAV1** (fix-gateway#595) | M | NAV through the `GPSSRC` select outputs, the roll-steering law and turn lead, loss-of-guidance reversion | Reads `GPSCRS`, `XTRACK` and the engine's next-leg course; no new key | SITLAP1, D4 |
| **FGCMON** | M | The monitor as alerts: `AP MISTRACK`, `AP MISCOMPARE`, `AP LIMIT`, the envelope disengage, and "monitor lost" (sections 7.2, 7.3, 9.6) | New CAS catalogue entries (crew alerting); the guidance computer reads the inner loop's attitude (an `IL*` addition, or the MAVLink attitude keys behind the interface) | SITLAP1, D5 |
| **FGCFD** | S | The flight director alone: FD on with the autopilot off, commands from our own laws; the autopilot engaging into the FD's modes; `FD` into `APCAPS` | `FDENG` becomes independent of `APENG`; no new key | SITLAP1 |
| **FGCSPD** | M | Under- and over-speed protection in VS, capture and IAS, from the configured V-speeds (section 9.7) | Reads the V-speed configuration keys; new CAS entries | THR0, FGCMON |
| **FGCDISC** | M | The bench gate of section 9.8 on AFC6b's bench servo, including a release on command loss for the chosen inner loop | Hardware on the agents' bench; the inner loop's release mechanism; no FIX change expected | AFC6b (fix-gateway#372), FGCMON |
| **FGCSRC** | S | Retire AFC7's direct state writing once the guidance computer flies SITLAP1 and SITLNAV1 (D6), or keep it as a standalone drone-mode source | Removes `mavlink` from the `AP*` writers; the register's exclusive entry goes | SITLNAV1, D6 |

## 14. FHA rows for Safety and Compliance

pyEfis `docs/safety/fha_avionics_stack.md` (edition 6, 2026-12-10) has no autopilot row. These are
proposed for it, with severities for Safety and Compliance to set. The Appendix 1 rows to read are
on AC 23.1309-1E pages A1-6 and A1-7: "Autopilot" (loss: "Minor, with warning. Major, without
warning"; misleading or malfunction without warning: "Major, single axis and limited authority.
Hazardous, multiaxis and limited authority. Catastrophic, if authority is unlimited"), "Display of
flight guidance commands", and "Autopilot, inability to disengage with A/P disconnect switch". The
authority cells depend on AFC6b's servo torque limits, so they cannot be set before it.

| Row | Failure | Mechanisms | Mitigation proposed here |
|---|---|---|---|
| AP-1 | Loss of the autopilot, annunciated | Guidance computer stopped, inner loop or link lost, gateway hang | `AP LINK LOST` (crew alerting 10); `AUTO` disconnect; layer 4 |
| AP-1u | Loss of the autopilot, not annunciated | Disengaged with the alert never set; the FMA off the screen | APDISC1's latch from the source; the FMA is required (plan 5.5) |
| AP-2 | Uncommanded or wrong control: hardover, turn the wrong way, runaway pitch, a request echoed but not flown | Guidance computer bug; inner loop fault; a wrong attitude estimate in the inner loop | Response monitor, attitude comparison, envelope monitor (9.6); layers 1-3 |
| AP-3 | Unable to disengage with the disconnect switch | Relay or wiring fault; inner loop ignoring disengage | Master switch (9.3); overpowerable servos (9.4) |
| AP-4 | FMA shows a mode not being flown | Annunciating a request; a stale state shown as current | The head-asks rule; verification 7.1; stale removed (contract) |
| AP-5 | Flight director cue misleading | Bars from a stale or wrong command | Bars from the inner loop's own command; 1 s tol; FGCFD comparison |
| AP-6 | Two guidance computers command at once | Network partition giving two quorum leaders (proposed GW-6) | Leader-only commanding (section 2); GW-6 to close before two lanes fly servos |
| AP-7 | Speed excursion while coupled | VS or capture at the wrong power with the pilot on the throttle | FGCSPD (9.7) |
| AP-8 | Altitude bust at capture | Capture law late for the airframe's lag; `ALTSEL` changed mid-capture | Lag-led law, target never past `ALTSEL` (4.4) |
| AP-9 | Uncommanded engage | A replayed request after a restart | AFC9: the line on `APCMD` at start is never acted on |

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
| D5 | The safety cues: LVL engaging the autopilot; the bank limit; the capture overshoot budget; the verification windows; the 1 s command-loss timeout; the CAS levels for `AP MISTRACK` (caution), `AP MISCOMPARE` and `AP LIMIT` (warning) | As proposed in sections 4.3, 4.4, 4.6, 7.2, 9.5, 9.6 | SITLAP1 (LVL, bank, capture), FGCMON (the rest) |
| D6 | Retire AFC7's direct state writing once the guidance computer flies both stages? | Yes: one live writer, and AFC7's drone modes reach the pilot through the guidance computer as foreign modes | FGCSRC |
| D7 | Keep ArduPlane, or build our own inner loop? | Not now; at AFC6b, against AFC8b's numbers (section 11) | AFC6b's hardware choice |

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
  `src/fixgw/plugins/mavlink/autopilot.py`; `src/fixgw/database/writers.yaml`;
  `doc/key_writers.md` ("Writers by class"); `doc/flightplan_keys.md` (`GPSSRC`, `FPLXTK`).
- The FHA: pyEfis `docs/safety/fha_avionics_stack.md`, edition 6, 2026-12-10.
- 14 CFR 25.1329, paragraphs (a), (h), (i), (j) and (l) (2025 edition, title 14 volume 1, in the
  maos-workspace FAA corpus).
- AC 25.1329-1C, Approval of Flight Guidance Systems, 2014-10-27: paragraphs 27a(5) and 27a(6)
  (page 14), 27b(2) (page 16), 27b(3) (pages 16-17), 28a(1) (page 18), 30b (page 21), 57a (page
  41), 64g (pages 47-48). **Fetched from faa.gov for this brief; it is not in the maos-workspace
  corpus**, and should be added.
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
