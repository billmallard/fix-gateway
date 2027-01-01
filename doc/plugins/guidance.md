# Guidance plugin (the guidance computer, stages 1 and 2)

`fixgw.plugins.guidance` flies the GA autopilot modes over a swappable inner
loop. The pilot asks on `APCMD` and sets `HEADBUG`, `ALTSEL` and `VSSEL`, from
the Tessera AUTOPILOT page or the pyEfis autopilot controls. The plugin
decides the modes and sends the inner loop a heading or track at a bank
limit, and an altitude or a vertical speed, on `ILCMD`
(`doc/inner_loop_keys.md`). It writes the autopilot state, flight director and
health keys of `doc/autopilot_keys.md` from what the inner loop reports it is
flying. The design is the BRF33 brief, `doc/flight_guidance.md`. Stage 1 is
SITLAP1 (fix-gateway#594, AER-8434), its first build row after FGC1; stage 2,
NAV, is SITLNAV1 (fix-gateway#595, AER-8624).

**Simulators and SITL only.** No servo may be driven through it until the
bench gate of `doc/flight_guidance.md` section 9.10 (row FGCDISC) is passed.
There is no hardware disconnect layer, no clutch-power sense and no envelope
monitor yet.

It ships off (`GUIDANCE: false` in `preferences.yaml`). To fly it:

1. Turn on the MAVLink plugin with `inner_loop: true` and `autopilot: false`
   in `connections/mavlink.yaml`, and `ahrs`, `gps`, `airspeed` and
   `pressure` off: the plugin's monitor must read the EFIS's own sensors,
   not the inner loop's ("Monitor not independent", below).
2. Make the controller's throttle output not a throttle (FGC1 refuses one):
   on SITL, `SERVO3_FUNCTION 1`, a pass-through of the pilot's lever.
3. Set `GUIDANCE: true` in `preferences.yaml.custom`, and turn off any other
   autopilot source: the first to open holds the autopilot keys.

**On X-Plane with no ArduPlane** (ATTX1), the inner loop is X-Plane itself:

1. `XPLANE: true`, `GUIDANCE: true` and `XPLANE_INNER: true` in
   `preferences.yaml.custom`; `MAVLINK` off, or its `inner_loop:` off.
2. The `xplane` plugin's `autopilot:` block off (`enabled: false` in
   `connections/xplane.yaml.custom`): two autopilot sources never run.
3. `ipaddress:` in `connections/xplane_inner.yaml.custom`, the X-Plane machine.

See "X-Plane as the inner loop" below.

## Configuration

`connections/guidance.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `capture_lag_s` | the inner loop's | The inner loop's lag behind a moving altitude target, s, measured per airframe. The capture's tau is twice it. Unset, the inner loop's own `CAPTURE_LAG_S` (ATTLAW1): 5.8 for ArduPlane (AFC8b's SR22 under SITL), 3.0 for X-Plane's servos (XPB-034); 5.8 for one that states none. A value here wins for every inner loop. The engage logs which applies |
| `bank_max_deg` | 25 | HDG banks at the lesser of this and a standard-rate turn at `TAS` |
| `no_airspeed_bank_deg` | 15 | With `TAS` old, bad, failed or never written, the bank limit is the lesser of this and `bank_max_deg`: an unknown speed never gets the largest bank |
| `standard_rate_dps` | 3 | The standard rate |
| `take_s` | 2.0 | A request the inner loop has not taken in this long is refused |
| `lvl_engages` | true | LVL engages the autopilot when it is off |
| `pilot_disc_s` | 5 | A pilot disconnect's alert clears itself after this |
| `nav_bank_floor_deg` | 0 | NAV may bank up to this (capped at `bank_max_deg`) where standard rate allows less, but only as far as the stall gate below allows; 15 matches the flightplan plugin's `turn_bank_deg`, the bank the engine sizes its fly-by arcs at. 0 keeps HDG's rule. A safety cue (D5) |
| `stall_vs_kias` | none | The airplane's clean stall speed, KIAS. Optional: the floor and the speed protection use the larger of this and the profile's `IAS` aux `Vs` and `Vs0`, and log when the profile's is larger. They need a clean stall speed, this or the profile's `Vs`: `Vs0` only raises it, and alone (the flapped stall) leaves both off. A profile with `Vs0` above `Vs` turns both off; the check is on the values as loaded, so an owner's `Vs` under the shipped `Vs0` 40 does too. A shipped default never sets a limit (see "Shipped defaults" below). `nav_floor_vs_kias`, its old name, still works |
| `stall_k` | 1.3 | The stall margin both use: the floor's gate IAS >= k x Vs x sqrt(1/cos(bank)) (below 1.3 the floor is off), and the speed protection's minimum speed. `nav_floor_k`, its old name, still works |
| `roll_rate_dps` | 5 | The roll command's rate in ROL, HDG and NAV, and at every mode change and capture between them (ROLLIN1, below). LVL is not limited. 0 sends each mode's target as it is, and the inner loop rolls at its own rate. The default is the top-level preference `roll_rate_dps` (`preferences.yaml`), which the flightplan engine's fly-by turn lead reads too, so the engine starts the turn early by the roll-in this rate takes (ROLLIN2). A value here wins for this plugin and is logged at startup when it differs from the preference |
| `nav_lookahead_s` | 20 | NAV's gain: the intercept reaches 45 deg at the cross-track the airplane covers in this long at its groundspeed (0.72 nm at 130 kt), and a small cross-track decays with this time constant |
| `vor_gain` | 3.0 | NAV on a VOR (below): deg of intercept per deg off the course, 30 deg at full scale |
| `vor_cone_s` | 60 | NAV on a VOR: the longest the course is held through the station, a flag in the cone included; 60 s is 2.2 nm at 130 kt |
| `trim_effort_pct` | 5 | `AP TRIM` rises when the filtered pitch effort (`ILPEFF`) has stayed past this, percent of the servo's travel from trim, for `trim_hold_s`, wings within 10 deg of level (below). A safety cue |
| `trim_hold_s` | 10 | How long the effort must stay past `trim_effort_pct` |
| `trim_clear_pct` | 2.5 | `AP TRIM` clears when the follow-filtered effort has been inside this for 1 s |

The bank limit, the capture's lag and overshoot budget, LVL engaging the
autopilot, and the speed protection's limits are safety cues for Bill
(decision D5); the defaults are the brief's proposals. The speed
protection's were accepted as proposed on the FGCSPD card (AER-8762,
2026-12-23), k 1.3 shared with NAV's floor included.

## The modes

| Request | Shown (`APLAT` / `APVERT`) | Sent to the inner loop | Refused when |
|---|---|---|---|
| `AP`, off | `ROL` / `VS`, `ALT` armed when `ALTSEL` is ahead | `ENG`; `TRK` re-taken until the bank is under 3 deg, then held; `VS` at the current rate to 100 fpm, never past `ALTSEL`; `VSSEL` set to that rate (D2) | the inner loop is not ready; an input of the monitor is invalid or not independent; bank over 45 deg or pitch over 20 deg ("Out of limits: use LVL") |
| `AP`, on | disengaged, `APDISC` `PILOT`; the flight director stays on in the same modes | `DISENG` | never |
| `AP`, off, FD on | the flight director's modes and targets, the capture included (para 27a(6)); `VSSEL` is not touched | `ENG`; the targets of those modes | as `AP`, off |
| `FD`, off (autopilot off) | `FDENG`; `ROL` / `VS` at the current rate to 100 fpm, `VSSEL` set to it, as `AP` engages | nothing | an input of the monitor is invalid ("No attitude: FD not available") |
| `FD`, on (autopilot off) | `FDENG` false, no modes; the bars go old | nothing | never, even with the inner loop silent |
| `FD`, autopilot engaged | unchanged | nothing | always: "FD stays on while AP is engaged" |
| `HDG` | `HDG` | `HDG <bug made true with MAGVAR> <bank limit>`; a bug turned past 180 deg is flown 150 deg ahead the way it moved | neither AP nor FD on; no `HEADBUG` written; no `MAGVAR` |
| `VS` | `VS`, `ALT` armed when `ALTSEL` is ahead | `VS <VSSEL> <ALTSEL, or the end of the range>`; the rate follows `VSSEL`, held inside the vertical-speed limits (the aircraft profile's `ap_max_descent_fpm` and `ap_max_climb_fpm` from the preferences, else 2,500 fpm down, 4,000 up; a `VSSEL` past them is written back at the limit, "VS limited to 2,500 fpm down") | neither AP nor FD on; `VSSEL` 0 or never written; during a capture |
| capture | `APALTCAP` true, then `ALT`, `APALTREF` = `ALTSEL` | `VS <min(VSSEL, h / tau)> <ALTSEL>`, starting at h < VSSEL * tau, ending within 50 ft at under 200 fpm | |
| `ALT` | `ALT`, `APALTREF` the current altitude to 10 ft | `ALT <that>` | neither AP nor FD on |
| `IAS` | `IAS`, `ALT` armed when `ALTSEL` is set and more than 50 ft away | `IAS <IASSEL held inside the speed limits, to the knot>`, the pitch our own law's (below); the capture as from `VS` | neither AP nor FD on; `IASSEL` 0 or never written ("IAS refused: no airspeed set"); the speed protection unable to confirm the airspeed ("IAS refused: no cross-check", "... airspeed miscompare", "... no airspeed", "... no minimum speed"); during a capture |
| `NAV` | `GPS`, or `VOR` with a VOR radio on the HSI (`NAVSRC` 0 or 1); armed, `APLATARM` `GPS` or `VOR` over the lateral mode flown | `TRK <GPSCRS made true + intercept> <bank limit>`, the intercept atan(`XTRACK` / reach) clamped to 45 deg, toward the path; on a VOR `TRK <COURSE made true + intercept>`, the intercept 3 deg per deg off the course, clamped to 45 | neither AP nor FD on; no guidance (below); `GPSSRC` 1, "NAV refused: external navigator" (decision D4) |
| `LVL` | `LVL` / `LVL` | engages if off; `TRK` re-taken until level, then held; `VS 0 <ALT at the press>`, then `ALT` where the vertical speed passes under 100 fpm | (never out of limits) an input of the monitor is invalid or not independent |
| `DISC` | disengaged, `APDISC` `PILOT`; with the alert latched, acknowledges it | `DISENG` | never |

A press of the active mode cancels it: lateral to `ROL`, vertical to the
engage default (`VS` at the current rate). A new `ALTSEL` during a capture
cancels it. `APCAPS` is `AP,FD,LVL,HDG,NAV,VS,ALT,DISC` against an inner loop
that offers `HDG,TRK,ALT,VS` (D3, and FGCFD's `FD`), less what the inner loop does not offer,
less `NAV` in a database with neither the navigator keys nor the VOR keys, and `DISC` alone while the
inner loop is silent. `IAS` joins it (ILOOP5) only over an inner loop that
flies our pitch (`PATT`) and offers `IAS`, with a stall speed set and `GS` or
`AOA` in the database: `AP,FD,LVL,HDG,NAV,IAS,VS,ALT,DISC`.

## IAS (ILOOP5, fix-gateway#761)

IAS holds `IASSEL` on pitch at the power the pilot set: a GA flight level
change, `doc/own_inner_loop.md` section 3, flown by the guidance computer's
own law through any inner loop at attitude level. The inner loop holds the
`IAS <kt>` target and echoes it, as any target; X-Plane's (`xplane_inner`)
and the bench box (`ilbox`) offer it.

- **The law** is the speed protection's (`laws.speed_rate`) toward the
  target over 10 s (`laws.IAS_TAU_S`), in `speed.Hold`: the vertical speed
  now plus V / g times the speed's rate now less the rate wanted. The
  speed's rate damps it. Flown as commanded it has no standing error, drag
  included (AERO on fix-gateway#856). An integral takes out what the inner
  loop leaves by not flying the rate commanded (5 fpm per kt s, at most 500
  fpm, within 5 kt, and only while the speed closes at less than half the
  law's rate). It stops against the VS limits and a clip of the pitch
  command. Wound at the 15 deg clamp, a power cut took the speed 4.2 kt
  under the selection; frozen there, 0.8 kt. The rate wanted then goes to
  the flight-path law (ATTLAW1) at 0.1 g, as VS's does.
- **The limits.** The speed flown is `IASSEL` held inside the protection's
  minimum plus 5 kt and its maximum less 5 kt, so IAS never flies in a
  caution band; the minimum rises with the bank. A selection outside is
  flown at the limit, said once ("IAS limited to 83 kt") and never written
  back. The rate is inside the vertical-speed limits, and the protection's
  bounds act on it as on every mode.
- **Toward `ALTSEL`.** With `ALT` armed the rate never goes away from
  `ALTSEL`: at too little power for the climb the speed falls to the
  protection's minimum, which may then descend. The capture is VS's, from
  the rate the airplane has when it starts. With no `ALTSEL` ahead IAS
  trades height either way. So with `ALTSEL` above, a step up toward the
  level speed comes from the power's excess alone: 110 to 120 kt took
  about 40 s on X-Plane's SR22 at a 0.70 throttle, and a speed past the
  level speed is not reached (`doc/evidence/iloop5/`). The pilot is told:
  "IAS: add power" slow with `ALTSEL` above, "IAS: reduce power" fast with
  it below (AERO's option (2) on fix-gateway#856). A 10 s window opens
  when the `ALTSEL` rule is holding the rate and the speed is first 3 kt
  short on that side. The cue is said once, at the window's end, if the
  speed is still 3 kt short and has closed less than 1 kt over it, read
  through a 2 s smoothing. So it is judged over the window, not cycle by
  cycle, and a noisy needle does not restart it (Safety and Compliance,
  C3). An ordinary level acceleration, gaining at the power's rate, says
  nothing. It never covers a speed protection caution, and it clears once
  the speed is back within 2 kt or `ALT` is no longer armed. On the model,
  the power back from a climb said it at 101 to 103 kt true with 0 to 2 kt
  of needle noise, about 15 kt above the protection's band.
- **Only on a confirmed airspeed.** IAS flies the pitot, and a blocked one
  reads high in a climb: held on it alone the law pitches to its 15 deg
  limit and stays there (`tests/plugins/guidance/test_ias.py`, the mutant).
  So IAS is refused, and dropped, whenever the speed protection could not
  act: a miscompare, no second source, no airspeed, or no minimum speed.
  Dropped, it says "IAS lost: airspeed miscompare" and goes to `VS` at the
  rate IAS flew while last within 2 kt of its speed with the sources
  agreeing, which at the same power holds that speed, with `VSSEL` set to
  it, but never at more climb or descent than the airplane has now: a held
  rate of the other sign or larger is stale, and the rate now is flown. On
  the model's blocked pitot the held rate kept 99.6 kt at 12 deg of pitch,
  against the mutant's 90.4 kt at 15 deg. After a power cut to idle, the
  rate held before it (+1,200 fpm) stalled the airplane at 52.7 kt with
  the protection off; the rate now (-1,100) kept 78.0 kt.
  **What the cross-check cannot catch is lost as real speed under IAS**
  (Safety and Compliance on fix-gateway#856, C2): an error up to the
  miscompare's threshold (15 kt against the ground vector, 15% against
  AOA) is never seen, and without AOA a drift of 0.1 kt/s or less never
  latches, because the reference wind follows it. Under VS such an error
  leaves the speed alone; under IAS every knot of it is a knot of true
  speed lost. The last layers are the independent stall warning (FHA A3)
  and the pilot. The 15 deg pitch limit is not one: a stale rate reached
  it at idle at 52.7 kt in review.
- **Not judged by a mistrack row.** Section 7.2 has no IAS row yet: the
  monitors judge the attitude (9.11 item 4), the envelope and the limits.

## NAV (stage 2, brief section 4.5)

NAV flies the navigator the HSI shows, through the `GPSSRC` select outputs:
`GPSCRS` (the desired track, magnetic), `XTRACK` (nm, positive right of the
path) and `GPSTF`, with the engine's `FPLSTATE`. It sends the inner loop a
course over ground, `TRK = DTK + clamp(k * XTK, -45, +45)`, made true with
`MAGVAR`, at HDG's bank limit. k is set by `nav_lookahead_s`, from `GS`
(`TAS` when `GS` is invalid, never under 60 kt).

- **The turns are the engine's.** At a fly-by fix the engine moves `FPLCRS`
  to the next leg's course at turn start and measures `FPLXTK` from the turn's
  arc until its end (doc/flightplan_keys.md, `FPLfTA`). So NAV turns where the
  engine's turn starts and follows the arc the needle reads from; no turn rule
  lives in this plugin. The engine sizes the arc at its own 15 deg bank
  (`turn_bank_deg`); NAV may bank to the lesser of 25 deg and standard rate,
  about 20 deg at 130 kt, which leaves the inner loop room to catch up the
  roll-in it starts late and the gentle roll-out it ends with (AFC8b). On the
  stand-in at 130 kt the peak cross-track through a 90 deg turn is 0.10 nm,
  through a 60 deg turn 0.02 nm (`tests/plugins/guidance/test_nav.py`).
  **Below about 98 KTAS standard rate is less than the arc's 15 deg**, so the
  airplane cannot fly the arc and swings wide: 0.14 nm through 90 deg on the
  stand-in at 56 kt, 0.26 nm on ArduPlane SITL's own model at 56 kt
  (`doc/evidence/aer-8624-sitlnav1/`). `nav_bank_floor_deg: 15` lets NAV bank
  to the arc's bank there (0.03 nm on the stand-in); it is off unless set.
- **The floor's stall gate** (Bill, 2026-12-22; reviewed by Safety and
  Compliance, AER-8655, and AERO, AER-8656). NAV's bank limit is
  max(HDG's rule, min(`nav_bank_floor_deg`, acos((k x Vs / IAS)^2),
  `bank_max_deg`)). The floor can only raise NAV's bank above standard
  rate, and only as far as the stall margin allows. The IAS the gate reads
  takes a fall at once and a rise over 2 s, so a gust never opens it early.
  The floor opens 2 kt past the IAS at which the stall-limited bank first
  reaches the floor, follows the stall-limited bank down from there, and
  shuts when that bank adds nothing over standard rate. With IAS or the
  stall speed missing or invalid, NAV flies HDG's rule alone. At 15 deg the
  turn raises the stall speed by 1.7%, so this is a speed gate on when NAV
  may add load at low speed, about 1.42 Vs at k = 1.4, **not stall
  protection**: that is FGCSPD's, with an independent stall warning. Turn
  the floor off in icing, where no profile knows the stall speed.
- **Engage and arm.** Pressed within reach of the path (the cross-track at
  which the intercept is 45 deg) and closing on it, or within a tenth of that
  reach whatever the track, NAV engages at once. Elsewhere it arms over ROL,
  HDG or LVL (`APLATARM` `GPS`), and captures at that point. A press of NAV
  cancels it to ROL, or disarms it; LVL disarms it.
- **A plan edit or a direct-to** reaches NAV as a new desired track and
  cross-track from the engine, and is flown at once, without leaving `GPS`.
- **The missed approach point's suspend is flown** (GOMISS3,
  fix-gateway#863). With `FPLSUSPMAP` 1 NAV stays on, FROM the MAP on the
  final course's extension, as the needle reads, and a press there engages
  or arms on it. Fly the missed (`FPLCMD RESUME`) then makes the first
  missed leg active and NAV flies it from where the engine starts it: a CA
  holds the runway course to its altitude, a coded DF turn starts where
  the airplane is. Nothing turns before the press. The pilot's `SUSP` and
  vectors still refuse or drop NAV, and HDG takes over at a press. The
  flightplan plugin writes `FPLSUSPMAP` 1 before `FPLSTATE` and `FPLTF`,
  and 0 after them, and NAV reads it before and after them, so a cycle
  read across either change never sees the SUSP or the FROM without it.
- **Loss of guidance** drops `GPS` to `ROL`, wings level holding the track
  the airplane has, with `APMSG` "NAV lost: <why>"; an armed NAV disarms
  with "NAV disarmed: <why>". The same reasons refuse a press, "NAV refused:
  <why>". Never a held stale course: the ROL that replaces it is not
  restorable to `GPS` if the inner loop does not take it.

| Why | When |
|---|---|
| `GPS fix lost` | as `no GPS guidance`, while `GPS_FIX_TYPE`, once written, reads old, failed or below 3-D: the engine fails its guidance for that (AER-4217; FIXLATCH1) |
| `no GPS guidance` | `GPSCRS` or `XTRACK` old, bad or failed (the engine fails them with no position, NOLEG1); `FPLSTATE` old or bad |
| `SUSP`, `VECTORS` | `FPLSTATE` 3 with `FPLSUSPMAP` not 1 (the MAP's suspend is flown; the key old, bad or absent reads as not 1); `VECTORS` when `FPLPHASE` says so |
| `OBS` | `FPLSTATE` 4 |
| `no active leg` | `FPLSTATE` 0 |
| `past the last waypoint` | `GPSTF` FROM: the last leg flown past its fix, or a direct-to past its fix; not while `FPLSUSPMAP` is 1, where FROM the MAP is the path |
| `no magnetic variation` | `MAGVAR` old, bad or failed |
| `external navigator` | `GPSSRC` 1, until decision D4 is ruled |
| `nav source changed` | `NAVSRC` moved to another radio or between a radio and the GPS while NAV flies or is armed (VORNAV1) |

## NAV on a VOR (VORNAV1, fix-gateway#717)

NAV follows the source on the HSI, `NAVSRC`. With the GPS there (2 or 3, or
never written, its initial) it flies the plan as above. With NAV1 or NAV2
there (0 or 1) it flies that radio's course and needle, shown `VOR`, from the
`NAVSRC` select's outputs: `COURSE` (the OBS, magnetic), `CDI` (10 deg full
scale, positive with the course to the right), `CDIV`, `TOFROM` and
`NAVTYPE`. It never flies the GPS plan while a radio is on the HSI. Bill,
2026-12-25: NAV refused a VOR course for a GPS reason.

- **The law is angular.** No key carries a DME distance, so the intercept is
  `vor_gain` deg per deg off the course, clamped to 45 deg, added to the
  course made true with `MAGVAR`. The inner loop flies it as a course over
  ground, so the wind correction is its own. One degree is a smaller
  cross-track nearer the station, so the law is gentle far out and steep
  near it: its time constant is distance / (3 x GS), 20 s, the GPS law's, at
  about 2.2 nm at 130 kt (2.5 nm at 150 kt), and shorter inside. The station
  passage below takes over there. CDI saturates at 10 deg, so the law asks
  30 deg at most and the 45 deg clamp never binds.
- **Engage and arm.** Pressed within 1 deg of the course, or with the needle
  off its peg (under 0.95 of full scale) and the law's intercept no steeper
  than the one the airplane flies, closing, NAV engages at once; elsewhere it
  arms over ROL, HDG or LVL (`APLATARM` `VOR`) and captures there. The
  capture is bumpless (no step in the track asked), but with no DME it has no
  turn lead: a cut steeper than 45 deg inside about 4 nm overshoots, about
  0.24 nm for a perpendicular cut at 4 nm (AERO's review, AER-9199), and then
  tracks.
- **Station passage** (`station.py`). Near the station the needle swings and,
  in the cone, means nothing, so NAV holds the course over ground. The hold
  starts while TO when the needle moves faster than 0.5 deg/s, when its time
  to go (deviation over its rate, while growing; the time to the station on a
  track parallel to the course, and a brief benign hold on a capture
  overshoot) is under 20 s, when TO/FROM
  changes, or when a flag comes with the needle inside quarter scale (the
  angular law keeps the needle so near the centre that no other cue may come
  first). It ends when none of those has held for 3 s with the signal good,
  or `vor_cone_s` after it began. After a TO/FROM change the gain grows from
  0 as time since / 20 s: outbound the distance is about GS x that time, so
  the time constant stays at 20 s until the full gain is reached. The hold
  flies the live `COURSE`, so turning the OBS during it turns the airplane:
  that is how the outbound course is set at station passage.
- **Loss.** A flag (`CDIV` not 1, `TOFROM` 0, `CDI` invalid) is flown through
  in a hold up to `vor_cone_s` from its start, and elsewhere for 2 s, the tol
  of a GPS key; past that `VOR` drops to `ROL` as `GPS` does. The flag's clock
  starts again only after the signal has been good for 3 s, so a flag that
  flickers is lost on the clock of its first flag (Safety and Compliance,
  AER-9200: one good cycle in every 2 s had defeated both limits). While a
  flag is flown through, `APMSG` says "NAV<n> flagged: holding course", once
  per flag clock; it clears when the clock does (3 s of good signal), and
  "NAV lost: ..." replaces it. It never overwrites another message: a speed
  caution or any other stays its full 10 s, and the flag text comes back
  after it while the flag is still flown through (AER-9205). A changed source, a retuned radio, a localizer or no `COURSE`
  drop it at once. **Without DME, a lost signal on the TO side with the
  needle centred cannot be told from the cone**: that course is held for up
  to `vor_cone_s` before NAV is lost, with the flag said all the while. ROL
  would hold nearly the same track. Safety and Compliance found 60 s
  acceptable with the flag said (AER-9200); a cone longer than 60 s, high
  above a station, costs a nuisance NAV loss, never a silent one.
- **A supplemental receiver** (`NAVSUPP` 1, the SDR VOR) is coupled: Bill,
  AER-6245, "no adapter ever refuses NAV, LOC or APR coupling on `NAVSUPP` =
  1". Until SDRVOR4's caution exists the press says "NAV<n> is supplemental:
  not a certified receiver" on `APMSG`.

| Why (VOR) | When |
|---|---|
| `NAV<n> is a localizer, no approach mode` | `NAVTYPE` 2 or 3: coupled approaches are CAP-503's |
| `no VOR on NAV<n>` | `NAVTYPE` 0 or old: nothing tuned, or not a VOR |
| `no NAV<n> course` | `COURSE` old, bad or failed |
| `no NAV<n> signal` | a flag past the time above |
| `NAV<n> retuned` | `NAV<n>FREQ` changed while NAV flies or is armed |
| `no magnetic variation` | `MAGVAR` old, bad or failed |
| `no VOR guidance on this installation` | the database lacks a key of `NAVSRC`, `COURSE`, `CDI`, `CDIV`, `TOFROM`, `NAVTYPE` |

## Roll rate (ROLLIN1, fix-gateway#719)

Bill, on the Beelink bench, 2026-12-25: "The autopilot turns are very
abrupt." ArduPlane's GUIDED heading law asks 0.87 deg of bank per degree of
heading error, clamped to the bank limit sent, so any turn of more than
about 30 deg asked for the whole limit at once, and the SR22 under SITL
rolled to it at 25 to 30 deg/s. A change of mode or a capture could swing
the command from one side to the other in one step.

So the guidance computer keeps its own roll command: the flight director
law's bank toward the mode's target (the turn-rate law below, to the bank
limit), moved at no more than `roll_rate_dps`, 5 deg/s, from the
airplane's bank at the engage. 5 deg/s is the heading-select roll rate of
the S-76 autopilot the FAA's William J. Hughes Technical Center used in
flight tests (FAA-H-8083-16B p. 7-5, Figure 7-3, marked a sample), and the
top of the roll-in rates TERPS's SOIA design assumes (Order 8260.3G p. E-17,
Appendix E para 6a: 3 deg/s nominal, up to 5, at a 15 deg bank). Neither is
a requirement for a light-airplane autopilot; together they support 5 deg/s
as a normal, conservative rate. AERO reviewed the rate and the turn lead
(AER-9017): keep 5, do not scale it with TAS, since a constant rate already
rolls in longer at the larger bank a higher TAS needs. The inner loop is
then sent (`laws.shape_turn`):

- **caught up** (the command within a cycle's roll of the law): the mode's
  target at the mode's bank limit, as before;
- **rolling in** toward the law's bank: the mode's target, at a limit of the
  command plus a cycle's roll (0.5 deg, never under 0.5 deg), so the inner
  loop banks as its own law asks up to the ramp and no further;
- **rolling out or back** faster than the target alone allows (a reversal,
  ROL taking the track it has): an aim on the command's side, 2 deg per
  degree of the command ahead of the heading or track, at the same limit, so
  the inner loop holds the command and comes back through level at the rate.

While a roll is shaped the target goes out every 10 Hz cycle, from the
first to the one that ends it, then at 2 Hz again. `FDROLL` is the roll
command, so the bars move at the same rate. LVL is the recovery (brief
4.6): its command is the law's at once and the inner loop rolls at its own
full rate. The response check allows a turn that starts banked the other
way the time the rate takes to unwind it (`monitor.Lateral`).

**The turn-rate law (ILOOP4, fix-gateway#760).** Where our own law flies
the bank, at the attitude level and with the flight director alone, HDG and
TRK (and NAV, through its track) bank for a turn rate, not by a fixed gain
(`doc/flight_guidance.md` 3.6.4; AERO 12a on #731):
`phi = atan(k psi_e)`, with `k = V / (g tau)`, `tau` 7.6 s
(`laws.TURN_TAU_S`), held within 0.5 and 1 deg per deg (`laws.turn_gain`),
to the bank limit. Inside those bounds the heading closes on `tau` at any
speed: the turn rate `g tan(phi) / V` is the error over `tau`. `tau` puts
`k` at 1 at 145 KTAS, AERO's basis, so from about 145 KTAS up the law is the
fixed 1 deg per deg it replaces; below, it asks less bank per degree, 0.69 at
100 KTAS, where the fixed gain closed the heading in 4.9 s against 7.6 (the
model test `test_at_attitude_level_hdg_closes_on_the_same_time_at_any_speed`).
Engaged on a provider that flies the target itself (ArduPlane), the roll
command keeps 1 deg per deg: it only shapes that provider's own law (0.87),
and a command below it would let the provider's bank step up where the ramp
ends. With no true airspeed the law is the fixed gain. The lateral monitor
expects half the bank the law asks (`monitor.Lateral`, HDGMON1).

**What an inner loop must meet for this** (ours, D7 and section 11 of the
brief, as well as ArduPlane): fly the lateral target at no more than the
bank limit sent, following a limit that moves every 0.1 s; bank to the limit
for a heading error of 2 deg per degree of the limit or more (at least 0.5
deg of bank per degree of error); ask no more than 1 deg of bank per degree
of error near the target, the flight director's gain, or it steps up when
the limit opens; and roll at 5 deg/s or more, with the rate left
unlimited for LVL. ArduPlane asks 0.87 deg per degree (`GUIDED_P` 5000
centidegrees per radian, its default) and the SR22 rolls at 25 to 30 deg/s.

## The flight director (FGCFD)

`FDENG` is the flight director's own state, not `APENG`'s. With the
autopilot off the guidance computer runs every mode above on its own laws,
asks the inner loop for nothing, and shows a requested mode at once: there
is no inner loop to take it. The bars are those laws' commands toward the
same targets the inner loop would be sent (brief section 5):

- `FDROLL`: the turn-rate law's bank toward the heading or track, to the
  bank limit, moved at the roll rate outside LVL (above). `ROL` commands wings
  level, then the track held.
- `FDPITCH`: a flight path law (ATTLAW1; `doc/flight_guidance.md`
  section 5), to +/-15 deg. The vertical speed wanted is `VSSEL` in `VS`,
  the capture's falling rate, in `ALT` the height to go over the capture's
  tau, to at most 1,000 fpm (engaged at attitude level, over 5 s to at most
  500 fpm, below), and in `LVL` 0 fpm until the climb or descent
  has stopped. The bars move toward it at 0.1 g (0.2 g in `LVL` and
  `ALT`, the attitude-level provider's band, 0.25 g before ATTBOUND1; 0.2 g
  while the speed protection flies a bound, and the recovery's +0.5 / -0.3 g
  outside the engage envelope: ATTLAW2, below), the law reads `VPATH` for the
  path when an inertial source writes it, and a trim takes out a steady rate
  error on `VS`.

Without valid attitude, air data or `TAS` the bars are not written, go old
after their 1 s tol, and `APMSG` says "FD: no command". An engage turns the
flight director on. It stays on while the autopilot is engaged, with the
inner loop's commands as its bars, and after any disconnect it stays on in
the modes the autopilot had, its bars from our laws again. `FD` turns it off.
A change of quorum leader turns it off with the autopilot.

## Verification

- **Taken** (brief 7.1). A new mode is shown only once the inner loop echoes
  its target on `ILLAT` or `ILVERT`, and `AP` only once `ILENG` is true too.
  Not taken within `take_s`: refused on `APMSG` ("HDG not taken by the inner
  loop"), the mode before it restored; an engage not taken is disengaged.
  ArduPlane echoes the altitude target but not the heading (below).
- **Flown** (brief 7.2), measured and said, never a disengage: a turn with no
  bank toward the target in 5 s, or the wrong way for 2 s, both later by the
  time the roll rate takes to unwind a bank the other way (ROLLIN1); a heading more
  than 10 deg off for 10 s (in NAV, once its target has been steady for 10 s:
  while the intercept moves, a bank toward it is enough, and none for 5 s, or
  the wrong way for 2 s, is the mistrack; `MOVING_TARGET_MODES`,
  `monitor.Lateral`; HDG unchanged); a vertical speed outside 30% or 200 fpm for 10 s
  after 15 s, or the wrong sign for 5 s; an altitude more than 200 ft off for
  5 s; a target that stops echoing for `take_s`; the inner loop's commanded
  roll or pitch (`ILROLL`, `ILPITCH`) more than 10 deg from the flight
  director law's for 3 s (FGCFD). Each is said once on `APMSG`,
  "HDG mistrack: no bank toward the target", logged, and raised as `AP
  MISTRACK` (below) while it holds; FGCFD's comparison too, as section 9.6
  says of every mistrack.
- **The monitor's inputs**: `ROLL`, `PITCH`, `TRACK`, `ALT` and `VS`. `AP`,
  `LVL` and every mode change are refused while one is old, bad, failed, or
  seen written only once since it was last invalid (the first-message rule),
  and while the inner loop's plugin (the writer of `ILENG`) also writes one
  ("Monitor not independent: ROLL from the inner loop"). Engaged, a lost
  input is said ("Monitor lost: ROLL"), raises `AP MISTRACK`, and the
  autopilot stays on (brief 7.3). The inner loop's own attitude and datum
  (`ILAROLL`, `ILAPITCH`, `ILDATUM`) lost is "Monitor lost" too.
- **Measured for the record**: each capture's overshoot past `ALTSEL` over
  30 s, and LVL's recovery from when the inner loop took it (the bank and
  pitch then, the worst bank, the slowest roll toward level, the time until
  level held 2 s). They are logged and in the plugin's status.

## The monitors as alerts (FGCMON)

Brief sections 3.1, 4.6, 7.2, 7.3, 9.5 and 9.6. The guidance computer writes
three verdicts and a heartbeat (`database/guidance.yaml`); the CAS plugin
raises its lines from the verdicts (`doc/plugins/cas.md`). The numbers are
the brief's proposals, for decision D5 (`monitor.py`).

| Key | CAS line | Level | Holds while engaged and | Then |
|---|---|---|---|---|
| `APMISTRK` | `AP MISTRACK` | caution, held 5 s | a mistrack above holds, a target is not echoed, or the monitor lost an input | nothing: the pilot decides |
| `APMISCMP` | `AP MISCOMPARE`, `HANDS ON THE CONTROLS` | warning, held 5 s | `ILAROLL` or `ILAPITCH` more than 5 deg from `ROLL` or `PITCH`, or `ILDATUM` over 100 ft, for 2 s | nothing: one of two attitude sources is wrong |
| `APLIMIT` | `AP LIMIT`, `HANDS ON THE CONTROLS` | warning, latched | bank past `bank_max_deg` + 10 deg, or pitch past 20 deg, for 2 s | `AUTO` disengage, and `APHBEAT` stops until the disconnect is acknowledged |
| `APSPD` 1, 2 | `AP MIN SPEED`, `AP MAX SPEED` | caution, held 5 s | the speed protection (below) near or holding a limit, with the autopilot or flight director on | the bound on the vertical speed; nothing disengages |
| `APSPD` 3 | `AP SPD MISCOMPARE` | caution, held 5 s | the airspeed not trusted: the sources apart, no second source, or no airspeed | nothing: the protection does nothing either |
| `APTRIM` 1, 2 | `AP TRIM`, `TRIM NOSE UP` or `TRIM NOSE DOWN` | caution, not held | the autopilot holding a steady pitch effort (below) | nothing: no mode refused, no disconnect held |

**Recovering** (brief 4.6). LVL, or `AP` engaged outside the envelope (it
engages to 45 deg of bank), starts outside it, and the limit would disengage
the recovery 2 s in. So until the attitude is first inside the envelope, the
envelope monitor tests the trend: bank or pitch 3 deg further from level than
the best reached, for 2 s, or still outside 10 s after the inner loop took
it, is `AP LIMIT`. Then the limit.

**The heartbeat** (brief 9.5). `APHBEAT` is bumped at the end of each 10 Hz
cycle, after the monitors ran; a hung cycle, a lost quorum lead or a stopped
plugin stops it. `AP LIMIT` stops it too, so the clutch driver (row FGCDISC)
drops power even if the inner loop ignores the disengage. A lost input does
not stop it: the monitors ran and raised "Monitor lost" (brief 7.3). It
starts above the count on the bus, so a restarted plugin never repeats one.

## Speed protection (FGCSPD)

Brief section 9.7, fix-gateway#623. The pilot owns the throttle, so VS, the
capture, ALT and LVL fly a speed the power sets: a climb at too little power
slows toward the stall, and with the engine out ALT and LVL pitch up as the
speed decays. The protection bounds the vertical target, in `speed.py` and
`Guidance._protect`:

- **Limits.** The minimum speed is `stall_k` x Vs x sqrt(n), n = 1/cos(bank),
  on NAV's floor's stall speed (`stall_vs_kias` and the profile's, above). The
  maximum is the profile's `IAS` aux `Vne` less 10 kt. Within 5 kt of either,
  `APSPD` is 1 or 2: `AP MIN SPEED` or `AP MAX SPEED`, and `APMSG` "Speed low:
  add power" or "Speed high: reduce power". Each side is off without its
  speed, and the log says which side and why, once each engage: "Speed
  protection: minimum speed off: no stall speed (...)", "maximum speed off:
  no Vne (...)", or "minimum speed off: IAS.Vs0 65.0 above IAS.Vs 60.0".
- **Shipped defaults** (STALLPROF1, AER-8909). `init_data/default.ini` sets
  `IAS.Vs = 45`, `Vs0 = 40` and `Vne = 140` so the airspeed tape has arcs;
  they are no one's airplane and set no limit. The database marks an aux a
  shipped default while it holds what the package's own copy of its init
  file says (`db_item.owner_aux`, `database.shipped_init_file`); the
  guidance computer reads only the others. The package's copy is found from
  where the file resolves to under the config directory, however
  `default.yaml` names it (`{CONFIG}/...` or a path); the gateway logs each
  init file the package ships no copy of, whose values all count as the
  owner's. The owner's profile counts: the configurator's `aircraft.ini` (a
  file the package does not ship), an edited line in a shipped file, or a
  write of another number. An unedited example file
  (`airplanes/cessna/c170b.ini`, `engines/rotax/582.ini`) does not. The
  package's exact number, left in a shipped file or written again by an owner
  who means it, reads as a default: no limit, and the log says so. State it
  in `aircraft.ini` or as `stall_vs_kias`. `tests/test_shipped_aux.py` pins
  the three shipped lines: a release that changed one would turn an older
  edited copy's number into a limit.
- **The bound.** Inside the band, the vertical speed is capped at the rate
  that takes the speed to the minimum in 10 s on pitch at today's power
  (`laws.speed_rate`), plus a one-sided integral of the error (at most 500
  fpm), or held at least at the one that takes it to the maximum. The inner
  loop must be able to sink faster than the airplane does at idle at the
  minimum speed (ArduPlane: `TECS_SINK_MAX`; FGCCI sets 10 m/s). While a bound is flown the inner loop is sent `VS <rate> <alt>`,
  toward the mode's own altitude when the rate is that way, else toward the
  end of the range; `APMSG` says "Min speed: holding 78 kt". At idle that is a
  glide: ALT and LVL give up altitude. The mode shown does not change, the
  vertical mistrack is not judged meanwhile, and the mode's own target returns
  as the power allows: ALT climbs back to the altitude it held. The floor is
  never a climb: over-speed slows a descent, at most to level.
- **The cross-check.** It never acts on `IAS` alone. The ground source is
  `TAS` against `GS` along `TRACK` (made magnetic) less a reference wind that
  follows `WINDSPD`/`WINDDIR` at 0.1 kt/s: the triangle computes its wind from
  `TAS`, so the live wind would absorb a pitot's error. The `AOA` source, with
  `AOA`'s `0g` and `Stall` aux set by the owner, is Vs x sqrt(n / r), r the
  AOA's fraction from zero lift to the stall. The package's own `0g` -1 and
  `Stall` 15.5 (`default.ini`) are no one's airplane and count as unset, as
  the shipped airspeeds do; the log says "AOA cross-check off". On the bench's
  SR22 they put the AOA's speed more than 15% off at cruise, and the
  protection stood in miscompare from the engage (AER-8909). 15 kt (15%) apart for 2 s, no second source, or
  no airspeed is `APSPD` 3, `AP SPD MISCOMPARE`, "Speed protection off: <why>",
  and the protection does nothing until the sources agree for 10 s. The band
  starts only when every source puts the speed in it, so a pitot reading low
  alone never pitches the airplane down while the miscompare builds.
- It is supplementary to the independent stall warning, never the only one,
  refuses no mode and disengages nothing. Its verdicts are in the status
  (`Speed`) and the log.

## Out-of-trim sensing (APTRIM1)

Brief section 9.9, Bill's decision D8 (fix-gateway#718, 2026-12-25). There is
no pitch trim servo and the pilot owns the throttle and the trim, so the pitch
servo holds every power or trim change as a standing force, and any release
lets it go at once. On 2026-12-25 the X-Plane SR22 on ArduPlane held 53% of its
elevator travel nose down for 27 minutes against a trim near full nose up; at a
release the nose went from level to 27 deg up in 0.7 s and to 77 deg in 4 s. In
`trim.py` and `Guidance._watch_trim`:

- **The input** is `ILPEFF`, the pitch effort the inner loop is holding (percent
  of its servo's travel from trim, nose up positive; `doc/inner_loop_keys.md`),
  from its second write on. With none, there is no `AP TRIM` and nothing else
  changes: an inner loop that cannot sense it is not a lost monitor.
- **Steady, not a gust or a turn.** Filtered over 3 s; past `trim_effort_pct`
  for `trim_hold_s` raises `APTRIM`. With the bank past 10 deg the verdict is
  frozen: a turn's nose-up effort is not out of trim (in that flight a 22 deg
  bank swung the effort 75 points), so nothing rises or clears, and the hold
  pauses (it counts level time past the limit), so the bank excursions of
  turbulence or a NAV correction do not keep it from rising.
- **Enough to trim by.** `APTRIM` 1 is `AP TRIM` `TRIM NOSE UP`, 2 `TRIM NOSE
  DOWN`: the way the servo pushes is the way to trim, as Garmin's G1000 elevator
  mistrim caution (190-00595-00 Rev. A, page 323). Once up it follows the
  effort on a 0.5 s filter each cycle and clears after 1 s inside `trim_clear_pct` (a gust's swing through the band is not trimmed: Safety F5), with
  no CAS hold, so the pilot trims the way it says until it goes out, and a
  brisk trim run is not carried past zero by the 3 s filter's lag. Trimmed through
  zero and past the limit, it rises the other way after its own hold.
  `APMSG` says it once as it rises: "AP TRIM: trim nose down, the autopilot
  holds 53% nose down".
- **Lost data is not trimmed.** With `ILPEFF` invalid while engaged, the
  verdict is frozen and the hold pauses: a caution showing stays.
- **A caution, never a lockout.** It refuses no mode, holds no disconnect, and
  is 0 with the autopilot off or the flight director alone.
- **The limits** (5%, 10 s, 2.5% for 1 s, 3 s, 10 deg, 10 s settle) are design
  choices: AC 25.1329-1C para 45d (pages 28-29) asks for a timely alert of a
  sustained pitch command with thresholds that are not a nuisance, and names
  no number; nor does Garmin. Measured against Safety and Compliance's line,
  set before the flights: 4 s hands off, at most 5 deg and 0.25 g (AC
  25.1329-1C: 1 s to recognize, 3 s to react in cruise). On X-Plane's SR22 a
  release hands off pitched the nose up 4.2 deg in 4 s at 4%, 7.5 at 8% and
  24.0 at 20%, about 1 deg per point (APTRIM1 xp3, xp4), so 5%; Bill chose it
  on the card of 2026-12-27. On the 2026-12-25 replay it rises 33 s after the
  engage, 27 minutes before the release
  (`tests/plugins/mavlink/test_aptrim_replay.py`). The flights and their
  numbers are in `doc/evidence/aer-8979-aptrim/`.
- **Not at the engage.** For 10 s after an engage the hold waits: on X-Plane
  the inner loop pulled out of the release's dive at 35% for 4 s, a maneuver,
  not a trim.
- **Not covered:** a release within about 11 to 20 s of a power or trim change
  (the 3 s filter and the 10 s hold, longer for a change near the limit), or
  within about 20 s of an engage (the 10 s settle first); a standing effort
  below the 5% limit, never announced (a release just under it is about 5 deg
  nose up at 4 s on the SR22); a change made during a sustained turn,
  announced only after the rollout; and an inner loop that cannot sense its
  effort (no elevator output: elevon, V-tail), which has no AP TRIM, logged
  only. AP-10 credits AP TRIM only where the effort is sensed.

## Disengage

`DISC`, and `AP` while engaged, are the pilot's: `APDISC` with `APDISCSRC`
`PILOT`, cleared after `pilot_disc_s`. Everything else is `AUTO` and waits for
`DISC`: the inner loop dropping out (`ILENG` false; `APMSG` is its `ILMSG`,
for example "ArduPlane mode FBWA" or "Commands stopped"), its keys going old
("Inner loop lost"), a change of quorum leader ("Lane change"), an inner
loop found engaged that this computer did not engage, and `AP LIMIT`. The stick's disconnect
switch reaches this plugin only as `ILENG` going false, so it shows as `AUTO`
until FGCDISC carries the switch across the interface.

`ILCMD` carries the targets again every 0.5 s while engaged. An inner loop
that hears nothing for 2 s disengages itself (`COMMAND_LOSS_S`): the
bench's stand-in for the clutch driver's release (brief 9.5).

## X-Plane as the inner loop (ATTX1, ATTKEYS1)

Bill ruled on 2026-12-26 that the inner-loop seam moves to commanded pitch and
bank (`doc/flight_guidance.md` section 3.6, decisions D9 and D10). The
`xplane_inner` plugin (`src/fixgw/plugins/xplane/inner.py`) is the first inner
loop at that level, on both axes (`PATT,RATT`), for simulators only.

- **What flies what.** The guidance computer writes its own flight director
  command on `ILPCMD` and `ILRCMD` every 0.1 s (`doc/inner_loop_keys.md`,
  "The attitude keys"). The plugin turns X-Plane's servos on, sets
  `override_flightdir` and writes that pitch and bank to X-Plane's flight
  director at 20 Hz. X-Plane's servos fly it and its electric trim runs
  (XPB-034). So the modes and the laws are ours, and the attitude loop and
  the trim are X-Plane's.
- **X-Plane's own modes are not flown** while the override is set, and its
  panel may show any of them. The glass and the head show ours.
- **The throttle is the pilot's.** Pitch flies the path; speed is the
  pilot's, with the speed protection acting through the same command.
- **It lets go** on `DISENG`, when commands stop (`ILCMD` for 2 s, either
  of `ILPCMD` and `ILRCMD` for 1 s; at 0.3 s it flies the last pair and says
  "Commands old"), when X-Plane stops answering, when X-Plane's servos drop
  by themselves, and when the plugin stops. It clears the override and turns
  X-Plane's servos and flight director off, so the yoke is the pilot's.
- **A gateway that dies engaged leaves X-Plane flying the last command**
  (XPB-035). Disconnect in the sim, or start the gateway again: the plugin
  clears the override at its start.
- **The monitors compare the simulator with itself.** X-Plane is the
  airplane, the servos and the sensors, so the plugin declares itself a
  simulator's inner loop and the guidance computer does not refuse it as
  "Monitor not independent" for a monitored key that X-Plane alone writes.
  A key another plugin writes as well is still checked (9.11). The status
  says so. `AP MISCOMPARE` proves
  nothing on it; `AP MISTRACK` and `AP LIMIT` work as on any inner loop.
- **X-Plane's servos oppose a hand on the yoke and trim against it**
  (XPB-037). Disconnect first, as on any autopilot without control wheel
  steering.
- **`ap_off` stands down.** The `xplane` plugin's adapter that keeps
  X-Plane's own autopilot off (XPAPOFF1) presses nothing while this plugin
  holds the inner-loop keys.

## The law's protections at attitude level (ATTLAW2)

At attitude level the inner loop flies the pitch our law sends, so the
protections that lived with the law in the inner loop are the guidance
computer's (`doc/flight_guidance.md` 3.6.4; `doc/own_inner_loop.md`
sections 3 and 4). In `laws.py`, `monitor.py` and `computer.py`:

- **Anti-windup.** While the command is held at a limit, ours (+/-15 deg)
  or the inner loop's, the trim and the rate wanted stop in the direction
  that drives further into it and stay free the other way. The inner
  loop's limit is seen on `ILPITCH`, the command as flown: a pitch past
  every command sent in the last 1 s (a provider's echo may be that old),
  held over 0.5 s with `ILPITCH` closing on the commands at under
  0.5 deg/s, is a clip. A closing gap is the provider slewing toward the
  command, and moves no trim; nor does `ILPITCH` in the first 1 s after
  the engagement's first command. the trim is back-calculated to it, and
  the clip is logged once ("the inner loop clips the pitch command by
  -2.1 deg"). So the law leaves a limit as soon as it asks less: VS 0 after
  a climb against a 4 deg clip stops in 4 s and 29 ft, where the trim wound
  to the clamp took 12.7 s and 126 ft.
- **The slews.** The rate wanted moves at 0.1 g, 0.25 g in `LVL` and `ALT`,
  0.2 g while FGCSPD flies a bound, and in the recovery band at +0.5 /
  -0.3 g. The band is keyed on the airplane: in from a pitch outside -10 to
  +15 deg or a bank past 45 deg, out after 2 s inside -8 to +13 deg and
  40 deg. The recovery's rate is kept until its slew arrives, so the bars
  do not step at the band's edge.
- **Unload, roll level, then pull.** In the band, or in `LVL`, banked past
  30 deg the law follows the path the airplane has and adds no pull (it does
  not bound the load factor at 1 g); `LVL`
  rolls level at the full rate, and the pull starts under 30 deg. From 45 deg
  of bank and -1,500 fpm on ATTSIM1's SR22 that held 1.02 g while banked
  (1.26 g before), for 43 ft more height lost. On X-Plane, 1.29 g against
  `dev`'s 1.64, with no climb after where `dev` climbed to +431 fpm; the
  peak is X-Plane's servos coming on (`doc/evidence/attlaw2/`).
- **ALT's entry clamp.** Entered with a rate toward the target, ALT asks
  toward it no more than the rate wanted at the switch, falling from there.
  It binds at the hand-over from any capture whose tau is over ALT's.
- **ALT's own tau** (ALTTAU1). At attitude level ALT flies the height to go
  over `laws.ALT_TAU_S`, twice the flight-path loop's lag (5 s), to at most
  500 fpm (`laws.alt_rate`; `doc/flight_guidance.md` 3.6.4), not the
  capture's tau from the provider's lag. A 200 ft displacement comes back
  at 500 fpm, not 1,000. Beside a target-level provider the comparison law
  keeps the capture's tau.
- **Air data lost.** Engaged at attitude level, the change of `VS` over
  each window of 5 to 15 s is compared with the change of a vertical speed
  no air pressure moves. That is `GS x tan(VPATH)` where both are written,
  else `ANORM` integrated (`g cos(pitch) (n cos(bank) - cos(pitch))`),
  lagged 1 s as the VSI lags. Disagreeing by more than 300 fpm, plus
  0.02 g of accelerometer bias over the window, plus 1 s of the
  reference's rate at each end of the window, for 1 s is an `AUTO`
  disconnect, "Air data lost". A
  blocked static port freezes `ALT` and reads `VS` 0, flagged good, and our
  law would chase it to the pitch clamp. A change of angle of attack (flap,
  speed) moves neither vertical speed, so it is never a loss. With neither
  reference there is no check: the log and the status say so. The status
  keeps the check's reference, the last loss and the clips. With the
  flight director on alone the same check runs (FDAIR1): a loss stops
  writing `FDPITCH` and `FDROLL`, says "Air data lost" on `APMSG`, and
  keeps the modes. The bars stay away, after an automatic disconnect for
  air data lost too, until `FD` is pressed off and on or an engage is
  taken. After any other disconnect the check goes on from the
  autopilot's, not afresh.

## ArduPlane as the inner loop, as read in SITLAP1

From ArduPlane 4.7.2 SITL, on its own plane model and through the AFC8b
X-Plane kit (`doc/evidence/aer-8434-sitlap1/`):

- The altitude target ArduPlane flies is `GLOBAL_POSITION_INT.alt` plus
  `NAV_CONTROLLER_OUTPUT.alt_error`; `ILVERT` is that, read back. A
  `GUIDED_CHANGE_ALTITUDE` to 114.93 m read back as 115.05 m, then 114.94 m.
- Nothing echoes the heading: `target_bearing` is the bearing to GUIDED's
  location, and `POSITION_TARGET_GLOBAL_INT` stays at the altitude GUIDED was
  entered at. `ILLAT` is the target sent, so a heading taken and not flown is
  caught by the response check alone.
- With the pilot's throttle (`SERVO3_FUNCTION 1`) ArduPlane holds height on
  pitch alone; `TECS_SPDWEIGHT 0` is the setting that makes TECS do so.

## Two or more gateways

Only the quorum leader reads requests, commands and writes. A follower is
silent. A new leader that finds the inner loop engaged disengages it, `AUTO`
"Lane change" (brief section 2), at least until a hand-over test exists.
