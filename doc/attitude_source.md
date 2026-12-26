# Attitude and heading from two sources, selected and compared (ATTSRC1)

Design record for backlog item ATTSRC1 (fix-gateway#694, AER-8919), capability
CAP-101, epic #325. Owner AVIONICS; Safety and Compliance reviews. **No production
code ships with it.** It extends MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md`
section 9.1, "Source selection for position, then attitude and air data", whose
decision (a) reserves `AHRSn*` for attitude and (f) puts attitude after position.
The position half is `doc/position_source.md` (SRC5a, #313).

Read against `dev` at `09a30237`. Second edition, folding in Safety and
Compliance's review of the first (fix-gateway#695, changes C1 to C6, and C7 from
their re-review). **Bill ruled on 2026-12-25** (card on AER-8919): he took all three
recommendations of section 8, on one condition, stated in section 8 and in the 9.1
block: an independent standby attitude display is installed. Section 9 is the 9.1 block, drafted for Architecture to open on
MAOS-DESIGN. Section 10 lists the build items.

Nothing in this stack is certified, approved or TSO'd. The documents cited below
are the published practice the proposal starts from, not a claim of compliance.

## 1. What the pilot sees

The airplane has two attitude sources: the EFIS's AHRS, and the ArduPilot flight
controller's. The EFIS's attitude is on the glass.

- **The EFIS's AHRS fails and flags itself.** Today the attitude goes red X, and
  the flight controller's attitude cannot be shown, because `ROLL`, `PITCH` and
  `HEAD` have no selector. With this design, if the flight controller's
  attitude has been running and healthy for at least 10 s, the glass changes to
  it within one update. If it has only just come up, it is offered instead, not
  taken (C7, section 3.3). A white advisory, "ATT SOURCE
  CHANGED", says so, and the source label reads "AHRS 2". When the EFIS's AHRS
  comes back, the glass does not move back on its own. A white "AHRS 1
  AVAILABLE" says it is back once it has agreed with AHRS 2 for 10 s, and the
  pilot moves it back with one press (C1).
- **The EFIS's AHRS drifts 8 deg in roll and its flags stay valid.** Today nothing
  annunciates, and only the pilot's scan of the standby catches it. With this
  design, about 3 s after the difference passes 6 deg, both sources stay where
  they are and an amber "ROLL MISCOMP" comes up. The pilot checks the standby and
  switches to the source that agrees with it, with one press. The gateway cannot
  tell which source is wrong, so it never picks one.

Both cases assume a standby attitude indicator in the primary field of view,
independent of the gateway: the FHA's assumptions A1 and A2. It is the third
opinion that tells the pilot which source is right, and AC 23.1311-1C para
8.3.2(d) makes it the condition for flying on one remaining AHRS (section 8, Q2).
This record does not replace it.

## 2. Inventory: who can give a second attitude, heading or position

`dev` at `09a30237`. The writer register is `src/fixgw/database/writers.yaml`
(rows `ROLL`, `PITCH`, `HEAD`). "Shares" means a sensor or failure in common
with another row.

### 2.1 Attitude and heading

| Source | Where it writes | Keys | Its sensor | Shares | Validity it reports |
|---|---|---|---|---|---|
| ArduPilot flight controller (`mavlink`, `ahrs: true`) | `plugins/mavlink/Mav.py:290-298` (`ATTITUDE`); `Mav.py:363-365` (`GLOBAL_POSITION_INT.hdg`) | `ROLL`, `PITCH`, `YAW`, `ROT`; `HEAD` | The controller's IMU and compass, fused by its EKF, which is GPS-aided | **Its own GPS slot** (the same EKF, `Mav.py:312`). **The inner loop's attitude** (`ILAROLL`/`ILAPITCH` come from the same `ATTITUDE` message, `Mav.py:299-300`). A second telemetry UART of the same unit is the same sensor | None: every write is good (register `quality: none`). `HEAD` was **true**, not magnetic, until ATTSRC2 (fix-gateway#724) added `MAGVAR`; it is now bad while `MAGVAR` is bad or failed |
| OnSpeed Gen2 (`onspeed`, `attitude: true`) | `plugins/onspeed/__init__.py:44` (the group, off by default), `:275-278` | `PITCH`, `ROLL` | OnSpeed's own IMU | None with the controller | None: "they go out good" (`:268-273`); `fail` on port loss. **No heading** |
| Stratux AHRS (`stratux`) | `plugins/stratux/__init__.py:263-267` | `PITCH`, `ROLL`, `HEAD`, `ALAT` | The Stratux AHRS board | **The Stratux's own GPS**: every attitude field is invalid without a fix (`:252-256`). That GPS is not a position slot (`doc/position_source.md`, "The sources") | Invalid fields are not written, so keys age old. `HEAD` reference unrecorded |
| BNO055 (`rpi_bno055`) | `plugins/rpi_bno055/__init__.py:84-86` | `HEAD`, `ROLL`, `PITCH` | One MEMS chip fusing gyro, accelerometer and magnetometer | None | Calibration status only; the thread dies silently |
| Dynon D10/D100 (`dynon`) | `plugins/dynon/__init__.py:64-73` | `PITCH`, `ROLL`, `HEAD` | The Dynon unit | None | None: no checksum |
| CAN-FIX node (`canfix`) | `config/canfix/map.yaml:38-39` (`PITCH`, `ROLL`), `:43` (`HEAD`, 0x185) | Any CAN-FIX AHRS; the compass puck for `HEAD` | Each node's own | **The bus.** The map takes these keys from any node, with no node filter, so two CAN-FIX units are two writers of one key (redundant lanes brief, Q3) | The sender's flags, passed through |
| X-Plane (`xplane`) | `config/connections/xplane.yaml:78` (data row 17) | `PITCH`, `ROLL`, `HEAD`, `MAGVAR` | **Simulated** | Every other sim source on the same simulator | None |
| FlightGear (`fgfs`) | `config/connections/fgfs/fix_fgfs.xml:65`, `:72`, `:79` | `PITCH`, `ROLL`, `HEAD` | **Simulated** | As X-Plane | None |
| Demo (`demo`) | `plugins/demo/__init__.py:72-73` | `PITCH`, `ROLL`, `HEAD` | **Simulated** (a recorded route) | Its recording | None |

The inner loop's attitude is not a display source, but it is compared: FGCMON's
`AP MISCOMPARE` compares `ILAROLL`/`ILAPITCH` (`plugins/mavlink/inner_loop.py:50`)
with `ROLL`/`PITCH` (`plugins/guidance/monitor.py:240-258`).

### 2.2 Position

Position already has slots. Its sources are `gpsd` (`plugins/gpsd/__init__.py:64`),
`mavlink` (`plugins/mavlink/__init__.py:72`), `navigator_adapter`
(`plugins/navigator_adapter/__init__.py:145`), `garmin_gnx375` (its header,
`plugins/garmin_gnx375/__init__.py:46`), and the sims `demo`
(`plugins/demo/__init__.py:423`), `xplane` (`plugins/xplane/__init__.py:783`) and
`fgfs` (`plugins/fgfs/__init__.py:424`). The shared failures:

- **mavlink's GPS is the controller's.** Its position slot and its attitude share
  the EKF, so a GPS fault can move both.
- **A gpsd receiver may be the controller's GPS on a second port.** Nothing in the
  config says so. Section 4 makes the installation say so.
- **The GNX 375's internal receiver** is independent of everything above.
- **The Stratux GPS** feeds its AHRS but writes no position slot.

### 2.3 What follows from the inventory

1. **The realistic pair is the ArduPilot controller with OnSpeed, Stratux, or a
   CAN-FIX AHRS.** Their sensors are separate. The redundant lanes brief
   (maos-workspace `makerplane/briefs/redundant_lanes.md` section 6) recommends
   controller with OnSpeed.
2. **Heading has fewer sources than attitude.** OnSpeed has none, and the puck has
   only heading. So heading needs its own selector (section 3.2).
3. **mavlink's `HEAD` is true, every other source's is magnetic.** Comparing them
   as they stand would report the magnetic variation as a miscompare: about
   12 deg where the X-Plane bench flies (xp3 read back 36.5 deg true against
   24.9 deg magnetic). This must be fixed before the heading comparison
   (section 10, ATTSRC2). ATTSRC2 (fix-gateway#724) fixed it: mavlink now
   writes the true heading plus `MAGVAR`.
4. **No attitude source reports a meaningful validity flag** except CAN-FIX and,
   by going silent, Stratux. Automatic selection can act only on what the flags
   say (old, bad, failed, never written). A source that fails without saying so
   is caught only by the comparison.

## 3. Slots and selectors

This follows the position pattern exactly. Roadmap 9.1, decisions (a) to (g),
apply as written, with "attitude" for "position".

### 3.1 The attitude group

| Key | Meaning | Writer |
|---|---|---|
| `AHRSnPITCH`, `AHRSnROLL` (*n* 1-3) | Slot *n*'s pitch and roll, in `PITCH`'s and `ROLL`'s units, range and `tol` | The one source whose config names slot *n* (`ahrs_slot`) |
| `AHRSnALAT`, `AHRSnROT`, `AHRSnYAW`, `AHRSnALONG`, `AHRSnANORM` | Slot *n*'s copy of each attitude-group key a source writes | Same source |
| `ATTSRC` | `int` 0-3, persisted. 0 automatic; 1-3 pins that slot | The panel or the installation; `state_persist` restores it |
| `ATTUSED` | `int` 0-3: the slot copied into the canonical keys; 0 until one is chosen | compute's attitude select, on change |
| `PITCH`, `ROLL`, `ALAT`, `ROT`, `YAW`, `ALONG`, `ANORM` | Unchanged meaning; now the selected slot's values, flags copied | compute's attitude select: **one writer each** |

The group moves together (decision (b)). Pitch and bank always come from one
unit. A slot that lacks a key fails that canonical key; it never borrows another
slot's value.

### 3.2 Heading: its own selector, the same slot numbers

| Key | Meaning | Writer |
|---|---|---|
| `AHRSnHEAD` | Slot *n*'s **magnetic** heading | The source of slot *n* |
| `HDGSRC` | `int` 0-3, persisted. 0 automatic; 1-3 pins | The panel or the installation |
| `HDGUSED` | `int` 0-3: the slot copied into `HEAD` | compute's heading select |
| `HEAD` | Unchanged | compute's heading select: **one writer** |

Slot *n* means one unit for both selectors. The controller in slot 1 writes
`AHRS1ROLL` and `AHRS1HEAD`; the puck in slot 3 writes only `AHRS3HEAD`. So a
controller attitude with a puck heading is `ATTSRC` 1, `HDGSRC` 3.

Two selectors are needed because heading and attitude do not always come from
the same box (section 2.3, item 2). The G1000 offers one selection per AHRS
(Garmin 190-00494-01 Rev. B, page 1-21: "AHRS1 Selects the #1 AHRS"). Here one
panel press writes `ATTSRC` and `HDGSRC` together wherever one slot carries both.
That press is pyEfis's to build, and its look is Bill's.

### 3.3 Automatic, and the select

compute's group `select` (`compute.py:936`, `groupSelect`) already does all of
this for position. The two new selects are config rows beside the position row
in `connections/compute.yaml`:

- **Healthy:** `PITCH` and `ROLL` (for heading, `HEAD`) written and not old, bad
  or failed. There is no fix type to test.
- **Priority** best first. Automatic moves **away** from an unhealthy slot in
  use at once, but **only to a slot healthy without a break for the whole settle
  window** of 10 s up to that moment (C7). A slot that became healthy while no
  slot was healthy, or less than 10 s before the move, is offered, not taken:
  "AHRS *n* AVAILABLE", and the pilot presses after checking the standby.
  Agreement cannot be the test here, because nothing healthy is left to agree
  with. The case it closes: two units on one bus brown out together, and the
  first to finish booting writes a still-converging attitude flagged good, while
  the comparator reads unavailable and so flags nothing. 10 s does not prove a
  filter has converged. It stops the select taking a unit in the seconds after
  boot, and ATTSRC4's log-only first flights measure how long each real source
  takes to settle after a restart, so the window can be sized on evidence.
- **Automatic never moves back on flags alone** (C1). No attitude source but
  CAN-FIX reports a meaningful validity flag (section 2.3, item 4). A unit that
  browned out and restarted its filter writes good flags while it is still
  converging. The position rule, "healthy for `settle` seconds", would put that
  attitude on the glass in IMC: selection of the misleading source, the lanes
  brief's LANE-1b, Catastrophic for attitude. So a better slot is offered, not
  taken. Once it has read **agree** against the slot in use (section 5) for the
  whole settle window of 10 s, a latched advisory "AHRS *n* AVAILABLE" says so.
  The pilot's one press moves the glass. While that pair reads unavailable or
  not independent, nothing is offered. The position select keeps its current
  rule. `groupSelect` gains an option for this: a return gate naming a verdict
  key (ATTSRC3).
- **No slot healthy:** the select holds the slot in use, whose own flags say why.
  A single-AHRS install behaves as it does today. That includes today's
  residual: a lone unit that restarts comes back on the glass on its flags
  alone, converging or not. It is not new here, and Safety and Compliance carry
  it against FHA row PFD-2 in the edition after ATTSRC4. The pilot's cue is the
  standby.
- Each change of `ATTUSED` or `HDGUSED` raises a latched advisory, as `POSCHG`
  does (`connections/cas.yaml`, `changed:`).
- **A miscompare never moves the selection** (section 8, Q1).

### 3.4 The sources

Each attitude source's config names `ahrs_slot`, 1 to 3, default 1: `mavlink`
(under `options`), `onspeed`, `stratux`, `rpi_bno055`, `dynon`, `demo`. The sims
write a slot through their key maps (`xplane.yaml` row 17 names `AHRS1PITCH`).

A CAN-FIX map row gains a `node:` filter, so two CAN-FIX units take two slots.
Without one, a row still takes any node, and two nodes on one slot are refused
as two writers. The first source to start takes the slot for the process
(`fixgw.position.claim_slot`, generalised in section 4).

## 4. Declaring a source simulated or dependent

A comparison between two copies of one measurement always agrees. So agreement
is evidence only between independent sources, and the comparator must know which
pairs are independent. It learns this at load, from the slot claims, and never
infers it from the data.

The claim (`claim_slot`, today `fixgw/position.py:64`) records three things for
each slot, attitude, heading and position alike:

| Field | Where it comes from | Default |
|---|---|---|
| `unit` | The device's own identity where it reports one (a CAN-FIX node id; for mavlink, the board uid in `AUTOPILOT_VERSION`, if ArduPilot fills it, to be confirmed in ATTSRC4), which wins over the config; otherwise the source's config: the name of the physical box | **Two slots from the same plugin class are one unit** unless each names a distinct `unit`. Independence is asserted, never defaulted (C3) |
| `simulated` | The plugin's class: `xplane`, `fgfs`, `demo` and `data_playback` are always simulated, and no config makes them real. A hardware plugin's config may set `simulated: true`, one way only. The bench profile sets it on `mavlink`, because ArduPilot SITL reaches the gateway through that class | false for a hardware plugin |
| `shares` | The source's config: other units it depends on (`shares: [fc1]` for a gpsd that is the controller's GPS on a second port) | none |

Two slots are **independent** only when neither is simulated, their units differ,
and neither names the other's unit in `shares`. These rules are built in:

- **A second connection to the same box is the same unit.** The lanes brief
  (section 6) names the realistic case: the flight controller's second telemetry
  UART on a second `mavlink` connection. Under the default above, those two
  slots are one unit until the installer names two units, and the board uid, if
  ArduPilot sends one, overrules a wrong name. The same applies to FGCMON
  (below), whose writer-name check has the same gap today.

- **A unit's own slots depend on each other.** mavlink's attitude and its position
  slot are one unit. The inner loop's attitude is the same unit as mavlink's slot.
- **Stratux's attitude depends on its GPS** (`stratux/__init__.py:252-256`). That
  matters only if a Stratux GPS ever becomes a position slot.

A pair that is not independent is reported as **not independent** (state 4,
section 5.3), never as agreeing. On the X-Plane bench every attitude source is
simulated (X-Plane itself, and ArduPilot SITL fed by X-Plane). So the bench
reads "not independent" on every axis, and a bench run can never show agreement.
To exercise the comparator on the bench, a session sets the bench-only override
`compare_simulated: true`. Every state it then publishes carries `bad`, so the
glass marks it as not for flight (roadmap AVI-HIL-2).

**FGCMON already asks this question, and answers it from the writer register.**
`guidance/computer.py:614-624` (`_independence`) refuses `AP` when the inner
loop's own plugin is among the writers of a monitored key. Under this design that
check reads the same claim record: AP is refused when the slot in `ATTUSED` is
the inner loop's unit. That is one rule, applied in two places.

## 5. The comparison

### 5.1 What is compared

- **Attitude and heading:** the slot in use against every other healthy,
  independent slot of the same axis.
- **Position:** the GPS slot in `POSUSED` against every other healthy,
  independent GPS slot.
- **Each axis publishes one verdict.** With three slots, it is a miscompare if the
  slot in use disagrees with any other. Nothing votes: voting a source out is
  `quorum`-like isolation, which is out of scope, and the redundant lanes brief
  (section 6) does not recommend it.

### 5.2 Time alignment and filtering

Sources update at different rates: in the register's `rate_hz` cells, mavlink 10,
onspeed 10, rpi_bno055 60, demo 5. Their transport delays differ too. Two
correct sources then disagree briefly whenever the attitude moves fast. The
replay (section 6) measured it: X-Plane's attitude at 5 Hz against ArduPlane
SITL's at about 2.5 Hz differs by up to **15.8 deg** for about 0.4 s on a roll
into a turn, with a median of 0.25 deg.

- **One tick, 5 Hz,** in a compute stage. Each source is sampled at its latest
  value, and only while it is fresh: written, and not old, bad or failed. For
  `ROLL` and `PITCH` that means within `tol` 300 ms.
- **Each source is averaged over the last 1 s of its own samples,** the same way
  for every source, before the difference is taken. Angles are unwrapped
  (heading, and roll past 180 deg).
- **No history crosses a gap.** A source that goes stale resets its average and
  its timers.
- **Persistence does most of the work** (replay section 1). The filter halves the
  worst transient and cuts raw trips without persistence from 16 to 4. The 2 s
  persistence alone removes every trip in this run. Both are kept: the filter
  makes the verdict depend less on each source's update rate, and persistence
  rides out turbulence and fast manoeuvres.

### 5.3 The verdict keys

One key per axis, each with a time-to-live and a "compare unavailable" state, as
CERT13c (#304) asks and the redundant lanes brief requires (section 6, condition
(b)).

| Key | Axis |
|---|---|
| `CMPPITCH` | Pitch |
| `CMPROLL` | Roll |
| `CMPHEAD` | Heading |
| `CMPPOS` | Horizontal position |

Each is `int` 0-4, `tol` 1000 ms, written every tick by its one writer, the
comparator stage:

| Value | State | When |
|---|---|---|
| 0 | none | Fewer than two slots of the axis are configured. Nothing to compare, nothing annunciated: a single-AHRS install looks as it does today |
| 1 | agree | At least one independent pair compared, and none over the threshold for its persistence |
| 2 | **miscompare** | The slot in use disagrees with another independent slot past the threshold for the persistence. Clears after 2 s back within it |
| 3 | unavailable | Two or more slots are configured, but no independent pair has fresh data now: a source old, bad, failed or unwritten, a power-up test not yet passed, or (heading) a bank past 20 deg with no verdict yet |
| 4 | not independent | Every other configured slot is dependent on the one in use, or simulated (section 4) |

**A dead comparator cannot read as agreement.** It stops writing, its keys age
old within 1 s, and the glass and CAS annunciate an old verdict as unavailable
**whatever the configuration** (C6). Only the comparator knows how many slots are
configured, and a dead one cannot say. So a single-AHRS install on the new
database whose comparator dies shows it, which is the honest answer. A key that
is **absent** (an older gateway) still shows nothing. A key that the database
holds but nothing ever wrote ages old from its creation, so a stage that never
loads also reads unavailable after 1 s.

**On the glass, 3 and 4 look the same:** "compare unavailable" (C6). In an
aircraft whose two slots are dependent, a second-UART install for example, 4
means the comparator protects nothing. Shown as nothing, it would look the same
as agree. The key keeps the two apart for logs and the bench.

**Agree draws nothing.** No green "COMPARE OK": a positive cue invites a lighter
scan of the standby, and a false agree would then cost more than a missed
detection.

**Power-up test** (redundant lanes brief, condition (b); CERT13c): at start, before
its first verdict, the stage runs the rule on a planted pair inside itself: an
offset just over each threshold and one just under. Until both give the expected
answer, every axis reads 3. The bus is never touched. It tests the rule's code,
not its wiring: a stage configured to read the wrong keys passes it. ATTSRC4
adds a load-time check that each compared key's writer matches its slot claim.

### 5.4 Thresholds and persistence, and their sources

| Axis | Miscompare when | Persistence | Source |
|---|---|---|---|
| Pitch | difference > 5 deg | 2 s | Threshold: Garmin G1000 Pilot's Guide for the Cessna Citation Mustang, 190-00494-01 Rev. B, Appendix A page A-2, "PIT MISCOMP: Difference in pitch sensors is > 5º". Persistence: the guide states none. 2 s is FGCMON's shipped `AP MISCOMPARE` persistence, a decision D5 cue (`doc/flight_guidance.md` section 9.6 item 2; `monitor.py:65`), not a published figure |
| Roll | difference > 6 deg | 2 s | Threshold: same page, "ROLL MISCOMP: Difference in roll sensors is > 6º". Persistence as pitch |
| Heading | difference > 6 deg + half the bank; no alert past 20 deg of bank | 60 s; 120 s if the bank passed 6 deg during it | AC 23.1311-1C (2011-11-17) para 8.8.4a (1) to (5): "6 degrees plus one half of the bank angle ... The alert function can be disabled at a bank angle greater than 20 degrees ... An alert is provided if the condition exceeds 60 seconds, but it allows two minutes for a turn error". The G1000 guide's figure (> 6 deg, page A-2) is the level-flight case of it |
| Position | horizontal distance > the sum of the two slots' 95% horizontal accuracy (`GPSnACCURACY_HORIZ`), **only where each writer states its figure is a 95% radius** | 10 s | **No published threshold found.** AC 20-138D with Changes 1 and 2 recommends "cross-checks of GNSS sensor data against independent position sources" (para at corpus line 1264, again at 4180) and gives no number. The rule is derived, not published: past the sum of two 95% radii, at least one receiver is outside its own figure. 10 s is the select's settle time, not from a source. Unavailable while either slot reports no accuracy, or reports one of unstated confidence (C5) |

**Which accuracy figures are 95% today: none** (C5). The rule is sound only if each
figure is a 95% radius. A one-sigma figure taken as 95% makes the sum too tight,
which is a nuisance caution (the lanes brief's condition (c)). An inflated figure
hides a real divergence. The writer register's datum cells for `GPS1ACCURACY_HORIZ`
say:

| Writer | Its statistic | Where it is stated |
|---|---|---|
| `gpsd` | Unknown: TPV `eph`, else the radius of `epx` and `epy`; gpsd 3.25's gpsd_json(5) calls the certainty of all three unknown, "guessed to be 95 %, may be 50 %, one or two sigma" | `plugins/gpsd/__init__.py:109-116`; register datum cell |
| `mavlink` | Unstated: `GPS_RAW_INT.h_acc`, unscaled. MAVLink names no statistic; ArduPilot names one-sigma where it sends and RMS where it stores, and passes u-blox hAcc through; SITL sends a constant 300 mm | `plugins/mavlink/Mav.py:335-342`; register datum cell (ACC2) |
| `demo` | A constant 30 ft | register datum cell |
| `navigator_adapter`, `garmin_gnx375`, `xplane`, `fgfs` | No accuracy written | the register's writer list |

So under this rule `CMPPOS` reads unavailable on every shipped source. It
becomes useful only once a receiver's writer states a 95% figure with its source,
for example a GNX 375 HFOM if its interface documents one. That is ATTSRC5's
precondition, and the number is Bill's to rule then, not now.

**Sources searched for the attitude and heading figures:** AC 23.1311-1C (para 8.3.2
asks for "an AHRS with appropriate comparator", with no figure; 8.8.4 is the heading
comparator above); AC 25-11B (it names comparator alerts, line 1432, with no figure);
AC 25.1329-1C with Change 2 and AC 23.1309-1E (no comparator figures). The G1000
guide was fetched from `static.garmin.com` for this record and is not in the corpus,
being Garmin's copyright. TSO-C4c and SAE AS8001 (attitude accuracy) were not read;
they are paywalled.

**Air data is the next stage, and its sources are already found:** the G1000's
"ALT MISCOMP > 200 ft" and its IAS rule (page A-2), and AC 20-138D's ±100 ft
altitude comparator note (corpus line 6115). They are noted for the ADCn record,
not proposed here.

### 5.5 Where it runs

The comparator is a new compute stage in fix-gateway, so it is engine state on the
bus (roadmap section 9). pyEfis displays the four keys and never compares. The
rule itself lives in one small module, `fixgw.compare`: the average, the
persistence, the states and the power-up test. Its three users supply their own
inputs (section 7).

## 6. Evidence: a planted attitude offset, replayed

`doc/evidence/aer-8919-attsrc1/`: `replay.py` implements sections 5.2 to 5.4 alone,
with no fixgw import, and `results.md` is its output.

**Input.** FGCMON's X-Plane run xp3 (`doc/evidence/aer-8623-fgcmon/xplane/xp3/keys.csv.gz`).
That is 30.2 minutes of coupled flight in the SR22 in wind 270/15 and region
turbulence 0.3, across HDG, VS, ALT and NAV, with banks to 23.9 deg. Source a is
X-Plane's attitude. Source b is ArduPlane SITL's own EKF estimate, `ILAROLL` and
`ILAPITCH`.

**What this pair can and cannot show.** Both come from one simulator, so they are
not independent, and section 4 would mark them so. For the replay they are
treated as independent on purpose. They carry the real differences of filter,
update rate, delay and turbulence, which is what makes nuisance trips. They do
not carry real sensor error. The run has no second heading source, so heading b
is a stand-in: `HEAD` 0.6 s late, plus seeded noise of 0.5 deg.

| Case | Result |
|---|---|
| Normal flight, 30 min, no plant | **No miscompare on any axis.** Worst filtered roll difference 7.5 deg; the longest it stayed over 6 deg was 0.6 s, against 2 s needed |
| Roll +7 deg step, level | Caught 3.0 s after the plant |
| Roll drift 0 to 8 deg over 60 s (the lanes brief's case 2) | Caught 3.0 s after it passed 6 deg |
| Pitch +6 deg step, level | Caught 2.9 s after the plant |
| Roll +7 deg step during a 23 deg bank turn | Caught 3.1 s after the plant |
| Roll +4 deg bias, under the threshold | **Not caught.** A bias under 6 deg is left to the pilot's standby cross-check, as today |
| Heading +10 deg step, level (stand-in b) | Caught at 60.6 s, as the AC allows |
| Heading +10 deg through repeated turns (stand-in b) | **Not caught** while the turns continue: the AC's turn allowance and its 20 deg cut-off reset it each time |
| Heading +10 deg through the last turns into straight flight (stand-in b) | Caught 123 s after the last turn ended (the two-minute turn allowance) |
| Source b old for 5 s | "Unavailable" on every tick of the gap, never "agree" |
| The same flight, declared dependent | "Not independent" on every tick, the planted roll step included |

**Not shown.** No real two-sensor flight data exists for this aircraft. The
heading cases are synthetic. Position is not replayed: no recorded run has two
position slots.

## 7. One comparison rule, not three

| User | Source a | Source b | Its own key and CAS line | Level |
|---|---|---|---|---|
| This record | The slot in use | Every other independent slot | `CMPPITCH`, `CMPROLL`, `CMPHEAD`, `CMPPOS`; "PIT MISCOMP", "ROLL MISCOMP", "HDG MISCOMP", "GPS MISCOMP" | Caution (Q3) |
| FGCMON `AP MISCOMPARE` (#621) | `ROLL`, `PITCH` | The inner loop's `ILAROLL`, `ILAPITCH` | `APMISCMP`; "AP MISCOMPARE", "HANDS ON THE CONTROLS" | Warning (D5): the autopilot is steering on its own |
| Cross-lane, CERT13c (#304) | This lane's canonical keys | The peer lane's lane-tagged copies, one version older accepted | CERT13c's keys, per axis | Bill's, under CERT13c |

All three use `fixgw.compare`: the same average, the same persistence logic,
the same states and the same power-up test. Each user has **its own threshold
row** (C4). The rule is shared, not the numbers:

| User | Pitch | Roll | Heading | Persistence | Why |
|---|---|---|---|---|---|
| This record | 5 deg | 6 deg | AC 23.1311-1C 8.8.4a | 2 s; heading 60 s / 120 s | A display comparator between two AHRS: the G1000's case |
| FGCMON `AP MISCOMPARE` | 5 deg | **5 deg, unchanged** | - | 2 s | A coupled autopilot steering on its own attitude, ruled at 5 deg under D5 (`monitor.py:64`). The G1000 figure is for a display pair, and no nuisance evidence asks to loosen it: xp3 trips at neither value |
| CERT13c | Bill's, under CERT13c | | | | |

- FGCMON's altitude-datum drift (100 ft, `monitor.py:66`) is the inner loop's own
  and stays in guidance.
- **One fault, two lines.** When the flight controller is an AHRS slot and the
  autopilot is engaged, one bad attitude source can raise both "ROLL MISCOMP" and
  "AP MISCOMPARE". CAS shows both, because they say different things: one says
  the glass disagrees with another source, the other says the autopilot is
  steering on a disagreeing one. The warning ranks first.
- **A lane is a unit.** A cross-lane peer is a source whose `unit` is the other
  lane, so section 4's independence test covers lanes too. Lanes sharing the
  compass puck are not independent for heading, which is the brief's FHA row
  PFD-8 note.

## 8. Questions for Bill, and his ruling

**Ruled 2026-12-25** (Bill, in an interactive session, recorded on the card on
AER-8919). He took all three recommendations below:
- Q1: the source in use stays on the glass, with an amber miscompare.
- Q2: the glass moves away automatically on a reported failure, and back only by
  the pilot's press.
- Q3: the levels as recommended.

**Condition of the ruling.** It holds only where a standby attitude display is
installed that is independent of the gateway, as section 1 assumes. That includes
keeping the autopilot engaged with a caution when it and the display share one
source (Q2's side effect). **An aircraft without that standby is not covered by
this ruling.** Its selection and alerting would need their own ruling.

**Q1. Two sources disagree and neither reports a fault. What does the pilot see,
and which stays on the glass?**
*Recommendation:* the source in use stays on the glass, and an amber caution names
the axis ("ROLL MISCOMP"). The label shows which source is in use ("AHRS 1").
Switching to the other is one press. The pilot checks the standby and flies the
source that agrees with it. Switching does not clear the caution: it stays up
until the two sources agree again. This rests on the independent standby
attitude of section 1 (FHA A1, A2), the only third opinion on board. *Why:*
with two sources, nothing on board can tell which is wrong. Safety and Compliance accepted pilot arbitration against the
standby, without automatic isolation, in the redundant lanes brief (section 6,
AER-5947). The G1000 also annunciates a miscompare in a window of its own and
gives the pilot the AHRS1 and AHRS2 softkeys to switch (Garmin 190-00494-01,
pages A-2 and A-3). A drift sitting at the threshold will cycle an unlatched
caution every few seconds. A minimum on-time for the caution is a look question
for Bill, with ATTSRC7.

**Q2. Is attitude switched automatically on a failure, as position is, or by the
pilot?**
*Recommendation:* **away** automatically, but only on a failure the source itself
reports (old, bad, failed or silent), only to a source that has been healthy for
the last 10 s (C7), and with a latched advisory "ATT SOURCE CHANGED". A source
that has only just come up is offered, not taken. **Back** only by the pilot's press, offered by "AHRS *n* AVAILABLE"
once the returning source has agreed for 10 s (section 3.3, C1). The pilot's pin
always wins, and a miscompare never switches anything. *Why:* AC 23.1311-1C para
8.3.2(d) asks that an AHRS failure "be annunciated to the pilot, and the pilot
must be able to select the non-failed AHRS". The G1000 "may make some sensor
selections automatically" on certain failures (page A-3). Automatic replaces a
red X with an attitude that was already running within one update. Taking a
source on flags alone, on the way back or onto one that has just booted, could
put a still-converging attitude, flagged good, on the glass.

*Side effect:* if automatic lands on the flight controller's own attitude while
the autopilot is engaged, the autopilot and the glass steer and show one EKF, and
`AP MISCOMPARE` has nothing independent to compare. The rest of para 8.3.2(d)
covers this case: it "may be acceptable ... to drive both the autopilot and the
PFD from a single AHRS as long as an AHRS independent attitude display ... is
located in the primary maximum field of view", and "For aircraft that do not have
an independent attitude indicator, when one AHRS fails, the autopilot should be
manually or automatically disengaged." Recommendation, **on the condition that
the independent standby of section 1 is installed** (FHA A1, A2):
- The autopilot stays engaged, because disengaging changes nothing about what it
  senses.
- A caution, "AP MON NOT INDEPENDENT", stays up for as long as the condition
  holds. It cannot be acknowledged away.
- The user documentation gives the procedure: cross-check the standby, and be
  ready to disconnect (ATTSRC4, beside the miscompare procedure).

This is the same check FGCMON already makes at engage (section 4).

**Q3. The levels.**
*Recommendation:*
- A miscompare is a **caution**, unlatched, clearing 2 s after the sources agree
  again.
- "Compare unavailable" is an **advisory**. It shows wherever two sources are
  configured, for not independent (4) as well as unavailable (3), and wherever a
  verdict key has gone old, whatever the configuration (C6).
- A source change, and "AHRS *n* AVAILABLE", are **advisories**, latched until
  acknowledged.
- "AP MON NOT INDEPENDENT" is a **caution** (Q2).
- `AP MISCOMPARE` stays a **warning** at 5 deg on both axes, as D5 ruled (C4).
  Moving its roll trip would be a re-ruling of D5, and this record does not ask
  for one.
- Nothing locks the pilot out or switches anything (AER-6245).

The attitude and heading thresholds are section 5.4's. The position number is not
asked yet: no shipped receiver states a 95% figure (C5).

## 9. Draft 9.1 block (for Architecture to open on MAOS-DESIGN)

> **Source selection for attitude and heading, and source comparison
> (`AHRSn*`, `ATTSRC`, `ATTUSED`, `HDGSRC`, `HDGUSED`, `CMPPITCH`, `CMPROLL`,
> `CMPHEAD`, `CMPPOS`)** -- ruled 2026-12-25 (Bill, card on AER-8919, ATTSRC1,
> fix-gateway #694, taking the record's three recommendations; record fix-gateway
> `doc/attitude_source.md`; reviewed by Safety and Compliance, fix-gateway #695).
> **Condition:** the ruling holds only with a standby attitude display installed
> that is independent of the gateway, including keeping the autopilot engaged with
> a caution when it and the display share one source. An aircraft without that
> standby is not covered. Decision (f) of
> "Source selection for position" puts attitude second; this is that stage, on
> decisions (a) to (g) unchanged.
>
> | Key | Meaning | Writer / derivation |
> |---|---|---|
> | `AHRSnPITCH`, `AHRSnROLL`, `AHRSnALAT`, `AHRSnROT`, `AHRSnYAW`, `AHRSnALONG`, `AHRSnANORM` (*n* 1-3) | Slot *n*'s attitude-group keys, in the canonical key's units, range and flags | The one attitude source whose config names slot *n* (`ahrs_slot`): **one writer per slot, by configuration** |
> | `AHRSnHEAD` (*n* 1-3) | Slot *n*'s magnetic heading | Same source, or a heading-only unit (the compass puck) in its own slot |
> | `ATTSRC`, `HDGSRC` | `int` 0-3, persisted. 0 automatic; 1-3 pins | The panel and the installation (pilot settings) |
> | `ATTUSED`, `HDGUSED` | `int` 0-3: the slot copied; 0 none yet | compute's attitude and heading selects: **one writer each** |
> | `PITCH`, `ROLL`, `ALAT`, `ROT`, `YAW`, `ALONG`, `ANORM`; `HEAD` | Unchanged meaning; the selected slot's values, flags copied | compute's selects: **one writer each** |
> | `CMPPITCH`, `CMPROLL`, `CMPHEAD`, `CMPPOS` | `int` 0-4, `tol` 1000: 0 none configured, 1 agree, 2 miscompare, 3 unavailable, 4 not independent | compute's comparator stage (`fixgw.compare`): **one writer each** |
>
> **Frozen decisions.** (b), (e) and the `AP MISCOMPARE` clause of (d) are Bill's
> three answers of 2026-12-25 (card `d08f8fa5`), under the condition above. (a),
> (c), (f) and the rest of (d) are this record's drafting, reviewed by Safety and
> Compliance, and the builder's to confirm or bring back, as in the position
> block (MAOS-DESIGN#63 carries the same split):
> - (a) Heading has its own selector on the attitude slots' numbers.
> - (b) Automatic selection moves away only on the in-use source's own failure
>   flags, never on a miscompare, and only to a slot healthy for the settle
>   window; a slot healthy for less is offered, not taken. It moves back only by
>   the pilot, offered once the returning slot has agreed for the settle time
>   (Q2).
> - (c) Independence is declared at load, never inferred: `unit`, with the
>   device's own identity winning and one plugin class one unit by default;
>   `simulated` by plugin class, or set one way in config. A dependent pair
>   reports 4, never 1.
> - (d) One comparison rule (`fixgw.compare`) for this record, FGCMON's
>   `AP MISCOMPARE` and CERT13c, with a threshold row per user. The record's
>   section 5.4 is this record's row, and `AP MISCOMPARE` keeps D5's (Q3).
> - (e) A miscompare annunciates and selects nothing (Q1).
> - (f) The verdict keys have a `tol`, a power-up test and an unavailable state.
>   An old verdict is annunciated as unavailable whatever the configuration, so a
>   dead comparator never reads as agreement.
>
> Version skew: a pyEfis that does not know `ATTUSED` or `CMP*` reads the
> canonical keys as before and shows no comparator. A new pyEfis on an older
> gateway finds `CMP*` absent and shows nothing, never "agree". A database
> without the `AHRSn` block, read by a new gateway, is a startup error naming the
> missing keys, as for position (decision (d) leaves no direct path).
> `HEAD` changes datum for mavlink installations only (true to magnetic, the
> catalogue's), through ATTSRC2.

## 10. Build items

Drafted for `BACKLOG.md`. Bill's answers are in (section 8). The rows need the 9.1
block first, except ATTSRC2. Each build item's user documentation states the
standby condition.

| Item | Size | What | Depends on |
|---|---|---|---|
| ATTSRC2 | S (defect) | mavlink writes `HEAD` magnetic (true + `MAGVAR`, `laws.py:55`'s sign), as the catalogue says, checked on SITL; and the register's mavlink `on_loss` cell "writes_zero" for `ROLL`, `PITCH` and `HEAD` is checked against `Mav.py:179-183`, whose comment says nothing is written at connect, and corrected | none |
| ATTSRC3 | M | The `AHRSn` database block and the attitude and heading selects; `ahrs_slot` in mavlink, onspeed, stratux, rpi_bno055, dynon and demo; the sims' key maps; `ATTSRC`/`HDGSRC` in `state_persist`; the source-change advisories; the register's `kind: slot` rows; `groupSelect`'s return gate, which offers a better slot instead of returning to it (section 3.3), its "AVAILABLE" advisory waiting on ATTSRC4's verdict; and its away rule, which takes only a slot healthy for the whole settle window and offers one healthy for less (C7). Tests pin two things: an away-offered slot stays offered after it passes 10 s healthy, so the select never takes it later on its own; and the away offer is not gated on a `CMP*` verdict (nothing healthy is left to compare with), unlike the return offer | the 9.1 block; ATTSRC2 for heading |
| ATTSRC3b | S | CAN-FIX map rows gain a `node:` filter, so two CAN-FIX units take two slots | ATTSRC3 |
| ATTSRC4 | M | `fixgw.compare` and the comparator stage for `CMPPITCH`, `CMPROLL` and `CMPHEAD`, with a threshold row per user; the slot claim's `unit` (device identity first, one plugin class one unit by default; confirm whether ArduPilot fills `AUTOPILOT_VERSION`'s uid), `simulated` (class, or one way in config) and `shares`; the power-up test and the load-time wiring check; the CAS lines; `replay.py` turned into its test against xp3; the user documentation: the miscompare procedure (check the standby, fly the source that agrees, one press to switch; switching does not clear the caution) and the "AP MON NOT INDEPENDENT" procedure (cross-check the standby, be ready to disconnect). The first flights run the comparator log-only, states recorded and no CAS line: the nuisance rate on real sensors, and each source's settle time after a restart, are measured before the cue is enabled | ATTSRC3 |
| ATTSRC5 | S | `CMPPOS` on the same module. Precondition: at least one receiver's writer states a 95% horizontal figure with its source (none does today, section 5.4); then Bill rules the number | ATTSRC4; a 95% figure |
| ATTSRC6 | S | guidance's `AP MISCOMPARE` moves onto `fixgw.compare` with its own row (5 deg on both axes, unchanged), and `_independence` reads the slot claims; "AP MON NOT INDEPENDENT", held while the condition holds, if Q2 is ruled so | ATTSRC4 |
| ATTSRC7 | M (pyEfis) | The glass: the source label; per axis, the caution and one "compare unavailable" for states 3 and 4 and for an old key; nothing drawn for agree; the "AVAILABLE" offer and the one-press switch writing `ATTSRC` and `HDGSRC`. The look, and a minimum on-time for the caution, are Bill's | ATTSRC4 |

CERT13c (#304) changes scope: its comparator becomes a user of `fixgw.compare`,
and its peer lane a `unit`. Its own definition of done is otherwise unchanged.

Out of scope, as the item says: air data (`ADCn*`, the next stage), blending
sources, and `quorum`.

**Flagged, not analysed:** the flight controller's EKF and the Stratux AHRS both
lean on GPS. Jamming is visible: Stratux goes silent, and the compare reads
unavailable. Whether spoofing could bias two GPS-aided attitudes alike, so that
they agree while both are wrong, is not analysed here.

**FHA credit is not taken here.** Safety and Compliance writes the FHA edition
once ATTSRC4 lands with its tests (their review of #695).
