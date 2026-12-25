# Our own inner loop, pitch axis first (ILOOP1)

**Status:** design record, 2026-12-25, AVIONICS (AER-8981, fix-gateway#720). Design only: nothing
here is built. **Reviews:** AERO the control laws (sections 3 to 5, 7), Safety and Compliance the
failure cases (sections 4 and 5), Architecture the interface (sections 1 and 2).
**Ruling:** decision D7 of `doc/flight_guidance.md` section 15, brought forward from AFC6b. Bill,
2026-12-25, flying the Beelink bench: "Yes we should start the inner loop now if that is the next
step to add this functionality. ... We shouldn't wait for hardware validation to try to fix it."
**Simulator only.** Nothing here moves a servo in an aircraft. FGCDISC's bench gate
(`doc/flight_guidance.md` 9.10) stays in front of that.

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
inner-loop keys (`doc/inner_loop_keys.md`): it reads `ILCMD` and writes `ILENG`, `ILLAT`, `ILVERT`,
`ILROLL`, `ILPITCH`, `ILCAPS`, `ILMSG`, `ILAROLL`, `ILAPITCH` and `ILDATUM`, with the same grammar,
units and command-loss rule (2 s). **It is a box of its own from the first slice**, a process that
talks to the gateway over netfix, as the microcontroller it becomes will talk over CAN-FIX. It
brings its own sensors and drives the surfaces itself. It is the first inner loop to cross the bus
as D1 intended, so it also tests section 3.5's claim that the interface is swappable.

**First slice: our pitch, ArduPlane's roll. The two can share the airplane, so both axes need not
move together.** The box owns the whole interface. It flies the vertical target itself, and hands
the lateral target to ArduPlane SITL through a lateral delegate that lives inside the box and exists
only on the bench. To the guidance computer there is one inner loop. The reasons it works:

- **The surfaces split cleanly.** The bench relay (`tools/sitl_bench/clutch.py`) already passes
  only SITL's three yoke ratios. It passes SITL's roll and yaw and the box's pitch instead. There is
  still one `override_joystick` and one clutch, so all three axes release together. The clutch then
  needs `ILENG`, `APHBEAT`, and a fresh write from each writer: level 2 of 9.5 for each axis.
- **The axes couple in only one place we own.** A banked turn needs more lift, about 1/cos(bank),
  which is 1.10 g at 25 deg. ArduPlane would add that up-elevator in its own pitch loop, and that
  loop is no longer connected. So our pitch law carries the turn term (section 3, step 3). ArduPlane's
  roll and its heading law use no pitch output, and its rudder stays its own.
- **ArduPlane's pitch half runs on, unconnected.** The delegate sends it an `ALT` at the current
  altitude so GUIDED stays valid. Its TECS and pitch integrators may wind with nothing to show for
  it. That matters only if pitch were handed back to ArduPlane mid-engagement, and the box never
  does that. The next engage re-enters GUIDED and resets them.
- **What does not split:** `ILENG`, `ILCAPS` and `ILMSG` are the box's verdict on both axes. The
  delegate's ArduPlane state (armed, GUIDED, a foreign mode) feeds them. `ILROLL` and `ILAROLL`
  come from ArduPlane, and `ILPITCH` and `ILAPITCH` from our core.

**One writer per key.** The bench switch gains a third position, `ilpitch`. It turns `MAVLINK` off,
so the MAVLink plugin's inner-loop role is not a second writer, and starts the box. The box also
refuses to start while any `IL*` key is fresh from another writer (it listens for 3 s first). That
is the start-up claim of `doc/inner_loop_keys.md`, carried across a process boundary. In the
register the box is a `sim` writer of the `IL*` keys, because it flies only a simulator. `mavlink`
stays the live writer. That register change belongs to ILOOP2, under ORG-018, with Architecture's
pass first. **No new key** in the first slice. The pitch effort for `AP TRIM` is APTRIM1's key
(section 5).

## 2. Where it runs, now and later

| Layer | Bench (now) | Its own microcontroller (later, at AFC6b) |
|---|---|---|
| **The core**: the laws, a fixed-step `step(state, inputs, params, dt) -> outputs` | the same C source, built as a shared library and called through `ctypes` | the same C source, compiled for the part |
| Sensors | the X-Plane DATA rows the relay already copies to SITL: speeds, vertical speed and load factor, body rates, attitude, altitude (AFC8b: a median of 46 Hz) | its own IMU and air data |
| Surfaces | `yoke_pitch_ratio` to the relay, under its clutch | a servo, behind FGCDISC's clutch driver (9.5) |
| Bus | netfix to the gateway | CAN-FIX |
| Lateral | the ArduPlane delegate (first slice) | our roll core (section 6) |

**The laws are written once, in C, from the first slice.** The C is C99, with float32, no heap, no
I/O and no clock. Every loop has a fixed bound, and all state is a struct the caller owns. The host,
in Python on the bench and firmware later, does everything else: sensor reading, the altitude datum
(`fixgw.inner_loop.DatumOffset`, as the MAVLink role uses it), the bus, the clutch, and the time
step. The alternative was to write the core in Python and port it to C at the hardware stage. It is
rejected because the laws proven in the simulator would then not be the laws that fly, which defeats
the ruling's point: hardware validation starts from known good software. It also suits ORG-016: one
source, with its requirements and tests, from day one. The cost is a C compiler in CI. Ubuntu
runners have gcc. The Windows job skips the core's tests when no compiler is found.

**The core steps at 50 Hz on the simulator's clock.** It holds the last sample between sensor
frames, and treats a frame older than 0.2 s as a sensor loss (section 4). A sim pause therefore
moves no time, so the core neither integrates nor times out. ILOOP2 checks this against ILCAPS2's
pause finding (fix-gateway#702).

## 3. The pitch laws

Three cascaded steps, each one bumpless at engage (section 5). The numbers are **starting values for
the X-Plane SR22, all proposals**. AERO reviews them, and ILOOP2 tunes them (section 7).

1. **Vertical target to a commanded rate, `hdot_c`.**
   - `VS r a`: `hdot_c = r`, bounded so the airplane never passes `a`: `|hdot_c| <= |a - h| / tau_h`.
     The guidance computer's capture law (4.4, tau 11.6 s) already rounds off earlier, so this bound
     only finishes the job.
   - `ALT a`: `hdot_c = clamp((a - h) / tau_h, +/-500 fpm)`, with `tau_h` = 5 s.
   - `hdot_c` slews at no more than 0.1 g of vertical acceleration (193 fpm/s). So 0 to -1,000 fpm
     takes about 5 s.
2. **Rate to pitch, in flight-path terms.** `gamma_c = hdot_c / TAS`, `gamma = VS / TAS`.
   `theta_c = theta_I + K_g (gamma_c - gamma)`, and `theta_I` integrates `K_gi (gamma_c - gamma)`.
   Start with `K_g` = 1.5 deg/deg and `K_gi` = 0.3 /s. Working in flight-path angle makes the gains
   independent of speed. The integrator carries the angle of attack, whatever the weight, the speed
   or the power, so the law needs no aerodynamic model. **That is the difference from TECS**: no term
   in it asks for a throttle that is not there, so nothing winds up when the pilot holds the power.
   The integrator freezes while `theta_c` or the elevator is at a limit.
3. **Pitch to elevator.** `de = de_I + s [K_t (theta_c - theta) - K_q (q - q_turn)]`, and `de_I`
   integrates `s K_ti (theta_c - theta)`. Here `q_turn = (g / TAS) sin(phi) tan(phi)` is the pitch
   rate a level turn needs, so the damper does not fight the turn. `s = (V_ref / IAS)^2`, clamped to
   0.5-2, scales the gains with dynamic pressure. `de` is limited to the authority (below) and to the
   servo's rate. **`de_I` is the standing trim effort** (section 5).

**The modes need nothing new from the box.** The guidance computer already sends them as `VS` and
`ALT`: VS is `VS r ALTSEL`; the capture is a falling `VS` and then `ALT` (4.4); ALT is `ALT`; and LVL
is `VS 0` and then `ALT` (4.6).

**How IAS fits.** It is a second step-1 law, `IAS v`: `gamma_c = gamma - K_v (v - IAS) / g`, where
the speed error sets the flight path, and steps 2 and 3 stay as they are. That is a GA FLC. THR0
showed IAS on pitch flies pitch-only, even in ArduPlane. It joins `ILCAPS` and `APCAPS` only as its
own item (ILOOP5), behind FGCSPD's speed limits and their cross-check (9.7).

## 4. Limits, and what happens when a sensor goes

| Limit | Value (proposal) | Why |
|---|---|---|
| Pitch command | -10 to +15 deg | inside the envelope monitor's +/-20 deg (9.6), so that monitor never meets a normal command |
| Pitch rate | from the load-factor limit: `q_max = dn g / TAS` (about 1.5 deg/s at 0.2 g and 145 KTAS) | |
| Load factor increment | +/-0.2 g in VS, ALT and the capture; +0.5 / -0.3 g when the vertical speed error is over 1,500 fpm (a recovery: LVL from an upset) | AC 25.1329-1C para 100b(5)(b) puts "in the order of 0.5 g" as the most for a recovery manoeuvre. Its Appendix A, para 4b(3), counts a load factor below zero as hazardous, so the push is held well short of it |
| Elevator authority | +/-50% of the yoke, an airframe setting | the software side of limited authority. The credit is FGCDISC's, on the real servo (14, AP-2) |

**Minimum and maximum speed stay with the guidance computer.** FGCSPD bounds the vertical target
already, with its IAS cross-check (9.7). The box adds no IAS-only protection of its own, because a
blocked pitot would turn one into a pitch toward the stall (review F7). Where an AOA is fitted, the
box limits pitch so the AOA stays below 80% of the way to the stall. That limit is independent of the
pitot. When it acts, `ILMSG` says "AOA limit".

| Lost (old, bad, or a frame older than 0.2 s) | The box does |
|---|---|
| Pitch attitude or pitch rate | It cannot fly pitch, so it disengages: `ILENG` false, "Pitch sensor lost", and the clutch drops |
| Altitude or vertical speed | It holds the last pitch command, which gives a stable speed at fixed power. `ILVERT` reads `""` and `ILMSG` "Air data lost: holding pitch". The guidance computer sees the echo stop (7.1) and raises `AP MISTRACK`. The pilot decides, as 7.3 intends |
| Airspeed | It freezes the speed used by the gain schedule and `gamma` at the last good value, with "Airspeed lost" |
| AOA | The AOA limit goes off, with "AOA lost" |
| `ILCMD` for 2 s | It disengages, with "Commands stopped" (`doc/inner_loop_keys.md`) |
| Elevator at its authority for 5 s | It stays engaged, with "Elevator limit". A disengage then would release the largest force there is. `AP TRIM` is the cue, and the pilot's disconnect is never blocked |

## 5. Engage and release without a jump, and AP TRIM

**Engage** starts each step from where the airplane is. `theta_I` starts at the current pitch,
`de_I` at the current elevator, and `hdot_c` at the current vertical speed, which then slews to the
target at step 1's rate. On the bench the current elevator is the pilot's yoke, from DATA row 8. On
an aircraft it is the servo's own position sense. `ILENG` turns true only after the first step on
fresh sensors. A change of target while engaged keeps the integrators and slews `hdot_c`, so there is
no step at a mode change or a capture. AC 25.1329-1C para 27a(4) asks for an engagement "free of
perceptible transients".

**Release** is the clutch's, and it is instant. The box does not fade the elevator first: a fade is
an uncommanded control movement with the clutch in. What a release can still bring is the standing
force from flying out of trim. That is APTRIM1's (D8, 9.9), and it is the 2026-12-25 loop.

**What the box reports for `AP TRIM`.** It reports `de_I`, the trim effort, as a signed fraction of
full elevator travel (positive is nose up), low-passed over 5 s so that a gust or a pull-up does not
count. That is the same measure as ArduPlane's elevator output, which APTRIM1 reads on the bench, so
APTRIM1's limits apply unchanged when the box is switched in. It goes on whichever key APTRIM1
settles. On an aircraft the measured effort (servo current or link strain, 9.9) replaces it, and the
commanded `de_I` becomes a cross-check on it.

## 6. Roll, when it moves to us (ROLLIN1)

In the first slice roll is ArduPlane's, and ROLLIN1 (fix-gateway#719) limits its roll rate, either
in ArduPlane's parameters or as a ramp on the target. When roll moves to our core (ILOOP4), these
are requirements on it, so they are not lost:

- The bank command is `phi_c = clamp(K_psi * heading error, +/-bank limit)`, slewed at ROLLIN1's
  settled rate (it starts from about 5 deg/s) on the way in and on the way out.
- The bank command never steps. Any new target starts from the current `phi_c`.
- LVL and recoveries keep the full rate, which is the larger value ROLLIN1 states.
- The flight plan engine's turn lead is computed at the same rate (ROLLIN1 moves it).
- The aileron law has the same shape as step 3, with `K_phi`, `K_p` and a trim integrator.
- The lateral yardstick is section 11's: a steady bank within 0.7 deg, no overshoot in the three
  turns, and ROLLIN1's bank-trace tests.

## 7. Tuning it for another airplane

- **The gains are normalised.** Step 2 works in flight-path angle, and step 3 scales with dynamic
  pressure. So one set of gains holds across the speed range, and a first guess for a new airframe
  needs only its cruise speed (`V_ref`).
- **Per airframe:** `V_ref`, the elevator authority and the servo rate, the pitch limits, `tau_h`,
  the gains, and the AOA calibration if an AOA is fitted. The V-speeds come from the profile the
  configurator already sets, as FGCSPD's do.
- **A tune sequence** (ILOOP3) replaces AUTOTUNE. In the simulator, the box flies pitch doublets at
  `V_ref`. It fits the short-period response (the frequency, the damping, and the elevator's
  effectiveness), and sets the gains from that fit: the pitch loop critically damped with a time
  constant of about 1 s, and the flight-path loop about five times slower. AFC8b's AUTOTUNE took 3.9
  minutes. This should take about as long.
- **The proof is a second airframe tuned by the sequence alone,** with no hand edits, flying the
  section 8 tests. JSBSim's c172 in CI is that second airframe, beside X-Plane's SR22. Tuning in a
  real aircraft comes after FGCDISC, needs a safety pilot, and is not part of this record.

## 8. The tests, and the numbers to beat

**In CI** (ILOOP2): the core's unit tests through `ctypes`, covering each limit, each loss in
section 4, the engage and target-change bumps, and the anti-windup. Then FGCCI's inner-loop sequence
flown by the core on JSBSim's c172, headless, at a fixed throttle, with a test-harness wing leveller
holding roll. That sequence includes ArduPlane's `KNOWN_FAILURES` entry, a descent after a 60 s level
hold. Ours must pass it. JSBSim is on PyPI with Linux wheels, and ILOOP2 confirms its licence and its
c172 model before using it.

**On the X-Plane SR22, in one session against ArduPlane** (D7's like-for-like rule, section 11).
THR0's kit (`thr0_fly.py`) flies the same sequence on ArduPlane pitch-only and then on ours, at the
same lever, and scores both with one analyzer. ArduPlane is the bench's stock `sitlbench.parm`.

| Segment | ArduPlane pitch-only, SR22 (THR0 xp2, `TECS_INTEG_GAIN 0`) | Ours must |
|---|---|---|
| VS +500 | 52% of the rate, lag 26.5 s | be within 5% of the rate, with a lag no worse than 5.8 s (section 11) |
| VS -1,000 | 26%, lag 29.4 s | be within 14%, with a lag of 5.8 s or less |
| VS -500 after 60 s level | 24%, lag 57.5 s; stock on SITL's model: does not start | be within 14%, with a lag of 5.8 s or less, and no `AP MISTRACK` |
| ALT hold, 120 s | 142 ft high, VS swinging to -350 fpm | stay within 1.1 m |
| Capture 500 ft up / down (tau 11.6 s) | 1 ft over / never began | overshoot no more than 50 ft (D5) both ways |
| Altitude through the 15 and 25 deg turns | not measured | stay within 50 ft (proposal) |
| Engage climbing, engage descending, disengage | not measured | change pitch by no more than 1 deg off its trend in 2 s, with no elevator step at the engage cycle |
| Lever from 60% to 40% in ALT | not measured | hold within 50 ft, with the `AP TRIM` effort moving nose up |
| Idle in VS +500 | FGCSPD's runs | have FGCSPD's floor hold the speed, with the box's limits not reached |
| LVL from 26 deg nose down (the 2026-12-25 case) | about 12 s to level | be level in no more time, with no more than +0.5 g |

Then Bill flies a descent on it (ILOOP2's definition of done).

## 9. The build, split into items

| Item | Size | What | Depends on |
|---|---|---|---|
| **ILOOP2** (fix-gateway#721) | M | The C pitch core and its unit tests; the bench box with the ArduPlane lateral delegate; the relay's per-axis pass; the `ilpitch` switch position; the register's `sim` row; the JSBSim CI run; the section 8 session against ArduPlane | ILOOP1 |
| **ILOOP3** | M | The tune sequence (section 7), and a second airframe tuned by it alone | ILOOP2 |
| **ILOOP4** | M | Roll on our core (section 6), which retires the delegate | ILOOP2, ROLLIN1 |
| **ILOOP5** | S | IAS on pitch as a mode (section 3) | ILOOP2, FGCSPD |
| **ILOOP6** | M | The core on its own microcontroller, with the host firmware and CAN-FIX | AFC6b's hardware choice; FGCDISC before any servo moves an aircraft |

ILOOP3 to ILOOP6 are drafted in maos-workspace `makerplane/BACKLOG.md` as `needs-Bill`. If the CI
run on JSBSim takes ILOOP2 past M, it splits out as an item of its own.

## 10. Sources

- `doc/flight_guidance.md`: sections 3 (the interface), 4.4, 4.6, 4.7 and THR0's design state, 7,
  9.5 to 9.10, 11 (D7 and the yardstick), 14 and 15. `doc/inner_loop_keys.md`. `doc/sitl_bench.md`
  and `tools/sitl_bench/clutch.py` (the relay and the clutch).
- THR0: maos-workspace `makerplane/briefs/thr0_pitch_only_inner_loop_spike.md`, the SR22 table
  (session `ce316327b61d`). AFC8 and AFC8b: `makerplane/briefs/afc8_arduplane_sitl_xplane_spike.md`
  (the 50 Hz DATA rows and the 46 Hz median).
- The 2026-12-25 flight: fix-gateway#718 (APTRIM1), #719 (ROLLIN1), #720 and #721.
- AC 25.1329-1C, Change 2, the maos-workspace corpus copy: para 27a(4), engagement free of
  perceptible transients; 27b(1), disengagement and out-of-trim; 100b(5)(b), "an incremental normal
  acceleration in the order of 0.5 g"; Appendix A para 4b(3) and (4), a load factor below zero and
  a bank over 60 deg counted hazardous. The AC sets no load-factor or pitch-rate number for normal
  modes, so every number in sections 3 and 4 is a proposal for AERO, and none is presented as an FAA
  criterion. 14 CFR 25.1329 and AC 23.1309-1E were read for the brief and not re-searched here.
