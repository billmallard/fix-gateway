# ILOOP2: our own inner loop against X-Plane's servos, in one session

Backlog item ILOOP2 (fix-gateway#721, board AER-9184). The guidance computer flies the same steps
twice in one X-Plane session. The first pass is on X-Plane's own servos through the flight director
entry (the bench's `attitude` position). The second is on our own inner loop: the box,
`fixgw.ilbox`, with the C core in `ilcore/`, through X-Plane's servo entry (the `core` position).
Both passes meet at the same seam, the commanded pitch and bank on `ILPCMD` and `ILRCMD`.

## Setup

X-Plane 12, Cirrus SR22, an external-controller session with the autopilot epic's any-time pass
(`profile.yaml`: ATTX1's air start, 6 nm before RZS at 8,000 ft). Two private gateways of this tree
ran on the Beelink beside the bench's own fixgw, which was not touched (`gateway.sh`):

- **attitude:** `xplane_inner` on, netfix 3491.
- **core:** no inner loop in the gateway, netfix 3492. The box (`box.sh`) runs beside it over netfix
  and builds the core with the Beelink's gcc.

Both read X-Plane by RREF on their own sockets. The core side's guidance computer is told X-Plane's
capture lag (`capture_lag_s: 3.0`). The attitude side reads that lag off `xplane_inner` in its own
process, and across netfix the guidance computer reads nothing off the box, so this setting makes
the comparison one of the inner loops, not of the laws.

`iloop2_flight.py` flies ATTX1's `Flight` steps on each side in turn: LVL; ALT 20 s; VS -1,000 for
1,000 ft and its capture from above; ALT 60 s, then VS -500 for 500 ft (the descent after 60 s level)
and its capture from above; VS +500 for 1,000 ft and its capture from below; HDG +60, -90 and +90 at
the guidance computer's bank limit; ALT 20 s; DISC. Truth comes from one RREF socket at 20 Hz, and
each side's bus is logged at 5 Hz. The bench lock was held for the flight. The throttle was held at
0.70 under `override_throttles`, because the hardware axis read 1.0. `orchestrate.sh` submits the
session, releases it and collects the record.

| Run | Session | Tree | Result |
|---|---|---|---|
| `s1/` | `607055dbc0ab`, 23:04Z | `65659090` | The attitude side flew every step, but its -500 and +500 steps never flew (see below). The core side let go in VS -1,000 on an X-Plane freeze; nobody was flying, so the SR22 rolled into the bench's bank guard |
| `s2/` | 23:26Z | `c74a6af5` | Aborted on the bench's 78 kt guard in the attitude side's climb |
| `s3/` | `e6fd71282aaf`, 23:36Z | `ff94a92e` | **Both sides `FINISHED`.** No `APMSG` disconnect and no `ILMSG` on either side |

## Results: s3 (`s3/table.md`, from `analyze.py`)

| Step | Yardstick | X-Plane's servos (`attitude`) | our core (`core`) |
|---|---|---|---|
| `VS` -1,000 | within 14%, lag 5.8 s | bus -998, +0.2%; lag 5.1 s; no mistrack | bus -997, +0.3%; lag 4.6 s; no mistrack |
| capture from above | 50 ft, no rise | 10 ft over; no rise | 7 ft over; no rise |
| `VS` -500 after 60 s level | within 14%, lag 5.8 s | bus -497, +0.4%; lag 3.7 s; no mistrack | bus -496, +0.6%; lag 3.9 s; no mistrack |
| capture from above | 50 ft, no rise | 5 ft over; no rise | 5 ft over; no rise |
| `VS` +500 | within 5%, lag 5.8 s | bus +492, -1.6%; lag 5.5 s | bus +492, -1.5%; lag 5.2 s |
| capture from below | 50 ft, no rise | 6 ft over; no rise | 6 ft over; no rise |
| `HDG` +60 | 0.7 deg, no overshoot, 50 ft | bank within 0.09 deg of the command; 0 past the bug; 3 ft | within 0.41 deg; 0 past; 4 ft |
| `HDG` -90 | as above | within 0.23 deg; 0 past; 5 ft | within 0.42 deg; 0 past; 6 ft |
| `HDG` +90 | as above | within 1.51 deg; 0 past; 3 ft | within 0.55 deg; 0 past; 5 ft |
| ALT 20 s, 60 s, 20 s | 1.1 m (3.6 ft) | 1.1, 0.6, 0.0 ft | 1.4, **5.3**, 0.1 ft |
| `ILPEFF` engaged | | | -7.5% to +6.7% of travel |

- **The rates** are the bus `VS`: X-Plane's indicated vertical speed, which the law flies. `table.md`
  also gives the truth's geometric rate. Each side ran 4 to 16% off its own geometric rate, in
  opposite directions on the two sides at the same moments. That is X-Plane's weather separating the
  altimeter from the geometric height, which ATTSIM1 also found (up to 60 fpm). It is not the
  inner loop.
- **The lag** is AFC8b's "trails by": at the capture's start, the indicated altitude behind a
  perfect ramp from when VS was taken, over the rate.
- **The turns'** bank is measured against `ILRCMD`, the command the guidance computer wrote. The
  guidance computer commands about 10% less bank to X-Plane's servos, because they fly past a command
  (`BANK_OVERSHOOT`), and the full limit to the box, which reports no overshoot.
- **The ALT holds** are the truth's indicated altitude (`h_ind`, 20 Hz) against `APALTREF`, the
  altitude the law holds, to 0.1 ft.
- **The 60 s hold on the core side** went 5.3 ft (1.6 m) low, outside the 1.1 m yardstick: the one
  row the core side did not meet. It was a step in X-Plane's pressure field, not the inner loop.
  The truth's `local_vy`, integrated through the hold and differenced against `h_ind`, shows it
  (AERO's check, AER-9208). For the first 27 s the indicated altitude held within 0.5 ft while the
  airplane sank 137 fpm geometrically: the pressure field was moving the altimeter at +137 fpm
  equivalent. At the event that offset rate went to about -85 fpm within about 1 s, and stayed
  there for the rest of the hold. The guidance computer's pitch command did not change until the
  indicated altitude had already started down, and through the pull and the return the pitch
  followed `ILPCMD` within 0.25 deg. The 4.6 ft excursion and the 15 s back are the guidance
  computer's ALT law answering a ramp disturbance, the same law on both sides. The attitude side's
  60 s hold saw a steady +42 fpm drift and no step, so the two holds are not comparable. The same
  drift explains the 4 to 16% gap between the bus VS and the geometric rate. In real air a
  horizontal pressure gradient at 150 kt is worth a few fpm, not 140. A next session should set
  X-Plane's weather static and uniform, so that the 1.1 m rows test the loops.

## Frame gaps and the sensor timeout

The core times out a sensor after 0.2 s (`doc/own_inner_loop.md` section 2), and the box logs
X-Plane's frame gaps every minute (`*/core/box.log`).

- **s1:** after 19 min clean (about 37,000 frames, p99.9 60 ms, worst 120 ms), X-Plane froze for
  0.69 s of wall time and only 0.06 s of its own clock. The truth socket, a separate process, saw the
  same freeze. The box then measured the sensors' age on the wall clock, and the core let go: "Pitch
  sensor lost".
- **The fix:** the age is now on the simulator's clock, as the design runs the core. It is how far
  X-Plane's clock moved between the frames the core saw. A frozen simulator is no loss, because the
  airplane does not move; frames lost while the simulator moves are a loss. A dead X-Plane is still
  the link's loss, at 1 s on the wall clock. The two tests for it fail on the old code.
- **s3:** about 43,000 frames, p99.9 60 ms, one gap of 280 ms, and no release. So 0.2 s on the
  simulator's clock stands.

## The kit's faults that s1 and s2 found

- **ALT pressed while ALT was active.** That cancels ALT to the engage default (VS 0), so s1's -500
  and +500 steps on the attitude side flew at 0 fpm. The ALT step now presses only when ALT is not
  active.
- **The throttle.** The hardware axis read 1.0 in s1 (207 KIAS in VS -1,000). Held at 0.586 in s2,
  the SR22 settled near 125 KIAS level, and a 1,500 ft climb at +500 slowed it into the 78 kt guard.
  The private gateways set no speed floor (no stall speed), so the guidance computer held the rate
  down to the guard. That is AERO 5's pitch-only case, and FGCSPD's floor is meant to stop it. s3 held
  0.70 and climbed 1,000 ft.

## The minimum-drag speed (for FGCSPD's floor)

`glide.py` / `glide.sh`: the throttle held at idle, X-Plane's servos flying fixed pitch attitudes
(wings level), each glide averaged over 15 s after 35 s to settle.

| Run | Pitch, deg | IAS, kt | Glide angle, deg | Vertical speed, fpm |
|---|---|---|---|---|
| `g3/` | +0.5 | 79.5 | -7.03 | -1,173 |
| `g3/` | 0.0 | 79.9 | -7.42 | -1,227 |
| `g3/` | -1.0 | 83.3 | -7.61 | -1,285 |
| `g1/` | -1.0 | 84.4 | -7.32 | -1,291 |
| `g1/` | -2.5 | 88.5 | -7.97 | -1,441 |
| `g1/` | -4.0 | 94.3 | -8.44 | -1,588 |
| `g1/` | -5.5 | 100.3 | -9.04 | -1,764 |

**From 80 to 100 KIAS the idle glide only steepens with speed.** So X-Plane's SR22 has its
minimum-drag speed at idle at or below about 80 KIAS. Over that range a speed loss lowers the drag,
and pitch-only path control is speed-stable there (AERO 5). The minimum itself is not bracketed: the
bench's 78 kt low-airspeed guard ends a session below that. The +0.5 deg point had not quite settled
(1.7 kt of spread), and g1's -1.0 deg point sits 0.3 deg off g3's at the same pitch, which shows how
repeatable one point is. **For FGCSPD:** a floor in VS, ALT and the capture of 80 KIAS or more is no
lower than **X-Plane's SR22 model's** minimum-drag speed at idle, at the weight it flew. That weight
is not in the record (`sim/flightmodel/weight/m_total` was not logged), and the minimum-drag speed
goes as the square root of the weight. AERO's fit of `tan(glide) = A V^2 + B / V^2` to these seven
points (0.18 deg rms, inside the repeatability) puts the model's minimum near 68 KIAS (64 to 71),
an extrapolation below the data. **It does not carry to the aircraft.** The real SR22's minimum-drag
speed at idle is the POH best glide, 88 KIAS at 3,400 lb (8.8:1, cited in
`doc/evidence/aer-8478-glide3-xplane/`). The model glides worse (7.0 to 9.0 deg here, about 6.3 to
8.1:1) and has its minimum lower. At 80 KIAS a real SR22 at gross is below its minimum-drag speed,
the case AERO 5 exists to stop. So FGCSPD's floor for the aircraft is no lower than the POH best
glide, weight-scaled, and a floor at it is only neutrally stable: a minimum, not a target. ATTSIM1's cruise-power drag polar would put
the minimum at about 91 KIAS, but that fit holds only for its cruise data. g2 ended at GO, with the
sim still paused (fixed). The X-Plane trim was wherever the session left it, and the servos flew the
pitch.

## What was not tested

Section 11's ALT row asks for a 120 s hold, judged over 0 to 120 s and 60 to 120 s. The session
flew holds of 20, 60 and 20 s, so that row was flown short of its wording. LVL from 26 deg nose
down misses section 11's row on the model (14.9 s and 1.57 g against about 12 s and +0.5 g; see
`doc/own_inner_loop.md`, "As built"). LVL from 26 deg nose down and at 45 deg of bank, the pilot's yoke held against the box, a power cut,
the injected faults (a pitch bias, a frozen static) and engaging in a climb were all tested only on the
model in CI (`tests/ilbox/`). None of them was flown on X-Plane here. Also untested: a hardware yoke
(the yoke was not touched), the AOA limit (no calibrated vane on the bench), a second airframe
(ILOOP3), and wind or turbulence.

## Regenerate

```sh
cd doc/evidence/iloop2
python3 fit_surface.py                  # the surface model's numbers and its check
python3 analyze.py s3 > s3/table.md
# a session, from the agent container, with the bench free:
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh s4
GLIDE_ARGS="--pitches 0.5,0,-1" KEY=<beelink key> sh glide.sh g4
```
