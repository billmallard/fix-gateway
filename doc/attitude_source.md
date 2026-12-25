# Attitude and heading from two sources, selected and compared (ATTSRC1)

Design record for backlog item ATTSRC1 (fix-gateway#694, AER-8919), capability
CAP-101, epic #325. Owner AVIONICS; Safety and Compliance reviews. **No production
code ships with it.** It extends MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md`
section 9.1, "Source selection for position, then attitude and air data", whose
decision (a) reserves `AHRSn*` for attitude and (f) puts attitude after position.
The position half is `doc/position_source.md` (SRC5a, #313).

Read against `dev` at `09a30237`. Three questions are Bill's (section 8), each
with a recommendation. Until he rules, every number and level below is a
proposal. Section 9 is the 9.1 block, drafted for Architecture to open on
MAOS-DESIGN. Section 10 lists the build items.

Nothing in this stack is certified, approved or TSO'd. The documents cited below
are the published practice the proposal starts from, not a claim of compliance.

## 1. What the pilot sees

The airplane has two attitude sources: the EFIS's AHRS, and the ArduPilot flight
controller's. The EFIS's attitude is on the glass.

- **The EFIS's AHRS fails and flags itself.** Today the attitude goes red X, and
  the flight controller's attitude cannot be shown, because `ROLL`, `PITCH` and
  `HEAD` have no selector. With this design, the glass changes to the flight
  controller's attitude within one update. A white advisory, "ATT SOURCE
  CHANGED", says so, and the source label reads "AHRS 2".
- **The EFIS's AHRS drifts 8 deg in roll and its flags stay valid.** Today nothing
  annunciates, and only the pilot's scan of the standby catches it. With this
  design, about 3 s after the difference passes 6 deg, both sources stay where
  they are and an amber "ROLL MISCOMP" comes up. The pilot checks the standby and
  switches to the source that agrees with it, with one press. The gateway cannot
  tell which source is wrong, so it never picks one.

## 2. Inventory: who can give a second attitude, heading or position

`dev` at `09a30237`. The writer register is `src/fixgw/database/writers.yaml`
(rows `ROLL`, `PITCH`, `HEAD`). "Shares" means a sensor or failure in common
with another row.

### 2.1 Attitude and heading

| Source | Where it writes | Keys | Its sensor | Shares | Validity it reports |
|---|---|---|---|---|---|
| ArduPilot flight controller (`mavlink`, `ahrs: true`) | `plugins/mavlink/Mav.py:290-298` (`ATTITUDE`); `Mav.py:363-365` (`GLOBAL_POSITION_INT.hdg`) | `ROLL`, `PITCH`, `YAW`, `ROT`; `HEAD` | The controller's IMU and compass, fused by its EKF, which is GPS-aided | **Its own GPS slot** (the same EKF, `Mav.py:312`). **The inner loop's attitude** (`ILAROLL`/`ILAPITCH` come from the same `ATTITUDE` message, `Mav.py:299-300`). A second telemetry UART of the same unit is the same sensor | None: every write is good (register `quality: none`). `HEAD` is **true**, not magnetic (register `HEAD` datum cell: "EKF yaw, referenced to true north; the catalog says magnetic") |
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
   (section 10, ATTSRC2).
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
- **Priority** best first, and **settle** 10 s before returning to a better slot,
  as position does.
- **No slot healthy:** the select holds the slot in use, whose own flags say why.
  A single-AHRS install behaves as it does today.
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
| `unit` | The source's config: the name of the physical box | The plugin's connection name, so two plugins are two units unless the installation says otherwise |
| `simulated` | The plugin's class, never the config: `xplane`, `fgfs`, `demo` and `data_playback` are simulated; no config can make them real | false for every hardware plugin |
| `shares` | The source's config: other units it depends on (`shares: [fc1]` for a gpsd that is the controller's GPS on a second port) | none |

Two slots are **independent** only when neither is simulated, their units differ,
and neither names the other's unit in `shares`. These rules are built in:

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
old within 1 s, and the glass and CAS treat an old verdict as unavailable. A
verdict key that was never written (an older gateway) shows nothing.

**Power-up test** (redundant lanes brief, condition (b); CERT13c): at start, before
its first verdict, the stage runs the rule on a planted pair inside itself: an
offset just over each threshold and one just under. Until both give the expected
answer, every axis reads 3. The bus is never touched.

### 5.4 Thresholds and persistence, and their sources

| Axis | Miscompare when | Persistence | Source |
|---|---|---|---|
| Pitch | difference > 5 deg | 2 s | Threshold: Garmin G1000 Pilot's Guide for the Cessna Citation Mustang, 190-00494-01 Rev. B, Appendix A page A-2, "PIT MISCOMP: Difference in pitch sensors is > 5º". Persistence: the guide states none. 2 s is FGCMON's shipped `AP MISCOMPARE` persistence, a decision D5 cue (`doc/flight_guidance.md` section 9.6 item 2; `monitor.py:65`), not a published figure |
| Roll | difference > 6 deg | 2 s | Threshold: same page, "ROLL MISCOMP: Difference in roll sensors is > 6º". Persistence as pitch |
| Heading | difference > 6 deg + half the bank; no alert past 20 deg of bank | 60 s; 120 s if the bank passed 6 deg during it | AC 23.1311-1C (2011-11-17) para 8.8.4a (1) to (5): "6 degrees plus one half of the bank angle ... The alert function can be disabled at a bank angle greater than 20 degrees ... An alert is provided if the condition exceeds 60 seconds, but it allows two minutes for a turn error". The G1000 guide's figure (> 6 deg, page A-2) is the level-flight case of it |
| Position | horizontal distance > the sum of the two slots' reported 95% horizontal accuracy (`GPSnACCURACY_HORIZ`) | 10 s | **No published threshold found.** AC 20-138D with Changes 1 and 2 recommends "cross-checks of GNSS sensor data against independent position sources" (para at corpus line 1264, again at 4180) and gives no number. The rule uses only each receiver's own stated bound: past their sum, at least one receiver is outside its own 95% figure. 10 s is the select's settle time, not from a source. Unavailable while either slot reports no accuracy. **Bill's to rule** |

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

All three use `fixgw.compare`: the same average, the same threshold table, the
same persistence and the same states. They differ only in their inputs and in
the level of their CAS line.

- **A change to FGCMON:** `AP MISCOMPARE` uses 5 deg on both axes today
  (`monitor.py:64`). Under one table, roll goes to 6 deg and pitch stays at 5.
  The replay's worst filtered roll difference, 7.5 deg for 0.6 s, does not trip
  either. That is part of Q3. FGCMON's altitude-datum drift (100 ft,
  `monitor.py:66`) is the inner loop's own and stays in guidance.
- **One fault, two lines.** When the flight controller is an AHRS slot and the
  autopilot is engaged, one bad attitude source can raise both "ROLL MISCOMP" and
  "AP MISCOMPARE". CAS shows both, because they say different things: one says
  the glass disagrees with another source, the other says the autopilot is
  steering on a disagreeing one. The warning ranks first.
- **A lane is a unit.** A cross-lane peer is a source whose `unit` is the other
  lane, so section 4's independence test covers lanes too. Lanes sharing the
  compass puck are not independent for heading, which is the brief's FHA row
  PFD-8 note.

## 8. Questions for Bill

**Q1. Two sources disagree and neither reports a fault. What does the pilot see,
and which stays on the glass?**
*Recommendation:* the source in use stays on the glass, and an amber caution names
the axis ("ROLL MISCOMP"). The label shows which source is in use ("AHRS 1").
Switching to the other is one press. The pilot checks the standby and flies the
source that agrees with it. *Why:* with two sources, nothing on board can tell
which is wrong. Safety and Compliance accepted pilot arbitration against the
standby, without automatic isolation, in the redundant lanes brief (section 6,
AER-5947). The G1000 also annunciates a miscompare in a window of its own and
gives the pilot the AHRS1 and AHRS2 softkeys to switch (Garmin 190-00494-01,
pages A-2 and A-3).

**Q2. Is attitude switched automatically on a failure, as position is, or by the
pilot?**
*Recommendation:* automatically, but only on a failure the source itself reports
(old, bad, failed or silent), with a latched advisory "ATT SOURCE CHANGED".
The pilot's pin always wins, and a miscompare never switches anything. *Why:*
AC 23.1311-1C para 8.3.2(d) asks that an AHRS failure "be annunciated to the
pilot, and the pilot must be able to select the non-failed AHRS". The G1000 "may
make some sensor selections automatically" on certain failures (page A-3).
Automatic replaces a red X with a working attitude within one update. *Side
effect:* if automatic lands on the flight controller's own attitude while the
autopilot is engaged, `AP MISCOMPARE` loses its independent source.
Recommendation: the autopilot stays engaged and shows a caution, "AP MON NOT
INDEPENDENT". This is the same check FGCMON already makes at engage (section 4).

**Q3. The levels.**
*Recommendation:* a miscompare is a **caution**, unlatched, clearing 2 s after the
sources agree again. "Compare unavailable" is an **advisory**, shown only where
two sources are configured. "Not independent" is shown only on the bench. A
source change is an **advisory**, latched until acknowledged. `AP MISCOMPARE`
stays a **warning** (D5), and its roll threshold moves to 6 deg to match the one
table. Nothing locks the pilot out or switches anything (AER-6245). The
thresholds and persistences are section 5.4's, including the position rule,
which has no published source.

## 9. Draft 9.1 block (for Architecture to open on MAOS-DESIGN)

> **Source selection for attitude and heading, and source comparison
> (`AHRSn*`, `ATTSRC`, `ATTUSED`, `HDGSRC`, `HDGUSED`, `CMPPITCH`, `CMPROLL`,
> `CMPHEAD`, `CMPPOS`)** -- ruled YYYY-MM-DD (Bill, card on AER-8919, ATTSRC1,
> fix-gateway #694; record fix-gateway `doc/attitude_source.md`). Decision (f) of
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
> **Frozen decisions** (pending): (a) heading has its own selector on the
> attitude slots' numbers; (b) automatic selection acts only on a source's own
> failure flags, never on a miscompare (Q2); (c) independence is declared at load
> (`unit`, `simulated` by plugin class, `shares`), never inferred, and a
> dependent pair reports 4, never 1; (d) one comparison rule (`fixgw.compare`)
> for this, FGCMON's `AP MISCOMPARE` and CERT13c, with the thresholds and
> persistences of the record's section 5.4 (Q3); (e) a miscompare annunciates
> and selects nothing (Q1); (f) the verdict keys have a `tol`, a power-up test
> and an unavailable state, so a dead comparator never reads as agreement.
>
> Version skew: a pyEfis that does not know `ATTUSED` or `CMP*` reads the
> canonical keys as before and shows no comparator. A new pyEfis on an older
> gateway finds `CMP*` absent and shows nothing, never "agree". A database
> without the `AHRSn` block, read by a new gateway, is a startup error naming the
> missing keys, as for position (decision (d) leaves no direct path).
> `HEAD` changes datum for mavlink installations only (true to magnetic, the
> catalogue's), through ATTSRC2.

## 10. Build items

Drafted for `BACKLOG.md`. Each needs Bill's answers first, except ATTSRC2.

| Item | Size | What | Depends on |
|---|---|---|---|
| ATTSRC2 | S (defect) | mavlink writes `HEAD` magnetic (true + `MAGVAR`, `laws.py:55`'s sign), as the catalogue says, checked on SITL; and the register's mavlink `on_loss` cell "writes_zero" for `ROLL`, `PITCH` and `HEAD` is checked against `Mav.py:179-183`, whose comment says nothing is written at connect, and corrected | none |
| ATTSRC3 | M | The `AHRSn` database block and the attitude and heading selects; `ahrs_slot` in mavlink, onspeed, stratux, rpi_bno055, dynon and demo; the sims' key maps; `ATTSRC`/`HDGSRC` in `state_persist`; the source-change advisories; the register's `kind: slot` rows | the 9.1 block; ATTSRC2 for heading |
| ATTSRC3b | S | CAN-FIX map rows gain a `node:` filter, so two CAN-FIX units take two slots | ATTSRC3 |
| ATTSRC4 | M | `fixgw.compare` and the comparator stage for `CMPPITCH`, `CMPROLL` and `CMPHEAD`: the slot claim's `unit`, `simulated` and `shares`; the power-up test; the CAS lines; `replay.py` turned into its test against xp3; the pilot procedure in the user documentation (check the standby, fly the source that agrees, one press to switch) | ATTSRC3 |
| ATTSRC5 | S | `CMPPOS` on the same module, the position rule as Bill rules it | ATTSRC4 |
| ATTSRC6 | S | guidance's `AP MISCOMPARE` moves onto `fixgw.compare` (roll 6 deg), and `_independence` reads the slot claims; "AP MON NOT INDEPENDENT" if Q2 is ruled so | ATTSRC4 |
| ATTSRC7 | M (pyEfis) | The glass: the source label, the four comparator states per axis, and the one-press switch writing `ATTSRC` and `HDGSRC`. The look is Bill's | ATTSRC4 |

CERT13c (#304) changes scope: its comparator becomes a user of `fixgw.compare`,
and its peer lane a `unit`. Its own definition of done is otherwise unchanged.

Out of scope, as the item says: air data (`ADCn*`, the next stage), blending
sources, and `quorum`.
