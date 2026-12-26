# ATTPROBE1: does X-Plane fly a commanded pitch and bank, and does its servo entry add to the yoke?

fix-gateway#756. Bill ruled on 2026-12-26 that the inner-loop seam moves from targets to commanded pitch and bank. This probe asks what X-Plane 12 offers at that level.

**Yes to both.** With its servos on, X-Plane's SR22 flew a pitch and a bank written to its flight director from outside, in every vertical mode tried. A vertical speed loop in the probe, through that entry and with the throttle not touched, held -500, -1,000 and +500 fpm. With X-Plane's servos off, the servo ratios can be written, they move the elevator, and they add to the yoke.

![Flight 1: pitch steps, pitch and bank together, the vertical speed loop, the silent writer](attprobe1_flight1.png)

![Flight 2: an attitude loop on the servo ratio, the servo and the yoke written together, a yoke input against X-Plane's servos](attprobe1_flight2.png)

## Setup

X-Plane 12.4.4-r2, Cirrus SR22 (G1000), 2026-12-26, two hand runs of xplane-bench on the bench workstation in daytime, with Bill's go: `20261226T152656Z` (flight 1, 15:27Z) and `20261226T154127Z` (flight 2, 15:41Z). Each was an external-controller session: an air start at 8,000 ft near RZS, X-Plane's autopilot off at the hand-over, the throttle hold released (the lever stayed at 0.58 for the whole flight), the guards on. No ArduPlane and no gateway took part. The probe ran on the same machine, read X-Plane on its own RREF socket at 20 Hz and wrote by DREF at 10 Hz. Between steps it put X-Plane's own autopilot back in HDG and ALT. Speeds were 126 to 174 KIAS.

## Results: the flight director entry (flight 1)

`override_flightdir_ptch` with `sim/cockpit/autopilot/flight_director_pitch`, X-Plane's servos on (`flight_director_mode` 2). Steps of +3, -3 and 0 deg from the level pitch.

| X-Plane's vertical mode | Write read back | Within 1.0 deg | Within 0.5 deg | Held |
|---|---|---|---|---|
| ALT hold | 100% | 2.5 to 3.6 s | 3.9 to 4.8 s | within 0.2 deg |
| VS | 100% | 2.5 to 3.5 s | 4.0 to 4.8 s | within 0.3 deg |
| Pitch sync | 100% | 2.6 to 3.4 s | 4.2 to 5.0 s | within 0.3 deg |
| Flight director only, servos off | 97% | never | never | the bars moved; the aircraft did not follow |

- **The mode does not matter; the servos do.** `altitude_mode` went on reading 6 (ALT hold) while the aircraft climbed at 850 fpm on the written pitch. Under the override X-Plane's mode annunciation says nothing about what is flown.
- **X-Plane's electric trim ran by itself.** `elevator_trim` moved through every step (for example 0.008 to 0.019 on the pitch-up, then to -0.033 on the pitch-down), and `pitch_mistrim` stayed 0.
- **Both axes together** (`override_flightdir`, pitch +2/-2 with bank +15/-15): bank within 2 deg in 1.9 to 2.2 s and held 0.7 to 1.1 deg past the command; pitch within 0.5 deg in 3.4 to 5.0 s.

## Results: a vertical speed through that entry, throttle fixed (flight 1)

The probe closed a flight path loop on the written pitch: flight path angle from true vertical speed and true airspeed, a 0.6 deg/s command ramp, the level pitch as feed-forward, and a PI term. It is a probe's loop, not a tuned law. The first descent began from X-Plane's own altitude hold.

| Commanded | 90% of the rate after | Held (second half of the step) | Overshoot | IAS | THR0, ArduPlane pitch only |
|---|---|---|---|---|---|
| -500 fpm, 60 s | 5.8 s | -497 fpm (99%), -499 to -494 | none | 157 to 165 | 24% of the rate, 57.5 s lag |
| level, 20 s | | +5 fpm | 81 fpm | 165 to 159 | |
| -1,000 fpm, 40 s | 5.6 s | -991 fpm (99%), -998 to -990 | 147 fpm | 159 to 174 | 26%, 29.4 s |
| level, 20 s | | +28 fpm | 140 fpm | 174 to 165 | |
| +500 fpm, 30 s | 3.8 s | 480 fpm (96%), 479 to 487 | 63 fpm | 165 to 148 | 52%, 26.5 s |

The THR0 column is from `makerplane/briefs/thr0_pitch_only_inner_loop_spike.md` (2026-12-22, the same aircraft, ArduPlane's TECS with `TECS_INTEG_GAIN 0`), at about 110 KIAS; this flight was faster, so the two are not like for like in speed. The pilot owns speed here, as the IAS column shows.

## Results: the writer stops (flight 1)

Pitch 2 deg below level was written for 5 s. Then nothing was written for 20 s, with the override flag left set. `flight_director_pitch` held the last written value for the whole 20 s, the aircraft held that pitch, and it descended from 7,989 to 7,863 ft at about 470 fpm with `altitude_mode` reading ALT hold. X-Plane does not take the command back.

## Results: the servo entry (flights 1 and 2)

`override_autopilot` with `sim/joystick/servo_pitch_ratio` and `servo_roll_ratio`.

- **With X-Plane's servos on, the write does not take** (flight 1). `servo_pitch_ratio` read 0 whatever was written, and the aircraft did not respond. It also read 0 while X-Plane's own autopilot was flying: this aircraft's autopilot does not show its output there.
- **With X-Plane's servos off, it takes and it moves the elevator** (flight 2). An attitude loop in the probe on the servo ratio (rough gains) ended within 0.15 deg of +3 and -3 deg pitch steps after 10 s, was 0.4 to 0.7 deg off 8 s after each return to level, and held the wings within 1.1 deg.
- **It adds to the yoke.** With the servo ratio and `yoke_pitch_ratio` written together, open loop, 2 s each:

  | Servo ratio | Yoke ratio | Sum | `total_pitch_ratio` read |
  |---|---|---|---|
  | -0.0058 | 0 | -0.0058 | -0.0027 |
  | -0.0380 | -0.0300 | -0.0680 | -0.0651 |
  | -0.0680 | +0.0300 | -0.0380 | -0.0350 |
  | -0.0180 | +0.0200 | +0.0020 | +0.0052 |
  | -0.0580 | -0.0200 | -0.0780 | -0.0751 |

  The total is the sum plus a constant 0.003 in every row. The yoke was written through `override_joystick`; a hardware yoke was not moved.
- **Trim is ours with the servos off.** `elevator_trim` did not move by itself in any servos-off phase. A write of +0.02 read back, and the attitude loop's servo ratio moved from -0.029 to -0.045 to hold the same pitch: the offload is visible.

## Results: a yoke input against X-Plane's servos (flight 2)

Servos on, the pitch held through the flight director entry, then `yoke_pitch_ratio` +0.04 for 5 s. The pitch moved 0.3 deg and came back. `total_pitch_ratio` moved for a moment and returned to its value: the servos cancelled the input. The trim ran against it, from -0.062 to -0.155 in 5 s, and ran back in 6 s after the release. `pitch_mistrim` stayed 0.

## Recommendation (to Bill)

**Use the flight director entry for the X-Plane provider, both axes, at attitude level.** It needs X-Plane's servos on and nothing else; X-Plane's own mode is ignored. It gives the bench the pilot's own trim, with no hidden elevator. The guidance computer's flight path law then flies vertical speed with the pilot's throttle, which is the case that failed on 2026-12-25.

What that provider must carry:
1. **A stuck command.** If the writer dies, the aircraft flies the last pitch and bank until someone stops it. The plugin must clear the override when the command goes old and when it stops; only something inside the sim can clear it after a gateway crash. The command-loss time of the inner-loop interface applies here.
2. **Its own annunciation.** X-Plane's modes read whatever they were. Ours are the truth; X-Plane's panel will disagree unless the plugin sets a matching mode for show.
3. **It proves our modes and laws, not an inner loop of ours.** The attitude loop and the trim are X-Plane's.
4. **A pilot's hand on the yoke is opposed, and the trim runs against it.** That is X-Plane's servo, not ours. The disconnect is the pilot's way out, as on any autopilot without control wheel steering.

**Use the servo entry for our own core** (the rescoped ILOOP2): servos off, `override_autopilot`, our attitude loop writes the servo ratios and the trim. The pilot's yoke stays live and adds, which `override_joystick` (the SITL relay's entry) does not allow.

Not tested: a hardware yoke; yaw (`servo_heading_ratio`); speeds below 125 KIAS; turbulence; any aircraft other than the SR22; a G1000 screen (only datarefs were read); the flight director entry held through a long turn with a pitch change.

## What ran

- **`attprobe.py`:** the probe and the flight. It starts an xplane-bench external-controller session in-process, releases it, and runs the steps. Every truth row carries the step, the phase and what was commanded. Every override it can set is cleared after each step and on exit.
- **`profile.yaml`:** the air start.
- **`fake_xp.py`:** the stand-in X-Plane the probe was rehearsed against before each flight.
- **`analyze.py`, `plot_attprobe.py`:** the tables above and the figures.
- **`flight1/`, `flight2/`:** `truth.jsonl.gz` (20 Hz), `steps.jsonl`, the probe's log, and the driver's timeline and result. The driver's outcome reads `cancelled` in both: the probe ends the session when its steps are done.

## Regenerate

```sh
cd doc/evidence/attprobe1
python3 analyze.py <(gzip -dc flight1/truth.jsonl.gz)
python3 plot_attprobe.py flight1/truth.jsonl.gz attprobe1_flight1.png
python3 plot_attprobe.py flight2/truth.jsonl.gz attprobe1_flight2.png
```

The rehearsal, with no sim: `python3 fake_xp.py 49100 &` then `python3 attprobe.py --rehearse 49100 --out /tmp/reh`.

The flight, on the X-Plane machine, from xplane-bench's `driver` directory: `python attprobe.py --profile profile.yaml --runs ../runs --driver .` (add `--steps servo2,yoke_fd` for flight 2).
