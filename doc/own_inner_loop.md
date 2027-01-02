# Our own inner loop, pitch axis first (ILOOP1)

**Status:** design record, 2026-12-25, AVIONICS (AER-8981, fix-gateway#720). **ILOOP2 built the
core and the box** (fix-gateway#721, AER-9184): see "As built" below. **ILOOP3 built the tune
sequence** (fix-gateway#754, AER-9263): see "As built (ILOOP3)". **ILOOP4 built section 6's
turn-rate law** (fix-gateway#760, AER-9634): see "ILOOP4, in part". **Reviewed** on fix-gateway#731 at `b3501ea4`, and every finding is folded in:
AERO, the control laws (12 findings, marked "AERO n"); Safety and Compliance, the failure cases (12,
"S&C n"); Architecture, the interface (7, "Arch n").
**Ruling:** decision D7 of `doc/flight_guidance.md` section 15, brought forward from AFC6b. Bill,
2026-12-25, flying the Beelink bench: "Yes we should start the inner loop now if that is the next
step to add this functionality. ... We shouldn't wait for hardware validation to try to fix it."
**Simulator only.** Nothing here moves a servo in an aircraft. FGCDISC's bench gate
(`doc/flight_guidance.md` 9.10) stays in front of that, and applies to this box's firmware as it
does to ArduPlane's.

## Rescoped by ATTSEAM1 (2026-12-26)

Bill ruled on 2026-12-26 that the seam moves to commanded pitch and bank (decision D9,
`doc/flight_guidance.md` 3.6). ATTSEAM1 (fix-gateway#757) rescopes this record. Where the sections
below disagree with this one, this one holds.

- **Steps 1 and 2 of section 3 move to the guidance computer.** The target-to-rate law and the
  rate-to-pitch law, with its flight-path integral, are the guidance computer's laws, so the bars
  and the autopilot are one law (3.6.4). Step 2 moves in its absolute form, so its gain stays
  ours whoever the provider is (`doc/flight_guidance.md` 3.6.4). ATTLAW1 (fix-gateway#772) tunes
  them; ATTLAW2 moves their protections: every anti-windup clamp (back-calculated from `ILPITCH`
  across the bus), the ALT entry clamp, step 1's slews, and the recovery's unload-roll-pull order.
  It **adds** section 4's air-data response check to the guidance computer; the core keeps its own
  (below). Their text stays here as the design those rows build from. **ATTLAW2 built them**, on
  ATTLAW1's law rather than step 2's form, and the response check compares VS with an inertial or
  geometric vertical speed rather than with the pitch: 3.6.4, "As built".
- **The core is step 3, in pitch and in roll**: a commanded attitude to a surface, its limits
  (section 4's table, the AOA limit), its recovery limits, the bumpless engage, and `ILPEFF` for
  `AP TRIM` (section 5). It reads `ILPCMD` and `ILRCMD` and offers `PATT,RATT`. The turn-rate law
  of section 6 (AERO 12a) moves to the guidance computer as written, replacing `fd_roll`'s fixed
  gain; the core keeps only the aileron law and the clamped `q_turn` and `de_turn`. Section 4's
  recovery band is +0.5 / -0.3 g about 1 g wings-level, and the normal band is about
  `1/cos(phi)` only up to the 60 deg where `q_turn` goes to 0 (AERO on #777).
- **Both axes in the first slice, and no ArduPlane delegate.** The core drives X-Plane's servo
  entry, which takes a write only with X-Plane's servos off and then adds to the pilot's yoke
  (XPB-036). So nothing of X-Plane's or ArduPlane's can fly the other axis beside it. The roll
  half is section 6's step-3 shape, small once the heading law has moved, so ILOOP4 folds into
  ILOOP2. The relay, the per-axis pass and the `ilpitch` position of section 1 go; the bench
  gains a `core` position.
- **The trim is ours to report, not to run.** Under the servo entry X-Plane's trim does not move
  by itself (XPB-036). The core flies against the standing force and reports it on `ILPEFF`,
  which is the aircraft's case too: no trim servo (D8, 9.9).
- **Sensor losses** (section 4). Unchanged, except that a lost altitude or vertical speed also
  stops the guidance computer's command. The core keeps its air-data checks, the blend and the
  response check, because the altitude and rate bounds of `doc/flight_guidance.md` 9.11 use its
  own air data. It still disengages at once on "Air data lost": it cannot hold them blind.
- **The tests.** CI flies the core through `ctypes` on ATTSIM1's model (fix-gateway#774), not
  JSBSim's c172, which stays for ILOOP3's second airframe. Section 8's session compares the core
  with X-Plane's servos (`attitude`) and, after ATTAP1, with ArduPlane at the same seam.

## As built (ILOOP2, 2026-12-27)

- **The core** is `ilcore/` at the top level: step 3 in pitch and roll, section 4's limits, the
  recovery, the AOA limit, the losses, the response check, the bumpless engage, anti-windup on every
  clamp, and `ILPEFF`. Its README gives the numbers and where each comes from.
- **The box** is `fixgw.ilbox`, a process of its own (`python -m fixgw.ilbox`). `IlBox` is an
  `InnerLoop` that offers `PATT,RATT`. It runs on a parent backed by netfix, with the core through
  ctypes, and drives X-Plane's servo entry with the pilot's yoke live (XPB-036). A yoke held off
  centre freezes the integrators. The register lists it as a `sim` writer, `ilbox`.
- **One writer, both ways.** `InnerLoop._open` stays off while another writer has written an `IL*`
  state key within its tol. The box's netfix parent records any other writer's write, and the box
  stops with "Second inner loop" when it hears one.
- **The bench** gains `core` (`tools/sitl_bench/sitlbench.py`). The service runs the box there.
- **CI** builds the core and runs its vectors (`make -C ilcore all check`). `tests/ilbox/` flies the
  guidance computer's own modes through the real box and core. The plant is ATTSIM1's SR22 flown from
  its surfaces: a short period and roll mode fitted to X-Plane's servo entry
  (`tests/sr22_surface.py`, `doc/evidence/iloop2/fit_surface.py`).
- **Where it departs from this record, or leaves something open:**
  - The guidance computer reads an inner loop's `CAPTURE_LAG_S`, `BANK_OVERSHOOT` and `SIMULATOR`
    off the claim in its own process. Across netfix it reads none of them, so with the box it flies
    its defaults: a 5.8 s capture lag and no bank overshoot. The box needs no simulator waiver: its
    `ILAROLL` and `ILAPITCH` come in under another writer than `ROLL` and `PITCH`. On the bench that
    independence holds only in name (S&C 11).
  - The AOA limit is built and tested, but it is off on the bench, which has no calibrated vane.
  - The session's frame-gap log (`doc/evidence/iloop2/`) supports the 0.2 s timeout: about 43,000
    frames, p99.9 60 ms, one gap of 280 ms.
  - **LVL from 26 deg nose down misses section 11's row on the model:** level (under 200 fpm) in
    14.9 s against about 12, with a 1.57 g peak against +0.5 g. The core shapes its pitch command at
    the recovery's 0.5 g / TAS, but nothing feeds the measured load back, so the band is not held.
    The 0.07 g over it is the core's: it comes at 5.2 s, while the core is still in its recovery
    (pitch -11 deg, 183 KTAS), its pitch loop catching up its own ramp. The extra time is the
    guidance computer's: its command starts at -15 deg, clipped to -10, and once the core leaves the
    recovery near -8 deg the last 2,400 fpm comes off at its 0.1 g slew. That slew, and the 12 s row,
    are ATTLAW2's. 1.57 g is well inside the SR22's 3.8 g limit load; it is a miss of the
    yardstick, not a hazard. `test_lvl_from_26_deg_nose_down_misses_the_12_s_and_half_g_row_on_this_model`
    holds what the model does, not the row.
  - The minimum-drag speed for FGCSPD, from a glide sweep at idle on **X-Plane's SR22 model**
    (`doc/evidence/iloop2/`): from 80 to 100 KIAS the glide only steepens with speed, so the
    model's minimum is at or below about 80 KIAS, and a floor of 80 KIAS or more is above it, for
    that model at the weight it flew (not recorded). It does not carry to the aircraft: the real
    SR22's minimum-drag speed at idle is the POH best glide, 88 KIAS at 3,400 lb, and X-Plane's
    model glides worse and has its minimum lower. AERO 5's floor for the aircraft is no lower than
    the POH best glide (weight-scaled), and a floor at it is only neutrally stable, so it is a
    minimum, not a target.
  - The sensor timeout is 0.2 s on the simulator's clock, not the wall clock. In session s1 an
    X-Plane freeze (0.69 s of wall time, 0.06 s of its own) tripped a wall-clock age.

## As built (ILOOP3, 2026-12-28)

- **The sequence** is `fixgw.ilbox.tune`, inside the box (section 7). `python -m fixgw.ilbox
  --tune OUT --vy --v-low --v-fast` flies it on X-Plane, and `--params OUT` flies the box on its
  record. It starts from no gains: it zeroes every step-3 gain before it flies. It needs the pilot's
  trim, hands off, at the reference speed, and three speeds from the profile: about Vy, the lowest
  the core flies (1.3 Vs1) and the fastest (Vno).
  1. At the reference speed it flies a 1-2-1 roll input open loop, with 2 s of free response,
     and fits the roll mode (`dp/dt = L_p p + L_da da`). The 1-2-1 has no net area, so it leaves
     the bank about where it found it. Next it flies a 3-2-1-1 pitch input with 6 s of free
     response, while the core holds the wings level on the roll gains just found. Hands off,
     X-Plane's SR22 rolled away at 1.5 deg/s (session t1). The pitch fit is the short period with
     the flight path (`dq/dt = M_alpha alpha + M_q q + M_de de`, `dalpha/dt = q - Z_alpha
     alpha`), the VSI as a first-order lag, and a drift of the path, linear in time, that the
     surfaces did not cause. A response too small to fit is flown again at twice the input.
  2. Each fit is output error. The model is flown on the recorded surfaces, from the rate the
     airframe already had, against the recorded rate, attitude and VSI. The surface's delay is
     found on a grid. On a real-time host the fit runs aside, and the airplane flies on as it was
     until the fit returns (0.3 to 12 s in the rehearsals).
  3. On the first gains it reaches Vy on pitch alone, and flies both inputs again there, each with
     the core holding the other axis. The pitch follows the speed's error and its integral, which
     damps the phugoid whatever the drag. With the integral alone, X-Plane's SR22 swung 89 to 111
     KIAS every 32 s (session t2).
  4. It sets the gains from the reference speed's fits, and the clamp on `s` from the pitch loop's
     gain margin at Vno. It holds on them for 6 s, at Vy. That took 1.8 sim-minutes on X-Plane's
     SR22, 1.9 on the SR22 model and 1.8 on the c172; AFC8b's AUTOTUNE took 3.9. With `--hold` the box then holds the
     airplane until another autopilot takes it, so it is never left hands off.
- **The targets** are the method's, the same for every airframe:
  - **The pitch loop** settles to within 5% of a step in 1 s, with no more than 5% overshoot.
  - **The roll loop** has a damping ratio of 0.8 and settles to 2% in 2 s. An airframe that damps
    its own roll more than that gets no `k_p`, and its slower root is put at the target.
  - **The integrators** are 4 s (pitch) and 50 s (roll) slower than their proportional gains.
  - **`k_turn`** is the elevator that holds a turn's extra lift. In the steady state that is
    `-M_alpha / (M_de n_alpha)`, with `n_alpha = Z_alpha V / g`.
  - **The clamp on `s`** keeps half the pitch loop's gain margin at Vno (AERO 10). The loop's
    delay is the fit's plus a step and a half of the host's 50 Hz step.
- **Where it departs from section 7:**
  - **The pitch target is not a critically damped pair.** Over the short period the path barely
    moves, so the airframe's own stiffness (`-M_alpha`) resists a change of pitch until the path
    follows. Only the share `m_de k_t / (m_de k_t - M_alpha)` of a step comes at the short
    period's pace; the rest comes at the path's. ILOOP2's hand gains put about 60% of a step on the
    SR22 model at the fast pace. A first version of the rule, which placed a critically damped
    pair, put 18% there on the c172, which is twice as stiff. That c172 overshot level by 3.5 deg
    in LVL from 26 deg nose down, and the core let go on "Air data lost". So the rule searches
    the share, with the short-period pair damped at 0.7, for the least gain that meets the step
    target. It lands at 0.73 on the c172 and 0.75 on the SR22 model.
  - **The pitch integrator is 4 s, not ILOOP2's 8.** At 8 s the c172's climb at VS +500 held its
    pitch 0.14 deg below the command, because the elevator its trim needs ramps as the speed bleeds
    off. At 4 s that error is 0.04 deg.
  - **The clamp falls short on both airframes.** Half the margin at Vno allows `s` up to 1.51 on
    both. The slowest speed flown needs 2.54 (SR22 model) and 2.83 (c172). Per AERO 10 and S&C 5
    the clamp narrows, so the loop is under-gained below `V_ref / sqrt(s_max)`: 117 KIAS on the
    SR22 model and 85 KIAS on the c172. Every section 8 test passes with it; the record says
    `clamp_short`.
  - **The path drift is in the fit because a rehearsal needed it.** Over UDP against a stand-in
    X-Plane, the sequence started just after X-Plane's own servos had let go, in a phugoid. The
    fit without the drift put `Z_alpha` at a fifth of the model's, and `k_turn` came out 3.6 times
    too high. With it, the same recording fits within 10% (`doc/evidence/iloop3/`). Starting each
    fit from the rate the airframe already had took a stand-in rolling off at 1.5 deg/s from a
    roll fit of r-squared 0.76 to 0.999.
  - **The second airframe is JSBSim's `c172p`**, not `c172x`. `c172x`'s elevator actuator models
    a 0.05 rad (2.9 deg) hysteresis, so a 0.03 input moved nothing. JSBSim is LGPL-2.1-or-later and
    joins the `sim` extra for the tests; fixgw never imports it.
- **AERO's review (AER-9287, pass) corrects the record in two places:**
  - **The clamp on `s` keeps half a gain margin that is really a delay margin.** Above the short
    period the rate feedback holds the loop's phase near -90 deg, so without delay there would be
    no gain margin at all; the 5.8 at Vno on X-Plane's SR22 exists only because of the 0.03 s loop
    delay. At the clamp's end at Vno (a pitot reading low there) the loop goes unstable with 27 ms
    more delay than modelled; on the schedule, with 116 ms. The record's `report` now gives both
    (`delay_margin_fast_s`, `delay_margin_fast_at_s_max_s`), and says when the pitch target was not
    met. That is enough for X-Plane, where the fit measures the box's whole round trip to a 20 ms
    grid. **It is not enough for any other host or a real servo:** before these gains fly one,
    `set_gains` must set the clamp with a delay-margin floor (AERO proposes at least 50 ms), and
    ILOOP4/6 sizes it to the servo. On the c172 the elevator at Vy came out 42% off the schedule,
    and this margin moves one for one with it. A softer pitch share (0.6) would clear the clamp's
    shortfall at a cost of 1.5 s to 95% and 8.7% overshoot; that is left for a later item.
  - **`k_turn` leaves out the pitch damping.** `-M_alpha / (M_de n_alpha)` is the elevator for the
    turn's extra angle of attack only. A steady turn also pitches at `q_turn`, and `M_q q_turn` needs
    elevator too: about 40% of the turn's elevator on t3's fits. The fitted `M_q` lumps in
    `M_alphadot`, which a steady turn does not see, so AERO estimates `k_turn` supplies 60 to 75% of
    what a turn needs, and `de_I` carries the rest, erring to a sink on the roll-in. The model test
    of `k_turn` checks the same formula, so it cannot see this. Adding the damping term is a later
    item.
- **The fit, against a model whose coefficients are known** (ATTSIM1's SR22 from its surfaces,
  `tests/ilbox/test_tune.py`): the roll mode comes out within 5%, and `M_de` and `M_alpha` within
  10%. `Z_alpha`, which sets `k_turn`, comes out within 15%, and the VSI's lag within 10%. `M_q`
  is the weakest, about a third high: the fit trades it against `Z_alpha`, and the loop's damping
  goes with their sum. The schedule held between the two speeds within 10% on the model, as it must
  (the model scales so). On the c172 the elevator was 42% more effective at Vy than dynamic
  pressure says, probably the propeller's slipstream at climb power. The narrowed clamp took 28%
  off the schedule there, so the loop at Vy flies within about 5% of its gain at the reference
  speed. The record's `report` gives the closed loop at Vy on the Vy fit: damping 0.67, gain
  margin 4.3.
- **Section 8 on the models** (`tests/ilbox/test_flight.py`, which now flies three airframes):
  - ILOOP2's hand-tuned SR22 passes, as before.
  - The SR22 model tuned by the sequence passes all 19 tests.
  - JSBSim's c172 tuned by the sequence passes 18 of 19 (19 since ILBOUND1's lead step in the core's pitch slew: VS +500's worst sample is now 4.9%, inside the 5% by a tenth). **The miss is VS +500's worst sample:
    5.0% short, against the yardstick's 5%** (the mean is 2.5%, and the lag is within 5.8 s). It
    is the guidance computer's, not the core's: the core holds the guidance computer's pitch
    command within 0.1 deg through the segment, and 0.1 deg of path at 95 kt is 17 fpm. The
    c172 loses 20 kt in that minute, so the pitch the path needs ramps up about 0.04 deg/s. The
    guidance computer's flight-path integrator (`K_gi` 0.3 /s, ATTLAW1) trails a ramp by its rate
    over the gain: about 0.13 deg of path, 22 fpm. The yardstick test holds it as a strict
    `xfail`, and `test_the_c172s_climb_miss_is_the_guidance_computers` holds the attribution.
- **On X-Plane's SR22** (`doc/evidence/iloop3/`), tuned from scratch in session t3, in 106 s:
  - `k_t` 0.132, `k_q` 0.0178, `k_turn` 0.172, `k_phi` 0.0216, `k_p` 0 (X-Plane's SR22 damps its
    own roll), `v_ref` 129.9 KIAS.
  - On those gains the core flew ILOOP2's section 8 steps, and every row met its yardstick. VS
    -1,000 and VS -500 after 60 s level each came within 0.7%; VS +500 was 2.2% short, with a lag
    of 5.7 s against 5.8. Each capture overshot by 5 to 6 ft. The ALT holds stayed within 1.3 ft
    against 3.6, and the turns' bank within 0.43 deg. No `ILMSG`.
  - Sessions t1 and t2 stopped on the sequence's own guard or limit, and each changed the method.
    t1 hit the bank guard (the 1-2-1 roll input, above). t2's transit to Vy swung undamped (the
    speed law, above).
  - On X-Plane the elevator is 1.6 times as effective as in CI's surface model, the aileron 2.6
    times, and the roll damping 3.4 times. That model's roll fit had an r-squared of 0.43.

## ILOOP4, in part (2027-01-01)

Bill promoted ILOOP4 (fix-gateway#760) on 2027-01-01, though section 9 had folded it into ILOOP2.
What was left of its scope once roll had moved to the core:

- **Built: the turn-rate law of section 6** (AERO 12a), in the guidance computer as 3.6.4 rules
  it: HDG and TRK bank `atan(V psi_e / (g tau_psi))`, `tau_psi` 7.6 s, the small-error gain held
  within ROLLIN1's 0.5 to 1 deg per deg (`doc/plugins/guidance.md`, "The turn-rate law"). From
  about 145 KTAS up it is the fixed 1 deg per deg it replaces, so X-Plane's SR22 at the bench's
  150 to 160 KTAS flies as before; below, the heading closes on 7.6 s instead of `V / g`. Record
  AERO's claim with what the models showed: a point-mass check at 80 to 170 KTAS, with a 0.8 s
  bank lag and up to 0.3 s of delay, found no heading overshoot with either law, so the gain
  buys a heading time constant that holds with speed, not a cure for an overshoot seen here.
  AERO's review (AER-9649) found where a fixed gain does overshoot: with a bank response of
  about 1.5 s or more (lag plus delay), and then by under 1 deg at 100 KTAS; the turn-rate law
  stays overdamped up to about 1.9 s.
- **Already in place from ILOOP2, ROLLIN1 and ROLLIN2:** no step in the bank command (the
  command starts at the airplane's bank and slews at 5 deg/s outside LVL), LVL at the full
  rate, and the flight plan engine's turn lead at the same rate.
- **The session against ArduPlane waited on ILBOUND1.** Since ILMON1 (#843) the guidance
  computer refuses an attitude-level provider that does not declare `BOUNDS`, `LIMITS` and
  `OWNATT` on `ILMON`, at every tier, and the box declared only `SIM`. The kit's rehearsal found
  the refusal. Bill ruled on 2027-01-01 (AER-9634) that ILBOUND1 goes first, under ILOOP4, with
  `OWNATT` declared on the bench. The session's kit is `doc/evidence/iloop4/`: ArduPlane on the
  bench's `ours` position, then the core beside a private gateway, with ROLLIN1's roll-rate
  traces and a NAV fly-by.
- **The session, as flown** (`doc/evidence/iloop4/`, session `l4`, 2027-01-01): ArduPlane and then
  our core flew the three turns, a reversal, LVL from a turn and a NAV fly-by in one X-Plane
  session. Both rolled at 5 deg/s, LVL at the full rate, and flew the fly-by within 0.04 nm. Our
  core held each turn's bank 0.3 to 1.0 deg past the command, in both directions, largest in the
  first turn 25 s after the engage (0.97 against the yardstick's 0.7); the other two turns met it.
  No overshoot in any. AERO's decomposition (AER-9678): about 0.57 deg of the first turn was an
  engage defect, the trim integrators seeded from X-Plane's servo ratios (0 while the yoke held the
  trim) instead of the surface flown, now fixed (the seed is servo plus yoke, with the yoke held
  at the engage taken off the servo until the hand lets go). The rest, 0.36 to 0.50 deg in every
  turn, is X-Plane's SR22 holding top aileron in a bank plus the roll-in charging the integrator
  with `k_p` 0, inside the 0.7. No gain changed. Bill's flight is the last line.
- **ILBOUND1, as built.** The box runs 9.11's items 1 and 2 through the shared `Bounds` on its
  own read of X-Plane (altimeter, VSI, true heading and track, TAS, and `local_vy` as the
  air-data check's reference) before the core, and lets go on a bound's trip. The core's pitch
  slew may lead by `pitch_step` (1.5 deg), item 2's lead step, in normal flight only and not
  until the command has caught up after a recovery or the AOA limit (`ilcore/README.md`). The box
  declares `BOUNDS,LIMITS,OWNATT,SIM`. Item 2's pitch slews are therefore applied twice, by
  `Bounds` and by the core, with the same rates and lead. How much the second adds was not
  measured apart; `tests/ilbox`'s flights and the conformance suite run with both. The
  conformance suite's three misses (`doc/flight_guidance.md` 9.13) are for Safety and
  Compliance.

## 0. What the pilot sees

The pilot holds 8,000 ft at cruise power, sets ALT SEL to 7,000 and VS -1,000, and presses VS. The
FMA reads `VS -1000` with `ALT` armed, as it does today. The difference is that the airplane does
it. The nose comes down over about 5 s, the descent settles at 1,000 fpm, and the speed rises
because the pilot left the power alone. About 190 ft above 7,000 ft the descent rounds off, and the
airplane levels at 7,000. With ArduPlane on 2026-12-25 the same request flew between about -120 and
-900 fpm in waves, and the nose rose while the airplane was still short of the rate. THR0 explains
why no ArduPlane setting cures it (`doc/flight_guidance.md` 4.7).

## 1. Where it sits: one box behind the same interface

The guidance computer does not change. Our inner loop is a second implementation behind the
inner-loop keys (`doc/inner_loop_keys.md`). It reads `ILCMD` and writes every `IL*` state key, and it
does so **through the interface's one implementation**, `fixgw.inner_loop.InnerLoop`, over a parent
backed by netfix. So the request parse, the replay guard, the 2 s command loss and the `ILMSG` hold
are the same code, not a second copy (Arch 4). In particular the box acts only on an `ILCMD` seq it
has seen change since it started, so an `ENG` left standing on the bus cannot engage it at a restart
(S&C 10, AP-9). **It is a box of its own from the first slice**: a process that talks to the gateway
over netfix, as the microcontroller it becomes will talk over CAN-FIX, with its own sensors, driving
the surfaces itself. It is the first inner loop to cross the bus as D1 intended, so it also tests
section 3.5's claim that the interface is swappable.

**First slice: our pitch, ArduPlane's roll. The two can share the airplane, so both axes need not
move together.** The box owns the whole interface. It flies the vertical target itself and hands the
lateral target to ArduPlane SITL through a lateral delegate inside the box, on the bench only. To
the guidance computer there is one inner loop.

- **The surfaces split cleanly.** The bench relay (`tools/sitl_bench/clutch.py`) already passes only
  SITL's three yoke ratios. It passes SITL's roll and yaw and the box's pitch instead, under the one
  `override_joystick` and one clutch, so all three axes release together. The clutch needs `ILENG`,
  `APHBEAT` and a fresh write from each writer: level 2 of 9.5 for each axis.
- **The axes couple where we own it.** A level turn needs 1/cos(bank) of lift, 1.10 g at 25 deg.
  ArduPlane's own pitch loop would add that elevator (`PTCH2SRV_RLL`), and that loop is no longer
  connected. Our pitch law carries it with an explicit feed-forward (section 3, step 3; AERO 7).
- **The delegate reuses the MAVLink role's ArduPlane half** (`plugins/mavlink/inner_loop.py`):
  GUIDED on `ENG`, the foreign-mode watch, and the refusal to run while any output is a throttle,
  frozen decision (f). That refusal matters more here, because ArduPlane's TECS runs on, unconnected,
  and would drive a throttle if one were configured (Arch 5). pymavlink stays inside the delegate's
  module, so the core and the rest of the host stay free of it. The delegate sends ArduPlane an `ALT`
  at the current altitude so GUIDED stays valid. It also refuses a SITL that already takes GUIDED
  targets from another system id (S&C 1c).
- **What does not split:** `ILENG`, `ILCAPS` and `ILMSG` are the box's verdict on both axes.
  `ILROLL` and `ILAROLL` come from ArduPlane, and `ILPITCH` and `ILAPITCH` from our core.
- **The first slice flies with ArduPlane's rudder.** A GA two-axis installation has no yaw servo,
  so ILOOP4's lateral yardstick flies with the rudder neutral (AERO 12b).

**One writer per key, both ways and all the time** (S&C 1, Arch 1). The bench switch gains a third
position, `ilpitch`, which turns `MAVLINK` off and starts the box. The switch alone is not trusted:
- **At open, in every implementation.** The freshness listen goes into `InnerLoop._open`: no
  implementation, the MAVLink role included, opens while any `IL*` state key is fresh from another
  writer. `ILCMD` is excluded, because the inner loop reads it. Today's claim is a dict inside one
  process (`src/fixgw/autopilot.py:75-87`), which cannot see a writer that comes in over netfix.
- **While running.** A box that reads back an `IL*` value it did not write disengages with "Second
  inner loop" and logs it. Two inner loops is AP-6's class: two guidance computers.

**The register** (Arch 2, 3). The box is a `sim` writer of the `IL*` keys: its sensors and its
surface both go through the relay, so it can fly only a simulator. `mavlink` stays the one live
writer. The host lives in a module the scan reads (not `tools/`, which the scan skips, and not
`fixgw.sim`, which imports nothing from fixgw). It is named in `SIM` with that reason, and it writes
the keys by literal name. Architecture drafts the roadmap 9.1 amendment once ILOOP2 names the module:
the box in the writer cells of the inner-loop and monitor blocks, and in `ILPEFF`'s; frozen decision
(d) extended with the rules above; and D7 cited. It lands before ILOOP2's register row. When ILOOP6
makes the box live, it leaves `SIM` and needs a new pass. **No new key.** The pitch effort goes on
`ILPEFF`, APTRIM1's key (section 5), so ILOOP2 depends on APTRIM1 (fix-gateway#718).

## 2. Where it runs, now and later

| Layer | Bench (now) | Its own microcontroller (later, ILOOP6) |
|---|---|---|
| **The core**: the laws, a fixed-step `step(state, inputs, params, dt) -> outputs` | the same C source, built as a shared library and called through `ctypes` | the same C source, compiled for the part |
| Sensors | the X-Plane DATA rows the relay copies to SITL: speeds, vertical speed and load factor, body rates, attitude, altitude, and inertial vertical velocity (AFC8b: a median of 46 Hz) | its own IMU, air data and GPS |
| Surfaces | `yoke_pitch_ratio` to the relay, under its clutch | a servo, behind FGCDISC's clutch driver (9.5) |
| Bus | netfix to the gateway, through `InnerLoop` | CAN-FIX |
| Lateral | the ArduPlane delegate (first slice) | our roll core (section 6) |

**The laws are written once, in C99**, with float32, no heap, no I/O and no clock. Every loop has a
fixed bound, and all state is a struct the caller owns. The host does everything else: sensors, the
altitude datum (`fixgw.inner_loop.DatumOffset`), the bus, the clutch and the time step. Writing the
core in Python and porting it later is rejected: the laws proven in the simulator would not be the
laws that fly, which defeats the ruling. It also suits ORG-016, with one source and its tests from
day one. **The C lives in a top-level directory of its own, outside `src/fixgw`** (Arch 7). The
gateway never loads it. Nothing outside that directory feeds its build, and it carries its own build
file and test vectors, so ILOOP6 can lift it with its history and no edits. CI on Ubuntu builds it
with `-std=c99 -Wall -Werror`, and **fails, not skips**, when no compiler is found. Where the
firmware finally lives is ILOOP6's question. A new repo would be Bill's call, through Elon.

**The core steps at 50 Hz on the simulator's clock** and holds the last sample between frames. A
sim pause moves no time, so the core neither integrates nor times out. ILOOP2 checks this against
ILCAPS2's pause finding (fix-gateway#702). A frame older than the sensor timeout is a sensor loss
(section 4). The timeout starts at 0.2 s, but ILOOP2 sets it from a logged frame-gap distribution
over a full session. Each loss of pitch is an automatic release with a standing force (AP-10), so
the timeout must not trip on normal UDP jitter (S&C 9).

## 3. The pitch laws

Three cascaded steps, each one bumpless at engage (section 5). The numbers are **starting values for
the X-Plane SR22, all proposals**. AERO reviewed them (AERO's basis: linear, small-perturbation, no
wind, 8,000 ft, 145 KTAS, 3,400 lb), and ILOOP2 tunes them (section 7).

1. **Vertical target to a commanded rate, `hdot_c`.**
   - `VS r a`: `hdot_c = r`, bounded so the airplane never passes `a`: `|hdot_c| <= |a - h| / tau_h`.
     The guidance computer's capture law (4.4, tau 11.6 s) rounds off earlier; this bound only
     finishes the job.
   - `ALT a`: `hdot_c = clamp((a - h) / tau_h, +/-500 fpm)`, with `tau_h` = 5 s. **On entry to `ALT`
     with a rate toward the target, the clamp toward it starts at the entry `|hdot_c|` and only
     falls**, so the capture's last 50 ft never speeds up at the switch (AERO 8: the plain law
     would ask for 500 fpm where the capture was flying about 260).
   - `hdot_c` slews at no more than 0.1 g of vertical acceleration (193 fpm/s) in normal flight; a
     speed bound from FGCSPD slews at 0.2 g (S&C 8); a recovery at its own limit (section 4).
2. **Rate to pitch, in flight-path terms.** `gamma_c = hdot_c / TAS`, `gamma = VS / TAS`.
   `theta_c = theta_I + K_g (gamma_c - gamma)`, and `theta_I` integrates `K_gi (gamma_c - gamma)`.
   The seeds are `K_g` = 1.5 deg/deg and `K_gi` = 0.3 /s: about 0.66 rad/s crossover with 73 deg of
   phase margin, a closed loop of about 1.5 s over the airframe's own 0.64 s path lag (AERO 6). In
   flight-path terms the gains hold across the speed range, and the integrator carries the angle of
   attack, so the law needs no aerodynamic model. **That is the difference from TECS:** each
   integrator acts through the elevator, which is connected, toward a state the airplane can reach.
   Nothing asks for a throttle that is not there (AERO, "THR0's claim, checked").
3. **Pitch to elevator.** `de = de_I + s [K_t (theta_c - theta) - K_q (q - q_turn)] + de_turn`, and
   `de_I` integrates `s K_ti (theta_c - theta)`.
   - `q_turn = (g / TAS) sin(phi_t) tan(phi_t)` is the pitch rate a level turn needs, so the damper
     does not fight the turn. `phi_t` is the bank clamped to the bank limit, and `q_turn` is 0 above
     60 deg, so an overbank never reads as a commanded pull (AERO 3).
   - `de_turn = s K_turn (1 / cos(phi_t) - 1)` supplies the turn's extra lift, outside `de_I`.
     Without it the pitch error in a turn is small, `de_I` builds slowly, and the airplane sinks on
     the roll-in and balloons on the roll-out (AERO 7a). ILOOP3's fit gives `K_turn`.
   - **`q_turn` and `de_turn` are both 0 above 60 deg of bank, and in a recovery while the bank is
     over 30 deg.** Otherwise `de_turn` would still add the bank limit's 0.155 g of elevator, outside
     the load-factor shaping, in the overbank where section 4 says not to pull (AERO 3, confirm pass).
     ILOOP2 tests both cases.
   - `s = (V_ref / IAS)^2` scales with dynamic pressure, with `V_ref` in KIAS (125 KIAS for the
     SR22's cruise). Its clamp comes from the airframe, not a fixed 0.5 to 2: the upper end is at most
     half the pitch loop's gain margin at the fastest speed flown (6 dB) (AERO 10). ILOOP3 computes it from the
     fit, extrapolated to Vno by dynamic pressure; it does not measure it (see "As built (ILOOP3)").
     A pitot reading low over-gains the loop, so ILOOP2 shows the loop stable at each end of the
     clamp across the speed range. Where it is not, the clamp narrows or the schedule moves to a
     cross-checked TAS (S&C 5).
   - Seeds for `K_t`, `K_q` and `K_ti` come from one SR22 pitch doublet (or AFC8b's AUTOTUNE pitch
     result), for a 1 s critically damped pitch loop: `K_t = 1 / M_de` and `K_q = (2 - |M_q|) /
     M_de`. The servo rate is set to a GA pitch servo's and stated, because a loop tuned against
     X-Plane's instant yoke would not carry to a servo (AERO, keeps).

**Anti-windup, every clamp** (AERO 4, S&C 4). The clamps are: `theta_c`'s limits, its rate and
load-factor limits, the elevator's authority and rate, the AOA limit, the `|a - h| / tau_h` bound,
and the ALT entry clamp. While any one clips, both integrators stop **in the direction that drives
further into it** and stay free the other way. At the AOA limit, `theta_I` is back-calculated to the
limited `theta_c`, so leaving it is smooth. Each clamp is a case in ILOOP2's anti-windup tests.

**Pitch-only flight-path control is speed-stable only above the minimum-drag speed** (AERO 5). At
fixed power the speed finds its own value. Above the minimum-drag speed a loss of speed reduces drag
and the speed comes back. Below it the speed keeps falling while the loop holds the path exactly.
No integrator sees that: it is what pitch-only means. So **FGCSPD's floor in VS, ALT and the capture
must be no lower than the minimum-drag speed**, not the stall margin alone. That is FGCSPD's
number. ILOOP2 reads the SR22's from a fixed-power glide sweep, not from the POH.

**The modes need nothing new from the box.** The guidance computer already sends them as `VS` and
`ALT`: VS is `VS r ALTSEL`; the capture is a falling `VS` and then `ALT` (4.4); ALT is `ALT`; and LVL
is `VS 0` and then `ALT` (4.6). **IAS fits** as a second step-1 law, `IAS v`: `gamma_c = gamma - K_v
(v - IAS) / g`, a GA FLC with a speed time constant of `1 / K_v`. It joins `ILCAPS` and `APCAPS`
only as its own item (ILOOP5), behind FGCSPD's limits and their cross-check (9.7). As built
(ILOOP5, fix-gateway#761) it is the guidance computer's, on FGCSPD's energy law, which carries
the speed's rate and so is damped; the `K_v (v - IAS)` form above has no term in the speed's rate
(`doc/flight_guidance.md` 4.7).

## 4. Limits, recovery, and what happens when a sensor goes

| Limit | Value (proposal; AERO kept the values) | Why |
|---|---|---|
| Pitch command | -10 to +15 deg | inside the envelope monitor's +/-20 deg (9.6). +15 is a climb attitude only with FGCSPD in front, so ILOOP2 logs the peak pitch |
| Load factor | +/-0.2 g about the turn's own 1/cos(bank); +0.5 / -0.3 g in a recovery | AC 25.1329-1C para 100b(5)(b): "in the order of 0.5 g" at most for a recovery. Its Appendix A, para 4b(3), counts a load factor below zero hazardous |
| Pitch rate | `q_max = dn g / TAS` on `theta_c`, the Euler rate (about 1.5 deg/s at 0.2 g and 145 KTAS). The body rate includes `q_turn` | AERO 9. The limits shape the command; a measured load factor is only annunciated, never a loop |
| Elevator authority | +/-50% of the yoke, an airframe setting | the software side of limited authority. The credit is FGCDISC's, on the real servo (14, AP-2) |

**Recovery** (AERO 1, 2; S&C 4). The box does not know LVL, so the recovery is keyed on the state:
pitch outside -10 to +15 deg, or bank over 45 deg (the engage envelope, 4.2). It enters there and
leaves once pitch has been back inside -8 to +13 deg and bank under 40 deg for 2 s. A normal VS
change that the airplane lags never opens it. In a recovery:
- step 1's slew rises to the recovery's load-factor limit (+0.5 g is 965 fpm/s);
- `theta_c` starts at the current pitch, slews toward the normal range at the recovery's pitch rate
  (3.6 deg/s at 0.5 g and 150 KTAS), and is not held at -10 deg on the way;
- **no load factor over 1 g while the bank is over 30 deg**: unload, roll level, then pull, the
  standard nose-low order. The roll-out is ArduPlane's in the first slice, and ROLLIN1's full rate in
  ILOOP4.
- **at the exit, `theta_I` is set to the `theta_c` the recovery was flying**, so the return to the
  normal 0.2 g law has no step: section 5's bumpless rule, applied to the recovery boundary (AERO,
  confirm pass). ILOOP2's target-change bump test covers it.
That brings LVL from 26 deg nose down to level in about 8 to 10 s at +0.5 g (AERO). The plain 0.1 g
slew would have taken 27 to 35 s.

**Speed stays with the guidance computer.** FGCSPD bounds the vertical target, with its IAS
cross-check (9.7). The box adds no IAS-only protection, because a blocked pitot would turn one into
a pitch toward the stall (review F7; S&C: pass). Where an AOA is fitted, the box holds the AOA under
**0.7, normalised from zero lift (0) to the stall (1)**, about 1.2 Vs at 1 g (AERO 11). The
normalisation is per flap setting, or the most conservative one when the box reads no flap input.
It **acts only while the vane agrees with FGCSPD's lift-implied value** (`Vs x sqrt(n / r)`, 9.7)
within FGCSPD's tolerance. Otherwise it annunciates and does not act (S&C 12).

**Air data is checked, not only timed** (S&C 3). A blocked static port is neither old nor bad: the
altitude freezes and VS reads 0. A pure baro loop would then chase it to -10 deg of pitch, about
2,900 fpm down at cruise power. So:
- the box's vertical speed is a complementary blend of baro, vertical acceleration and GPS vertical
  velocity where fitted, and is cross-checked against GPS vertical velocity, which no air pressure
  moves;
- a response check: when pitch has moved more than 3 deg and VS has moved less than half of
  `TAS x sin(d theta)` within 5 s, air data counts as lost.

| Lost (old, bad, past the timeout, or failing the checks above) | The box does |
|---|---|
| Pitch attitude or pitch rate | It cannot fly pitch, so it disengages: `ILENG` false, "Pitch sensor lost", and the clutch drops (S&C: pass) |
| Altitude or vertical speed | **It disengages**, with "Air data lost" (S&C 2) |
| Airspeed | It freezes the gain schedule and `gamma`'s speed at the last good value, with "Airspeed lost". A wrong pitot, not a lost one, is S&C 5's case above |
| AOA | The AOA limit goes off, with "AOA lost" |
| `ILCMD` for 2 s | It disengages, with "Commands stopped" (`doc/inner_loop_keys.md`) |
| Elevator at its authority for 5 s | It stays engaged, with "Elevator limit". A disengage then would release the largest force there is. The pilot's disconnect is never blocked, and the pilot sees it on `AP TRIM`, because `ILPEFF` reads the full authority (section 5; S&C 7) |

**Why disengage on lost air data** (S&C 2). Holding the last pitch would hold the last climb or
descent, through `ALTSEL`, with the box blind to altitude. The FMA would still read `VS` or `ALT`
(AP-4), and FGCSPD would no longer be flying a bound (AP-7). No hold attitude is safe at every
power: holding the descent risks terrain, and levelling at idle risks the stall. A disengage keeps
"the guidance computer does not change" true. It gives the strongest alert the system has, the
`AUTO` disconnect warning, and it never shows a mode that is not flown. Its cost is the standing
force at the release (AP-10), which `AP TRIM` warns of beforehand. A pitch-hold reversion,
annunciated as such, would need a guidance-computer mode and a D5 alert level from Bill. It is not
in this slice.

**The residual at a release** (S&C 7). Every automatic release still drops the standing force: the
clutch driver's level 1 and level 2, the envelope monitor, and the box's own new ones (lost pitch
sensor, lost air data, commands stopped, a second inner loop). AP-10's residual is unchanged by
staying engaged at the elevator limit, and its list of mechanisms grows.

## 5. Engage and release without a jump, and AP TRIM

**Engage** starts each step from where the airplane is. `theta_I` starts at the current pitch and
`de_I` at the current elevator, **each clamped inside its own limits** (S&C 4a): the bench yoke can
sit beyond the box's authority. `hdot_c` starts at the current vertical speed and slews to the
target. On the bench the current elevator is the pilot's yoke, from DATA row 8. On an aircraft it
is the servo's position sense, so a wrong sense is an engage transient, and FGCDISC's "nothing
jumps" item is tested at engage as well as at release. `ILENG` turns true only after the first step
on fresh sensors. A change of target keeps the integrators and slews `hdot_c`, so there is no step
at a mode change or a capture. AC 25.1329-1C para 27a(4) asks for an engagement "free of perceptible
transients". **The override:** the directional freeze (section 3) keeps the integrators from winding
against a pilot holding the yoke, which 9.4 asks of every inner loop and which is now ours to meet.

**Release** is the clutch's, and it is instant, with no fade (S&C: pass). A fade is an uncommanded
control movement with the clutch in, it delays the release a disconnect exists to give, and the
hardware releases cannot fade anyway. What a release can still bring is the standing force from
flying out of trim: APTRIM1's (D8, 9.9), and the 2026-12-25 loop.

**What the box reports for `AP TRIM`** (S&C 6, AERO 7b, Arch 6). It writes `ILPEFF` in APTRIM1's
unit and datum, quoted from #740: % of the pitch servo's travel from trim (the servo trim point),
nose up positive, **unfiltered**, as ArduPlane's writer does there (Arch, confirm pass). The value is `de - de_turn`: the whole commanded elevator, so that at the
elevator limit it reads the force a release would drop, less the turn's feed-forward, so that a long
turn does not read as out of trim. Any smoothing is APTRIM1's reader's, so both writers mean the
same. `de_I` is kept as a diagnostic. On an aircraft, the measured effort (servo current or link
strain, 9.9) replaces it, and the commanded value becomes a cross-check.

## 6. Roll, when it moves to us (ROLLIN1)

In the first slice roll is ArduPlane's. ROLLIN1 (fix-gateway#719, PR #746) shapes the roll rate in
the guidance computer, through the existing interface: while rolling in, the bank limit it sends
moves every 0.1 s; while rolling back, it aims 2 deg of heading per degree of bank ahead on one side
(`doc/plugins/guidance.md`, "Roll rate"). When roll moves to our core (ILOOP4), so that the 5 deg/s
command survives the swap, our roll core must (ROLLIN1, AER-8980):

- fly the lateral target at no more than a bank limit that moves every 0.1 s;
- bank to the limit for a heading error of 2 deg per degree of the limit or more, so at least
  0.5 deg of bank per degree of error;
- ask no more than 1 deg of bank per degree of error near the target (the FD's gain), or its bank
  steps up when the limit opens;
- roll at 5 deg/s or more, with LVL left at its full rate. ArduPlane meets all four (0.87 deg per
  degree, and the SR22 rolls at 25 to 30 deg/s).

And from AERO:

- **A turn-rate law, not a fixed heading gain** (AERO 12a): `phi_c = atan(V psi_e / (g tau_psi))`,
  clamped to the bank limit. Its small-error gain is `V / (g tau_psi)` deg/deg, so `tau_psi` is
  chosen to keep that gain between ROLLIN1's 0.5 and 1 over the speed range flown, and scheduled
  with speed where one value cannot. A fixed `K_psi` that is right at 145 KTAS overshoots at 100.
- The bank command never steps: any new target starts from the current `phi_c`. The core's own
  roll-rate limit is no slower than 5 deg/s, so the guidance computer's shaping sets the rate.
- The flight plan engine's turn lead is computed at the same rate (ROLLIN1 moves it).
- The aileron law has the shape of step 3, with `K_phi`, `K_p` and a trim integrator. The
  recovery's "unload, roll level, then pull" order and the clamped `q_turn` and `de_turn` (AERO 2,
  3, 7) bind ILOOP4 as well.
- The lateral yardstick is section 11's (a steady bank within 0.7 deg, no overshoot in the three
  turns) plus ROLLIN1's bank-trace tests, flown with the rudder neutral (section 1).

## 7. Tuning it for another airplane

- **The gains are normalised.** Step 2 works in flight-path angle, and step 3 scales with dynamic
  pressure, so a first guess for a new airframe needs only its cruise speed in KIAS (`V_ref`). The
  schedule is close, not exact: the path lag runs from 0.64 s at 145 KTAS to 1.1 s at 85 (AERO 10b).
- **Per airframe:** `V_ref`, the elevator authority and servo rate, the pitch limits, `tau_h`, the
  gains, `K_turn`, the clamp on `s`, and the AOA calibration where an AOA is fitted. The V-speeds
  come from the profile the configurator already sets, as FGCSPD's do.
- **A tune sequence** (ILOOP3) replaces AUTOTUNE. In the simulator the box flies pitch doublets **at
  two speeds, `V_ref` and about Vy**, fits the short period (frequency, damping, elevator
  effectiveness) and the gain margin at the fastest speed, and sets the gains. The pitch loop is
  critically damped at about 1 s. **The flight-path loop is 2 to 3 times slower (2 to 3 s), and
  `tau_h` at least twice that** (AERO 6: five times slower would miss the 5.8 s lag, and leave ALT
  with no separation from it). AFC8b's AUTOTUNE took 3.9 minutes, and this should take about as
  long.
- **The proof is a second airframe tuned by the sequence alone**, with no hand edits, flying the
  section 8 tests: JSBSim's c172 in CI, beside X-Plane's SR22. Tuning a real aircraft comes after
  FGCDISC, needs a safety pilot, and is not part of this record.

## 8. The tests, and the numbers to beat

**In CI** (ILOOP2): the core's unit tests through `ctypes`. They cover each limit, each loss and
check in section 4, engaging at -26 and +25 deg of pitch, the engage and target-change bumps, the
ALT entry, every anti-windup clamp, and the gain margin at each end of `s`'s clamp. Then FGCCI's
inner-loop sequence is flown by the core on JSBSim's c172, headless, at a fixed throttle, with a
test-harness wing leveller on roll. That sequence includes ArduPlane's `KNOWN_FAILURES` entry, a
descent after a 60 s level hold, and ours must pass it. JSBSim is on PyPI with Linux wheels. ILOOP2
confirms its licence and its c172 model first.

**On the X-Plane SR22, in one session against ArduPlane** (D7's like-for-like rule, section 11).
THR0's kit (`thr0_fly.py`) flies the same sequence on ArduPlane pitch-only and then on ours, at the
same lever, and scores both with one analyzer. ArduPlane runs on the bench's stock `sitlbench.parm`.

| Segment | ArduPlane pitch-only, SR22 (THR0 xp2, `TECS_INTEG_GAIN 0`) | Ours must |
|---|---|---|
| VS +500 | 52% of the rate, lag 26.5 s | be within 5% of the rate, lag no worse than 5.8 s (section 11) |
| VS -1,000 | 26%, lag 29.4 s | be within 14%, lag 5.8 s or less |
| VS -500 after 60 s level | 24%, lag 57.5 s; stock on SITL's model: does not start | be within 14%, lag 5.8 s or less, and no `AP MISTRACK` |
| ALT hold, 120 s | 142 ft high, VS swinging to -350 fpm | stay within 1.1 m, over 0 to 120 s and 60 to 120 s both |
| Capture 500 ft up / down (tau 11.6 s) | 1 ft over / never began | overshoot no more than 50 ft (D5) both ways, with no rate increase at the switch to ALT |
| Altitude through the 15 and 25 deg turns | not measured | stay within 50 ft (proposal) |
| Engage climbing and descending; disengage; the pilot holding the yoke against it, then letting go | not measured | change pitch by no more than 1 deg off its trend in 2 s, with no elevator step at the engage cycle and nothing wound up at the let-go |
| Lever from 60% to 40% in ALT | not measured | hold within 50 ft, with `ILPEFF` moving nose up |
| Power cut to idle, in ALT and in VS +500 | FGCSPD's runs | never fall below FGCSPD's minimum less its 5 kt band (lowest IAS recorded) |
| LVL from 26 deg nose down, wings level (the 2026-12-25 case) | about 12 s to level | be level in no more time, with no more than +0.5 g |
| LVL from 26 deg nose down at 45 deg of bank | not measured | pull no more than 1 g until the bank is under 30 deg, then level |
| A 6 deg pitch bias injected into the box's attitude for 3 s | not applicable | raise `AP MISCOMPARE` (9.6 item 2; on the bench both attitudes are X-Plane's, so only an injected fault tests it: S&C 11) |
| A frozen static and a lost air-data feed, injected | not applicable | disengage with "Air data lost" before pitch reaches its limit |
| The frame-gap log over the whole session | not applicable | set the sensor timeout (section 2) |

Then Bill flies a descent on it (ILOOP2's definition of done).

**For ILOOP6:** section 7.2's independence refusal covers the box's own IMU. An installation where
the box and the EFIS share one AHRS is review F1's case again (S&C 11).

## 9. The build, split into items

As rescoped by ATTSEAM1 (above). The proposed texts are on each issue, for Bill; all stay
`needs-Bill`.

| Item | Size | What | Depends on |
|---|---|---|---|
| **ILOOP2** (fix-gateway#721) | M | The C core, step 3 in pitch and roll, with section 4's limits and its unit tests; the host on `InnerLoop` over netfix, with the two-way freshness claim, offering `PATT,RATT`; X-Plane's servo entry with the yoke live; the `core` switch position; the register's `sim` row after Architecture's 9.1 amendment; CI on ATTSIM1's model; the section 8 session against `attitude`; the SR22's minimum-drag speed for FGCSPD | ATTKEYS1, ATTSIM1 (#774), APTRIM1 (#718) for `ILPEFF` |
| **ILOOP3** (#754) | M | The tune sequence (section 7) for step 3 only, pitch and roll doublets at two speeds, and a second airframe tuned by it alone | ILOOP2 |
| **ILOOP4** (#760) | M | Folded into ILOOP2 for the core's roll, then promoted on 2027-01-01: the turn-rate law of section 6 (built), and the lateral session against ArduPlane (see "ILOOP4, in part") | ILBOUND1, for the session |
| **ILOOP5** (#761) | S | IAS as a guidance-computer law, section 3's FLC, flown through any attitude provider; not in the core | ATTKEYS1, ATTLAW1 (#772), FGCSPD |
| **ILOOP6** (#762) | M | Unchanged: the core on its own microcontroller, with host firmware and CAN-FIX. `ILPCMD` and `ILRCMD` cross it a frame each; the CAN-FIX ids of the `IL*` keys are canfix-spec's | AFC6b's hardware choice; FGCDISC before any servo moves an aircraft |

**FHA rows** (S&C, section 14 of the brief). No severity changes. An inner loop of our own changes
who owns the software fault, not how bad the outcome is. When the rows land in pyEfis with FGCMON,
they gain these mechanisms:
- AP-2: a fault in our core; a stuck AOA vane; the gain schedule on a wrong IAS; a frozen static
  chased to the pitch limit; the relay passing pitch from one writer and roll from another.
- AP-4 and AP-8: closed by the disengage on lost air data.
- AP-6: two inner loops, or two commanders of one ArduPlane.
- AP-7: the slewed dip at a power cut.
- AP-9: an `ILCMD` standing on the bus at box start.
- AP-10: the box's own automatic releases, and the trim cue's measure.

## 10. Sources

- `doc/flight_guidance.md`: sections 3, 4.4, 4.6, 4.7 and THR0's design state, 7, 9.4 to 9.10, 11
  (D7 and the yardstick), 14 and 15. `doc/inner_loop_keys.md`; `src/fixgw/inner_loop.py`;
  `src/fixgw/autopilot.py`; `src/fixgw/plugins/mavlink/inner_loop.py`; `tools/check_key_writers.py`;
  `doc/sitl_bench.md` and `tools/sitl_bench/clutch.py`.
- The reviews on fix-gateway#731: AERO, Safety and Compliance, and Architecture, all at `b3501ea4`.
- THR0: maos-workspace `makerplane/briefs/thr0_pitch_only_inner_loop_spike.md`, the SR22 table
  (session `ce316327b61d`). AFC8 and AFC8b: `makerplane/briefs/afc8_arduplane_sitl_xplane_spike.md`.
- The 2026-12-25 flight: fix-gateway#718 (APTRIM1, and its PR #740 for `ILPEFF`), #719 (ROLLIN1),
  #720 and #721.
- AC 25.1329-1C, Change 2, the maos-workspace corpus copy: para 27a(4), engagement free of
  perceptible transients; 27b(1), disengagement and out-of-trim; 100b(5)(b), "an incremental normal
  acceleration in the order of 0.5 g"; Appendix A para 4b(3) and (4), a load factor below zero and
  a bank over 60 deg counted hazardous. The AC sets no load-factor, pitch-rate or pitch-limit number
  for normal modes, so every number in sections 3 and 4 is a proposal, and none is presented as an
  FAA criterion.
- The "unload, roll level, then pull" order: the Airplane Flying Handbook, FAA-H-8083-3C (corpus copy
  `00_afh_full.txt`), on recovering from an excessively nose-low steep turn: "first reduce the angle
  of bank ... and then increase the pitch attitude", since an elevator-only recovery "only causes a
  steepening of the bank".
