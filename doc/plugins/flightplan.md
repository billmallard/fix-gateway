# Flight Plan Navigation Engine (`fixgw.plugins.flightplan`)

FP2 (fix-gateway#23; `makerplane/briefs/flight_plan_plan.md` section 3.3 in
the maos-workspace repo). This is the *engine* half of the flight-plan
epic — a compute-only plugin that turns the route block FP1 defined
(`doc/flightplan_keys.md`) into leg guidance, sequencing, Direct-To, CDI
scaling and the full DO-229 lateral flight-phase behaviour, including the
approach. The editor (pyEfis) writes the route and commands; this plugin
never needs a nav database, only coordinates.

**PA3** (fix-gateway#27; `makerplane/briefs/procedures_and_airways_plan.md`
section 3.2) widened the route slot from a point to a leg (path terminator,
course, distance, altitude/speed, flags) and raised the
block to 100 slots, so a procedure can round-trip through it — see
`doc/flightplan_keys.md` for the key contract.

**PA4** (fix-gateway#28; section 2/9 of the same brief) is the first item
that actually flies something other than an implicit `TF` leg: Tier-1 path
terminators (`IF`/`TF`/`CF`/`DF` — 70% of approach legs, 91% of SID/STAR
legs, all great-circle or course-to-a-point geometry this engine already
had), vector legs (`VA`/`VM`/`FM`/`VI` — a SUSP annunciated `VECTORS`,
guardrail 4), and the guardrail-1 safety gate: loading a route with any
other path terminator rejects the **whole** route, with a reason on
`FPLMSG`, leaving whatever was previously loaded untouched.

**PA13** (fix-gateway#29; section 2/6/9 of the same brief) flies the Tier-2
leg types the brief phased out of PA4: `RF`/`AF` constant-radius arcs (real
circular geometry — `engine.Engine._arc_geometry`, not a straight-line
approximation), `CA`/`FA` altitude-terminated legs (course held until a
live altitude input crosses the coded constraint, never a distance guess),
and `HM`/`HF`/`HA` holds plus `PI` procedure turns (a hold flies its AIM
entry and then the racetrack, fix-gateway#45; a `PI` an outbound/inbound
pair of straight legs around the fix — the inbound leg of both reuses
`CF`'s course-anchor trick). `VA` stays a vector leg, unchanged —
see engine.py's module docstring for why moving it to Tier 2 would soften
guardrail 4 rather than shrink the rejected set. Guardrail 1 extends to a
*recognized* Tier-2 type with incomplete data (no turn direction, no arc
center, no altitude constraint): that rejects the whole route exactly like
an unrecognized terminator does, never a defaulted value.

**RS1** (fix-gateway#39; `makerplane/briefs/route_segments_plan.md`
sections 3 and 5) makes route segments first-class on the bus: each slot
names its segment (`FPLfSGI`) in a table as long as the slot block
(`FPLS1..100`) that says what the segment is (an entered waypoint, airway,
departure, arrival, approach or missed approach),
its ident, and its entry/exit fixes and slots. The engine flies legs exactly
as before. It checks the table on every commit, reports the active segment
(`FPLACTSEG`) and the distance left in it (`FPLSEGREM`), and persists the
table with the route.

**Ruling (Bill, 2026-09-08):** CDI scaling is the full DO-229 lateral
behaviour *including the approach phase*. There is no VFR-advisory mode —
that framing was rescinded before this was built.

## Where the logic lives

- `fixgw/geo.py` — shared great-circle geodesy (bearing, distance,
  cross-track, along-track, destination point). `fixgw.plugins.compute`'s
  `xte`/`bearing` functions and this engine both import it; no duplicated
  trig.
- `fixgw/plugins/flightplan/engine.py` — the `Engine` class: pure Python,
  no `fixgw.database` dependency. All the navigation logic (legs,
  sequencing, Direct-To, SUSP/RESUME, CDI scaling/phase, the integrity
  gate) lives here and is unit tested directly (`tests/plugins/flightplan/
  test_engine.py`).
- `fixgw/plugins/flightplan/__init__.py` — the `Plugin`/`MainThread`
  wiring: FIX database callbacks in, key writes out, disk persistence.
  Precedented by `plugins/compute.py` (callbacks), `plugins/state_persist`
  (atomic JSON, restore-after-delay) and `plugins/skel.py` (lifecycle).

## Configuration

`config/connections/flightplan.yaml`:

```yaml
flightplan:
  load: FLIGHTPLAN          # preferences.yaml enabled: FLIGHTPLAN: true
  module: fixgw.plugins.flightplan
  # state_file: "{CONFIG}/flightplan_state.json"   # optional; default shown
  restore_delay: 2.0        # seconds before restoring the persisted plan
  rate_hz: 5                # LAT/LONG-driven guidance update rate cap
  turn_bank_deg: 15.0       # fly-by turn radius, for d_ta and the arc (TURN1)
  # roll_rate_dps: 5        # the roll-in lead's rate; default the preference (ROLLIN2)
  turn_rate_deg_s: 3.0      # hold turns: standard rate, at most 25 deg of bank
  terminal_nm: 30           # ENR/TERM threshold, distance from dep/dest
  approach_ramp_nm: 2.0     # LNAV ramp starts this far before the FAF
  alert_s: 10               # FPLALERT lead time (or 1 nm, whichever is longer)
  integrity_key: GPS_ACCURACY_HORIZ
  altitude_key: ALT         # PA13: CA/FA/HA termination input; "" disables Tier-2 altitude termination
  hal_nm:
    enr: 2.0
    term: 1.0
    lnav: 0.3
  raim:                     # RAIM3: prediction from makerplane-data's gnss pack
    pack: ""                # default <data root>/gnss/current/gnss.json
    window_min: 15          # +- the ETA: destination, FAF, FPLCMD RAIM
    max_age_days: 90        # an older almanac is NO DATA
    plan_speed_kt: 120      # for ETAs below 30 kt of groundspeed
    mask_deg: 5.0
    baro: false
```

RAIM prediction (RAIM3) runs on its own thread, started with the plugin's:
a route is a few hundred predictions. What it checks and the keys it answers
on are in `doc/flightplan_keys.md`, "RAIM prediction (RAIM3)". The
`window_min` default of 15 minutes is a design choice: the FAA texts give
+-1 hour around the ETA hour (AIM 1-1-17b.5(g)(2), briefer service) and
"within 5 minutes of the plan time" (AC 90-105A 9.3.3, the SAPT); 15 minutes
is the manufacturers' figure (brief 3.3.2).

Enabled by default (`FLIGHTPLAN: true` in `preferences.yaml`). Keys are
listed in full, with types/ranges/writers, in `doc/flightplan_keys.md`
(FP1) — this document covers behaviour, not the key contract.

## Behaviour summary

- **Legs**: great-circle on a sphere, R = 3440.065 nm. DTK (`FPLCRS`) is
  the bearing from the aircraft's along-track projection on the leg to the
  TO waypoint (not the constant leg bearing), true, then `wrap360(+
  MAGVAR)`. Cross-track (`FPLXTK`, positive = right) and the CDI
  (`FPLCDI = clamp(-FPLXTK / CDISCALE, -1, 1)`) use the same sign
  convention as `garmin_gnx375`.
- **Path terminators (PA4/PA13)**: `IF`/`TF`/`DF` fly the prior slot to this
  one — the same great circle the engine has always flown. A `DF` with a
  coded turn direction first turns that way on a standard-rate circle, then
  flies the tangent to its fix, annunciated on `FPLTURN` (AER-4541,
  `doc/flightplan_keys.md`). `ACT` on a `DF` starts it from the aircraft
  and flies its coded turn from `TRACK`, the true ground track, read when
  the command arrives, when the fix is more than 90 deg off the nose away
  from the coded side. Within that, or with no good `TRACK`, `ACT` is
  refused (`ACT N/A TURNED` / `ACT N/A NO TRACK` / `ACT N/A TOO CLOSE`)
  and the active leg is kept. `DTO` and a `RESUME` off vectors fly the
  line, the short way (AER-6294). `CF` and (PA13)
  `CA` fly the leg's published `FPLfCRS` (magnetic, made true with the
  variation it was charted in, `FPLfCRSVAR`, else the current `MAGVAR`:
  CRSVAR2) instead of a bearing derived from the previous slot: a
  synthetic FROM point 50 nm behind the fix, on the reciprocal of that
  course, feeds the same cross-track/along-track math unchanged — `CA` has
  no real endpoint fix, so it never sequences on distance, only once a live
  altitude input crosses `FPLfALT`'s constraint. A route containing any
  other path terminator is **rejected in full** at load —
  `engine.PT_SUPPORTED` is the complete list — with
  `FPLMSG = "UNSUPP <PT> <ident>"`, or (PA13) `"BADTURN"`/`"BADRADIUS"`/
  `"BADCENTER"`/`"BADALT"`/`"BADLEGLEN" <PT> <ident>` when a *recognized*
  Tier-2 type is missing the fields its geometry needs, or (CRSVAR2)
  `"BADVAR <PT> <ident>"` when its `FPLfCRSVAR` is not a number; either way the
  previously loaded route, if any, is left exactly as it was (guardrail 1).
  RS1 puts the segment table through the same gate, after the legs pass:
  a table that does not describe the slots exactly rejects the whole
  commit with `SEGCNT`/`SEGSGI`/`SEGNONCONTIG`/`SEGORDER`/`SEGKIND`/
  `SEGRANGE`/`SEGENT`/`SEGEXT`/`SEGLEN`/`SEGID` (rules and formats in
  `doc/flightplan_keys.md`).
  A vector leg (`VA`/`VM`/`FM`/`VI`) is accepted at load but never flown:
  reaching one (by `ACT`/`DTO` or mid-flight sequencing) forces `FPLSTATE =
  SUSP` and `FPLPHASE = "VECTORS"`, with `FPLCRS`/`FPLXTK`/`FPLCDI`/`WPDIS`/
  `WPETE`/`FPLREMDIS`/`FPLREMETE`/`FPLDESTDIS`/`FPLDESTETE` all reading 0 — the box invents no
  heading, and no distance to one either (guardrail 4). `RESUME` off a
  vector leg activates the next slot from the aircraft's actual position,
  not a resumed track, or posts `"NO NEXT LEG"` and stays suspended if
  there is nothing after it. A `TF` or `DF` next leg is then the line from
  the aircraft to its fix, like a `DTO`, with no `DF` coded turn even
  with `TRACK` known: the `RESUME` is a fresh "proceed direct" (AER-6294). A `CF`
  next leg is flown on its coded course, so `RESUME` is an intercept of
  that course and the needle shows how far off it the aircraft is
  (fix-gateway #174). `WPFROM` reads empty in both cases: the vector leg
  ended at no fix.
- **Heading legs (MISSHDG1, fix-gateway#899)**: in a missed-approach
  segment, a `VI`, or a `VA` with an altitude the engine can read, followed
  by a `CF` and coded `L`, `R`, none or `E`, is flown, not `VECTORS`. The
  design, its hazards and its tests are `doc/flight_guidance.md` section
  4.5.1. `FPLPHASE` reads `HEADING`, `FPLSTATE` `LEG`, and `FPLCRS` the
  coded heading, magnetic, good; `FPLXTK`/`FPLCDI`/`FPLTF`, the distances
  and the waypoint and FROM positions are flagged `fail`. `FPLTURN` is the
  coded direction while the turn to the heading is owed (the heading more
  than 150 deg the coded way round from the track, and not within 30 deg
  past it); once it is not, it is never owed again on that leg (the
  `HDG_HOLD` leg phase, persisted). A `VA` ends at its altitude, as a `CA`
  does. A `VI` ends where the ground track (`TRACK`, read now for this)
  meets the `CF`'s course: a fly-by turn at that point, with the fly-by
  turn lead, at any intercept up to 160 deg; at once on crossing the course,
  or within 0.3 nm of it on an intercept of 45 deg or less. From turn start
  the leg is the line along the track to that point, and the needle is
  measured from the turn's arc. Where the heading will not meet the course
  before its fix (meeting it past the fix, diverging, too wide, or against
  the `CF`'s coded turn), judged on a track steady for 3 s within 30 deg of
  the heading, or on the mean of a track settled over 10 s (5 deg between
  its halves) whatever its wobble or drift, and, 120 s into the hold
  with no judgement, on a leg that has not closed on its course in 20 s
  (reaching the course past its fix at once), the leg becomes `VECTORS` for good (the `HDG_NO_INTC` leg
  phase), with `FPLMSG` `"HDG 340 NO INTERCEPT BZM: PAST FIX"`; nothing is
  sequenced on a guess, and `ACT` or `RESUME` takes it on as off any vector
  leg. The leg sequences with `FPLMSG` `"SEQ HDG 340 -> BZM"`. Every other
  vector leg is unchanged.
- **Arcs (PA13)**: `RF`/`AF` fly a real constant-radius circle around
  `FPLfCTRLAT`/`FPLfCTRLON` at radius `FPLfDST`, direction `FPLfTURN` — not
  a straight-line approximation. `FPLXTK` is distance-from-center minus
  radius (sign flipped by turn direction), `FPLCRS` is the tangent bearing
  at the aircraft's own radial, and `WPDIS`/sequencing are driven by the
  sweep angle (`geo.arc_sweep_deg`) to the exit fix's radial in the coded
  direction, converted to arc length by the radius — the same role
  along-track distance plays for a straight leg.
- **Holds and procedure turns (PA13)**: `HM`/`HF`/`HA` and `PI` fly to the
  fix like any other leg. A `PI` then flies the charted 45/180 procedure
  turn (PTURN1): outbound on the reciprocal of the inbound course, the 45°
  leg on `FPLfCRS`, the 180° back in the `FPLfTURN` direction, and 45° back
  to the inbound course. `FPLfCRS` is the coded *outbound* course of the 45°
  leg, as ARINC 424 codes it, not the inbound course. The inbound course is
  the `CF`'s to the same fix after it (or the first `CF` up to the MAP), else
  it follows from the 45° offset. When the next slot is a `CF` to the same
  fix, or to one on the outbound side of it, the turn ends on that leg at the
  intercept; otherwise the `PI` flies back to its fix.
  `FPLfDST` is the charted "remain within" distance, not a leg length:
  outbound is two minutes at the ground speed when the turn starts,
  longer if needed to join the next leg outside its fix, and
  shortened so the whole turn stays 0.5 nm inside it. When the slot before it
  ends at the same fix (`TF X` then `HM X`, the usual missed-approach
  coding), the fix is already reached as the hold goes active, so the
  pattern starts at once.
- **Hold entries and the racetrack (fix-gateway#45)**: on reaching the fix
  a hold picks its entry from the track of the leg into it (AIM 5-3-8: a
  line at 70° to the holding course through the fix). Within 70° of the
  outbound course toward the holding side it is a **teardrop**: one minute
  at 30° off the outbound course toward the holding side. Up to 110° the
  other way it is a **parallel**: one minute on the outbound course. Both
  then turn back onto the inbound course to the fix. Every other arrival
  is a **direct** entry. The racetrack is then fixed to the ground at the
  fix: a 180° standard-rate turn (radius `GS / 188.5` nm at the GS the fix
  was reached at, or the 25° bank radius if wider: AIM 5-3-8) to two radii abeam the fix on the holding side, the
  outbound leg on the reciprocal course, a 180° turn back onto the inbound
  course, and the inbound leg into the fix. `FPLCRS`/`FPLXTK` follow the
  turns as they do an `RF` arc. The outbound leg ends when the along-track
  distance from the fix reaches `FPLfDST` (FAA-H-8083-16B ch. 3: for a GPS
  hold "the end of the outbound leg is determined by the ATD"), wherever
  the aircraft is across track, so a pilot flying the reciprocal heading
  gets the turn inbound at the same point. On the outbound leg the needle
  is centred on the racetrack's outbound side, not on the inbound course
  extended: a pilot flying the reciprocal heading sees it centred, and an
  autopilot coupled to it flies the racetrack rather than steering back to
  the inbound course line. The return from a parallel or teardrop entry is
  an inbound leg like any other, so an `HF` (a hold in lieu of a procedure
  turn) exits there. A time-coded hold (`T010`) still reaches the engine
  as a distance: the editor converts it, the bus carries no leg time. `FPLPHASE` shows
  `HOLD` (`HM`/`HF`/`HA`) or `PTURN` (`PI`) for as long as the aircraft is
  in the pattern — live guidance throughout, unlike
  `VECTORS`. `HF` and `PI` exit automatically after one circuit/turn; `HA`
  exits once a live altitude input crosses `FPLfALT`'s constraint (checked
  each time the inbound leg reaches the fix, never mid-circuit); `HM` repeats
  indefinitely until `RESUME` posts `"HOLD EXIT ARMED"`, then exits at the
  next fix passage. A hold/PT coded as the very last slot, with nothing to
  sequence onto, keeps flying the pattern rather than freezing on arrival —
  the same "no next leg" backstop a vector leg has. `RESUME` on a last-slot
  `HM` posts `"NO NEXT LEG"` and arms nothing (HOLDFIX4).
- **The hold entry on the bus (HOLDENT1)**: `FPLHOLDSLOT` names the next
  hold (the active slot or the first hold after it), `FPLHOLDENT` its entry
  and `FPLHOLDCOMMIT` whether that entry is being flown. Before the fix the
  entry is a prediction: the same `hold_entry` call the engine makes on
  reaching the fix, on the same arrival track, which is the great circle of
  the leg into the fix from where that leg starts. So flown on the planned
  track, prediction and commit cannot differ. A missed-approach hold
  (`TF X` then `HM X`) is predicted from the `TF`'s start as soon as the
  plan is loaded. Where the leg's start is fixed only in flight (after a
  `CA`/`FA` or vector leg, at slot 1, or before a coded `DF` turn has
  begun), the line from the aircraft to the fix stands in until it is
  fixed. A re-route or a direct-to that moves the leg's start moves the
  prediction. On reaching the fix `FPLHOLDCOMMIT` turns true with the entry
  committed, and the state file restores it. These keys are read-only
  outputs: how the entry is flown is unchanged.
- **Altitude-terminated legs (PA13)**: `CA` (no fix, course held from
  activation) and `FA` (flies to its fix like `DF`, then continues on
  `FPLfCRS` past it) both end only when a live altitude input crosses
  `FPLfALT`'s constraint — never on distance, and never at all with no
  altitude data (guardrail 1's "never invent" extended to altitude). The
  new FROM point is the aircraft's own position at that moment (no fix to
  hand off to), so the sequencing message reads `"SEQ ALT -> <next ident>"`.
  The altitude counts as reached 20 ft short of the constraint, below it for
  a climb and above it for a descent, for `CA`, `FA` and the `HA` hold alike
  (CALEG1, fix-gateway#849). An autopilot leveled at the coded altitude can
  settle a few feet short of it, and without the band the leg would never
  end. 20 ft is the altimeter's own allowed scale error near sea level
  (14 CFR 43 App. E Table I).
  Until the altitude ends it the leg reads TO (`FPLTF` 1), past the slot's
  point too: a `CA`'s slot is a point 2 nm along its course and an `FA`'s
  is the fix it has passed, and neither is where the leg ends (CATF1,
  fix-gateway#911). Before CATF1, past that point it read FROM, and NAV
  dropped to wings level before the altitude.
- **Sequencing** (AER-4675, Bill's ruling on AER-4671): a fly-by fix is two
  events. At turn start, `d_ta = R_turn * tan(delta/2)` before the fix
  (`R_turn = GS_kt^2 / (68625.4 tan 15 deg)` nm, a nominal 15 deg bank
  as in the Garmin guides (TURN1, AER-4759), `d_ta` capped at 5 nm, no
  floor) plus the roll-in lead, `FPLCRS` moves to the next leg and
  `FPLALERT` ends. The roll-in lead (ROLLIN1, fix-gateway#719) is
  `GS * turn_bank_deg / (2 * roll_rate_dps)`, at most `d_ta`: an airplane
  rolling in at that rate, the guidance computer's, turns half as far over
  the roll-in as the arc does, so it starts half the roll-in early and
  joins the arc (0.054 nm at 130 kt). From turn start to the arc's start
  the needle is from the leg into the fix, the path still flown.
  The rate is the top-level preference `roll_rate_dps` (`preferences.yaml`,
  default 5), the one the guidance computer rolls at (ROLLIN2); a
  `roll_rate_dps` in `connections/flightplan.yaml` wins and is logged at
  startup when it differs from it. A rate of 0 starts the turn at the arc. A turn over
  120 deg is flown as a fly-over instead (TURN2, AER-4760): no turn start
  and no arc; it sequences abeam the fix and `FPLXTK` is from the next
  leg's line, as at a coded fly-over fix. An aircraft that turns back
  short of such a fix (hand-flown or in HDG) never gets abeam it, so it
  also sequences once the distance to the fix has opened 0.05 nm past its
  closest approach, if that closest approach was within the lead a fly-by
  turn would take, `d_ta` at the full course change (TURN2b, AER-5324). In
  straight flight the closest approach is abeam, so nothing else changes.
  A coded fly-over fix and a Tier-2 transition still sequence abeam only.
  From turn start to the end of the turn's arc, on both sides of the
  bisector, `FPLXTK` and `FPLCDI` are measured from that arc (AER-4715),
  so a turn flown on it shows a centred CDI. The arc is tangent to both
  legs `d_ta` from the fix, radius `d_ta / tan(delta/2)`: `R_turn`, or
  tighter where the 5 nm cap applied. It is fixed at turn start, survives a
  restart, and goes with the turn on `SUSP` or any activation. Past its
  end, and for a course change under 0.5 deg, `FPLXTK` is from the leg's
  straight line. At the turn bisector — the line through the fix square to
  the mean of the two courses — the waypoint sequences: `WPNAME`, `WPDIS`,
  `FPLTF`, `FPLACTLEG`, `WPFROM`/`FPLFRLAT`/`FPLFRLON` and the `FPLMSG`
  `"SEQ A -> B"`. At standard rate that is `delta/2 / 3` s later, 15 s for
  90 deg. Once started, the turn holds even if the groundspeed shrinks
  `d_ta`, and it survives a restart. The abeam backstop (along-track
  distance goes negative) sequences either way; at a straight-through fix
  `d_ta` is 0 and the bisector is the abeam line, so both events happen at
  the fix. `SUSP` in the turn keeps the TO waypoint and so its leg: the
  course returns to the leg into the fix, and `RESUME` re-enters the turn
  if it is still ahead. Any activation (`ACT`, `DTO`, `DTOX`) drops it. Into
  a vector leg there is no next track, so the hand-off stays one event, at
  turn start. The last waypoint, and any waypoint marked MAP, never
  auto-sequences. The FAF and the fixes between it and the MAP follow
  their coding like any other fix (TURN4): the procedure design criteria
  allow a turn at the FAF, up to 30 deg for LNAV, only when it is fly-by.
  A fix coded fly-over (`FPLfFLAGS` `0x01`) is
  fly-over: abeam-only, no turn anticipation (`d_ta = 0`) — and (PA13) so is
  every Tier-2 leg type, in both directions: an arc's exit tangent, a
  hold/PT's entry, turns and legs and a `CA`/`FA`'s open-ended course are
  not the simple bearing-delta case the anticipation formula was built for,
  so those transitions are abeam-triggered only, never anticipated early.
- **Segments (RS1)**: `FPLACTSEG` is the segment of the active TO slot
  (`FPLfSGI` of `FPLACTLEG`), so the leg *into* an airway's entry fix
  already reads the airway; 0 with no plan active or on an off-route
  direct-to. `FPLSEGREM` is the distance to the TO fix plus the plan legs
  from it to the segment's last slot; 0 when there is no active segment or
  guidance has failed. A `DTO` to a fix inside an airway does not touch the
  table: the remaining slots are still that airway segment, so `FPLACTSEG`
  keeps naming it and `FPLSEGREM` counts from the aircraft to the fix and
  on to the exit. The table belongs to the editor. The engine never
  rewrites it in flight.
- **An edit to the active plan keeps the active leg** (HOLDFIX0, AER-6165):
  a commit that still contains the active leg keeps it active at its new
  slot, so inserting a waypoint, an airway, an approach or a hold while
  flying does not lose guidance. The leg is still there when the commit has
  its TO fix (ident, and position within 0.001 deg), the same FROM fix in
  the slot before it, and the same path into it: the path terminator (`IF`
  and `TF` count as one, so a plain waypoint the editor merges into a
  procedure's `IF` stays the same leg), the course, turn direction and arc
  that terminator is flown from, and the fly-over and MAP flags. One
  exception (NOPT1, pyEfis #1055): before a hold or procedure turn at the
  TO fix has begun its circuit, it is reached on the same line as a plain
  fix, so a commit that re-codes it as the plain `TF` fix ("Cleared Straight
  In" on the FPL page), or the plain fix back as the reversal, keeps the
  leg; the engine then sequences on at the fix, or enters the circuit
  there. Once the circuit has begun, the change drops the leg. Altitude,
  speed, a hold's leg length and the other flags are read from the route
  every cycle, so an edit to them applies to the leg being flown. Everything
  about how far along the leg the aircraft is goes with it: a hold's phase,
  entry, turn radius and armed exit, a DF's turn, a fly-by turn in progress
  (dropped if the leg after it changed, and judged again against the new
  one), `SUSP` and OBS. A direct-to a plan fix is flown from where the
  aircraft was, so only its TO fix and path count; an off-route direct-to
  is not in the plan and no commit touches it. Slot 1 is flown from the
  aircraft, so a commit that puts a fix before it changes the leg. A commit
  that removes or changes the active leg drops the activation, as every
  commit did before this, and `FPLMSG` says why: `ACTIVE LEG REMOVED` (the
  TO fix is gone), `ACTIVE LEG CHANGED` (the TO fix is there, but not after
  the same FROM fix or not on the same path) or `ACTIVE LEG AMBIGUOUS` (the
  leg is in the plan more than once). Bill's ruling, 2026-11-20, packet
  AER-6048. The message follows `FPLLDSEQ`, never precedes it: the pyEfis
  FPL page reads an `FPLMSG` that lands while a commit is unanswered as that
  commit's refusal. The engine outputs are written in the same callback, so
  `FPLACTLEG` never names the old slot in the new route. A rejected commit
  still leaves the route and the activation untouched (guardrail 1).
- **Commands** (`FPLCMD`): `ACT <k>`, `DTO` / `DTO <k>`, `DTOX`, `SUSP`,
  `RESUME`, `SCALE <0.3|1.0|2.0|AUTO>`, `OBS <deg>` / `OBS OFF` (OBS2). See
  Appendix C of the brief for the full grammar. Ack on `FPLCMDACK` (`seq`
  success, `-seq` rejection), reason on `FPLMSG` (`NO PLAN`, `BAD SLOT`,
  `NO POSITION`, `PARSE`, or — off a vector leg, PA4 —
  `"RESUME NAV -> <ident>"` / `"NO NEXT LEG"`, or — on a flying `HM` hold,
  PA13 — `"HOLD EXIT ARMED"`, or `"NO NEXT LEG"` when the hold is the
  last slot, or the OBS messages below).
  Unknown verbs are rejected, never ignored.
- **GPS OBS mode** (OBS2, AER-6084; `makerplane/briefs/gps_obs_mode.md`):
  `OBS <deg>` sets a pilot course, magnetic, through the TO waypoint, for a
  clearance like "intercept the 270 course inbound to TONIE", or a hold
  flown by hand at a fix no procedure codes. `FPLSTATE = 4`, `FPLCRS` is
  the course as set, `FPLXTK`/`FPLCDI` measure from the course line, TO/FROM
  follows the geometry, and nothing sequences. Another `OBS <deg>` changes
  the course. It ends only on `OBS OFF`, `ACT`, `DTO`, `DTOX` or a commit that
  drops the active leg
  (Garmin's rule, Bill 2026-11-20), and survives a restart. `OBS OFF` past
  the fix sequences to the next leg; short of it the leg into the fix keeps
  the OBS course for a `TF` or `DF` (a `CF` returns to its coded course) and
  sequences there as usual. Refused (`OBS N/A ...`) with no active waypoint
  or position, on the final approach course or any MAP, on coded holds and
  procedure turns, vector legs, and a `CA` or an `FA` past its fix, and
  everywhere when the installed `database/flightplan.yaml` predates OBS2
  (`OBS N/A DATABASE`, logged at startup, AER-6144). The
  approach does not go active in OBS. The full rules and messages are in
  `doc/flightplan_keys.md`, command channel; the guidance-table row is in
  `makerplane/briefs/flight_plan_plan.md` section 3.3.1.
- **CDI scaling / flight phase (DO-229, full)**:
  - `ENR` (2.0 nm) beyond 30 nm of both the departure and destination
    (only counted when that slot is typed `airport`); `TERM` (1.0 nm)
    within 30 nm of either.
  - An approach is *marked* when the plan carries a FAF and a later MAP.
    It *arms* (`FPLAPR=1`) within 30 nm of the MAP with the active leg at
    or before the FAF, and *activates* (`FPLAPR=2`, `FPLPHASE=LNAV`) from
    2 nm before the FAF: full-scale deflection ramps **linearly** from
    1.0 nm to 0.3 nm over that 2 nm (0.65 nm at 1 nm out), then holds
    0.3 nm from the FAF to the MAP.
  - At the MAP: no auto-sequencing. TO flips to FROM, the engine
    auto-suspends (`FPLSTATE=3`), `CDISCALE` stays 0.3 nm, guidance
    continues along the extended final-approach course. Missed approach
    is **pilot action**: `RESUME` sets `FPLAPR=3`, returns `CDISCALE` to
    TERM (1.0 nm), and sequences to the next slot (the MAHP, if marked) —
    or, with nothing after the MAP, leaves guidance FROM the MAP and posts
    `FPLMSG = "NO MISSED APPROACH LEGS"`.
  - An off-route direct-to, or `ACT` to a slot before the FAF, drops the
    approach back to armed/TERM. A direct-to between the FAF and the MAP
    does **not** activate approach scaling (guide 3-47).
  - Manual `SCALE` is a ceiling: `CDISCALE = min(phase scale, manual)`;
    `AUTO` clears it. `FPLPHASE` shows `"0.30 NM"` / `"1.00 NM"` while the
    manual value is the binding one — except during `LOI`, which always
    shows regardless of a manual selection.
  - **Integrity gate**: `GPS_FIX_TYPE` below a 3-D fix fails all guidance
    outputs outright. The configured `integrity_key` (default
    `GPS_PROTECTION_HORIZ`, the HPL, feet — converted to nm; HPL1) above the phase's HAL
    (`hal_nm`) sets `FPLINTEG=false`, flags the guidance outputs `bad`,
    `FPLPHASE=LOI`, and reverts an active approach to armed/TERM. A source
    that never actively publishes either key (detected via the FIX
    quality `old` flag — the item has gone stale past its `tol` with no
    write) is treated as "no data": `FPLINTEG` stays `true` and
    `FPLMSG="NO INTEGRITY DATA"` posts once per plan activation. This is
    the expected, documented behaviour on the bench, where X-Plane's FMS
    publishes neither key (`doc/flightplan_keys.md` "Integrity key for
    FP2"). Because a freshly-initialized key hasn't gone `old` yet until
    its `tol` elapses (2 s for `GPS_FIX_TYPE`/`GPS_ACCURACY_HORIZ`), a
    real gateway boot can show a few seconds of `fail`/`bad` guidance
    before a source starts publishing or the key goes stale — the same
    settling window `state_persist`'s `restore_delay` already assumes
    elsewhere in the stack. A `GPS_FIX_TYPE` that *was* written this
    process and then goes `old` is not "no data": the receiver or its
    link stopped, and the gate fails the guidance outputs (AER-4217).
  - **Protection level (HPL1)**: a written `GPS_PROTECTION_HORIZ` that is
    flagged `bad`/`fail`, or goes `old`, raises `LOI`. One never written
    means no integrity monitor: the gate uses `stand_in_key` (default
    `GPS_ACCURACY_HORIZ`) under the rules above and writes
    `FPLINTMON=false`, the standing "integrity unmonitored" annunciation,
    which restricts nothing. `doc/flightplan_keys.md` "Integrity key for FP2".
- **Cycle**: on `LAT`/`LONG` change, rate-limited to `rate_hz` (default
  5 Hz); a 1 Hz timer handles staleness. All guidance outputs fail once
  the position is more than 2 s older than its last `LAT`/`LONG` write,
  or has been old/bad/fail for 2 s. The bound runs from the write, not
  from the database `tol` (also 2 s since AER-4217, but owned by the
  database, not the engine): 2 s is one missed epoch of a 1 Hz receiver
  plus a full epoch of jitter, so with the 1 Hz timer a dead link flags
  within about 3 s (AER-4217). No dead reckoning.
- **Persistence**: `{CONFIG}/flightplan_state.json`, atomic (temp +
  `os.replace`), holding the route, `FPLSEQ`, name, activation state
  (mode, active leg, FROM/TO points), the missed-approach/DTO-suppression
  flags, the manual scale selection, and (PA13) the Tier-2 sub-leg phase
  (which part of a hold or procedure turn, or the FA past-the-fix course
  phase), whether an `HM` hold's exit is armed and (fix-gateway#45) the
  hold's entry, turn radius and entry-leg length, and (RS1) the segment
  table. A restored file goes through the same leg and segment checks as a
  bus commit: if it fails, nothing is restored, `FPLMSG` gets the reason,
  and the file is left on disk until the next accepted commit replaces it.
  A pre-RS1 file (no table) is migrated to one waypoint row per slot. Restored `restore_delay` (2 s)
  after start, at which point the engine re-publishes the route block and
  `FPLSEQ` itself — the one documented exception to "the editor writes the
  block" (mirrors `state_persist` restoring `NAVSRC`). The plugin's own
  `FPLSEQ` callback is suppressed during that republish so it doesn't
  immediately reset the very activation state it just restored.
- **Which commit is loaded** (`FPLLDSEQ`, PA8): the engine writes the
  `FPLSEQ` of every commit it accepts, and of the route it restores, to
  `FPLLDSEQ`. A rejected commit leaves it unchanged, so after a rejection
  `FPLLDSEQ != FPLSEQ` and a display knows the slots on the bus are the
  refused route, not the one being flown.

## Driving it by hand

With the gateway running and `netfix` enabled (default port 3490):

```python
from fixgw.netfix import Client

c = Client("127.0.0.1", 3490)
c.connect()

# Write a 3-slot route block (KSBA -> GVO -> KSMX), then commit it.
c.write("FPL1ID", "KSBA"); c.write("FPL1LAT", 34.42621); c.write("FPL1LON", -119.84037); c.write("FPL1TYPE", 1)
c.write("FPL2ID", "GVO");  c.write("FPL2LAT", 34.53142); c.write("FPL2LON", -120.09106); c.write("FPL2TYPE", 2)
c.write("FPL3ID", "KSMX"); c.write("FPL3LAT", 34.89892); c.write("FPL3LON", -120.45758); c.write("FPL3TYPE", 1)
# RS1: one waypoint row per slot (no airway, no procedure).
for i, ident in ((1, "KSBA"), (2, "GVO"), (3, "KSMX")):
    c.write(f"FPL{i}SGI", i)
    c.write(f"FPLS{i}KIND", 0); c.write(f"FPLS{i}ID", "")
    c.write(f"FPLS{i}ENT", ident); c.write(f"FPLS{i}EXT", ident)
    c.write(f"FPLS{i}FIRST", i); c.write(f"FPLS{i}LAST", i)
c.write("FPLSEGCNT", 3)
c.write("FPLCOUNT", 3)
c.write("FPLNAME", "KSBA-KSMX")
c.write("FPLSEQ", 1)          # commit -- consumers (incl. this engine) act now

c.write("FPLCMD", "1 ACT 2")  # direct to GVO's leg (FROM=KSBA, TO=GVO)

print(c.read("FPLCMDACK"))    # 1 on success
print(c.read("FPLCRS"), c.read("FPLCDI"), c.read("WPDIS"))
```

As X-Plane (or the bench GPS source) moves `LAT`/`LONG`/`GS`, watch
`FPLCRS`/`FPLXTK`/`FPLCDI`/`WPDIS`/`FPLTF` track the leg, and `FPLSTATE`/
`FPLACTLEG`/`FPLMSG` advance as it sequences. If the commit is rejected,
`FPLMSG` says why (for example `SEGEXT S3 GVO` if `FPLS3EXT` does not
name slot 3).

## Tests

- `tests/test_geo.py` — the five reference geodesy fixtures (bearing/
  distance to 1e-3 nm / 0.01 deg), cross-track/along-track sign and
  magnitude, and (PA13) `arc_sweep_deg` across ordinary, wraparound and
  coincident-radial cases in both rotational directions.
- `tests/plugins/flightplan/test_engine.py` — pure `Engine` unit tests:
  turn-anticipation table, sequencing (fly-by + fly-over + abeam
  backstop), Direct-To/DTOX/SUSP/RESUME, the full DO-229 approach state
  machine (armed/active/ramp/MAP/missed), the integrity gate, WPETE
  staleness, command ack/reject, persistence round-trip (including the PA3
  leg fields and block-level provenance), the 100-slot cycle-time budget, and
  (PA4) whole-route rejection of an unsupported path terminator — the most
  important test in that item, run negative — every supported terminator
  loading without rejection, `CF`'s published-course geometry (including
  the magnetic/true conversion), and vector-leg SUSP/VECTORS/RESUME
  (activation, mid-flight sequencing onto one, resuming off one with and
  without a next leg, and the position-required rejection). PA13 adds:
  every Tier-2 type's happy-path load, rejection of a *recognized* type
  with each required field missing (`BADTURN`/`BADRADIUS`/`BADCENTER`/
  `BADALT`/`BADLEGLEN`), an arc's XTK sign against both turn directions and
  inside/outside displacement plus its exit-radial sequencing, `CA`
  holding course through a no-altitude-data cycle and terminating only on
  altitude, `FA`'s two-phase fix-arrival-then-course behaviour, the full
  `HM` outbound/inbound/repeat/RESUME-exit state machine, `HF`'s
  single-circuit auto-exit, `HA`'s repeat-until-altitude, `PI`'s ±45°
  outbound offset and single-turn auto-exit, and persistence round-trip of
  the Tier-2 sub-leg phase and hold-exit flag. Every test loads its route
  through `tests/plugins/flightplan/routes.py`, which supplies an all-waypoint
  segment table unless the test gives one (RS1).
- `tests/plugins/flightplan/test_engine_segments.py` (RS1) — a valid
  waypoint/airway/waypoint table and every segment kind loading, a full
  100-slot route as 100 waypoint rows, a waypoint row spanning two slots
  rejected, one negative test per integrity rule (each a
  whole-commit rejection with its exact reason, previous route and
  activation untouched), `FPLACTSEG`/`FPLSEGREM` inside an airway, on the
  leg into its entry fix, through sequencing out of it, with no plan and
  off-route, a `DTO` into the middle of an airway keeping the segment, and
  persistence: the table round-trips, a bad state file is refused, and a
  pre-RS1 file is migrated.
- `tests/plugins/flightplan/test_full_commit_netfix.py` (RS1) — the netfix
  frame-size check: the largest legal commit (100 slots, 100 waypoint rows, every
  string at its limit) sent through a real netfix server socket in the
  pyavtools client's format, every line well inside the 1024-byte buffer,
  and the engine loading all of it on the final `FPLSEQ`.
- `tests/plugins/flightplan/test_plugin.py` — the `fixgw.database` wiring:
  route commit on `FPLSEQ`, the command channel end-to-end, guidance
  writes, the 5 Hz rate limiter, persistence restore/republish, lifecycle
  (start/stop, `PluginFail` on a stuck thread, `get_status`), and (PA4) an
  unsupported-leg-type route rejection writing `FPLMSG` and leaving the
  previous route loaded, and a vector leg annunciating `VECTORS` end to end.
  PA13 adds: the arc center/turn fields round-tripping through the real
  wire, and a `CA` leg terminating on the real `ALT` key end to end. RS1
  adds: a segment table committed on the bus driving `FPLACTSEG`/
  `FPLSEGREM`, a bad table rejected with its reason on `FPLMSG`, and a bad
  state file refused on restore without being overwritten.
- `tests/plugins/compute/` — unchanged behaviour after the `geo.py`
  extraction (no numeric change to `xte`/`bearing`).
