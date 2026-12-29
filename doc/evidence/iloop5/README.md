# ILOOP5: IAS on X-Plane's SR22

Backlog item ILOOP5 (fix-gateway#761, AER-9382). The guidance computer flies X-Plane's SR22 in IAS through the X-Plane inner loop (`xplane_inner`). It is commanded only through the panel's keys (`APCMD`, `ALTSEL`, `IASSEL`). The done-when: 10 kt steps up and down hold within 2 kt after 30 s, and a climb at full power holds its speed.

## Result (f4, with f3 beside it)

Each step was judged for 30 s, starting 30 s after the `IASSEL` change; the climb was judged for 60 s. Speeds are X-Plane's indicated airspeed (truth, 20 Hz), and the bus's `IAS` agreed within 0.02 kt. Every judged sample had the autopilot engaged, X-Plane's servos on and the flight director override set.

| Run | Step | Throttle | `IASSEL` | Worst off | Mean | Vertical speed |
|---|---|---|---|---|---|---|
| f4 | hold | 0.70 held | 110 | 0.77 kt | 110.21 | +295 to +360 fpm |
| f4 | up | 0.70 | 120 | **1.89 kt** | 119.47 | +21 to +140 |
| f4 | down | 0.70 | 110 | 0.47 kt | 110.13 | +251 to +296 |
| f4 | climb | **1.0 (full)** | 110 | 1.10 kt | 109.53 | +1,047 to +1,182 |
| f5 | hold, up, down, climb, on the head after review (924a3ec4) | as f4 | 110, 120, 110, 110 | 0.76, 1.89, 0.47, 1.10 kt | as f4 | as f4 |
| f3 | hold | 0.70 | 120 | 0.35 kt | 120.09 | +172 to +207 |
| f3 | up | 0.70 | 130 | 5.56 kt (not met; below) | 125.95 | -15 to -8 |
| f3 | down | 0.70 | 120 | 0.33 kt | 120.09 | +138 to +171 |
| f3 | climb | 1.0 (full) | 110 | 1.19 kt | 110.12 | +1,073 to +1,273 |

The IAS after each step, every 10 s (kt / fpm):

| Run, step | 0 s | 10 | 20 | 30 | 40 | 50 |
|---|---|---|---|---|---|---|
| f4 up, 110 to 120 | 110.0 / 295 | 112.5 / 11 | 115.6 / 2 | 118.1 / 21 | 119.4 / 106 | 119.8 / 135 |
| f4 down, 120 to 110 | 119.9 / 139 | 115.2 / 608 | 111.5 / 382 | 110.5 / 296 | 110.1 / 268 | 110.0 / 258 |
| f4 climb, full power | 110.0 / 251 | 113.5 / 1,514 | 110.1 / 1,322 | 109.0 / 1,182 | 109.0 / 1,113 | 109.4 / 1,101 |

**A step up toward a level speed is slow, by design.** With `ALT SEL` above (6,000 ft), IAS never descends (`doc/flight_guidance.md` 4.7). So a faster speed comes only from the power's excess, in level flight. In f4, 110 to 120 took about 40 s to come within 1 kt. In f3, 130 needed a descent at 0.70 throttle, where the SR22 levels near 127 kt. It flew level at 126 kt and never reached 130: "not met", as the mode is built. With no `ALT SEL` ahead, IAS dips the nose for speed, as the model test does (`tests/plugins/guidance/test_ias.py`). A step down trades speed for height and is quick.

**The power back after the climb (f5, AERO's case (a)).** After the full-throttle climb, the throttle went to 0.60, still in IAS 110 with `ALT SEL` above. At 10,800 ft that power cannot climb at 110 kt. IAS held about level (-40 fpm), and the speed bled 110 to 99.1 kt over 60 s, still falling about 0.07 kt/s, with nothing said (`APSPD` 0, `APMSG` empty). The pitch never reached its clamp. This is not the integral's windup AERO asked about: the integral cannot act at the `ALT SEL` bound. It is the design rule again. Below the level speed at the power set, IAS gives up the speed rather than descend away from `ALT SEL`, until FGCSPD's band (96 kt here) says "Speed low: add power" and bounds it. Whether IAS should then dip, or say so earlier, is open with AERO. (The step's summary line crashed in the kit on an empty settle window; `cut.jsonl` has the samples, and the kit is fixed.)

## Runs

| Run | What happened |
|---|---|
| `f1/` | IAS 120 held at 120.1 to 120.2 kt. 62 s in, X-Plane's `override_flightdir` went to 0 for 0.2 s from outside, and "Inner loop disengaged". There was no bench fixgw restart in the journal; a sibling kit's private gateway was torn down 6 s before. The kit now waits until no other private gateway is up |
| `f2/` | Lost to that new wait: its `pgrep` matched its own remote shell and waited out the 600 s hold (`orch.out`). Fixed with a bracketed pattern |
| `f3/` | FINISHED: 120, 130, 120, then 110 at full throttle |
| `f4/` | FINISHED: 110, 120, 110, then 110 at full throttle |
| `f5/` | The same on the head after review, then the power back to 0.60 (`cut`); the kit's summary of that step crashed, its samples are in `cut.jsonl` |

## Setup

- X-Plane 12, Cirrus SR22, `profile.yaml`: air start at 8,500 ft at 130 KTAS on VORNAV1's route. Each run was one xplane-bench external-controller session, flown on 2026-12-29 under the autopilot epic's any-time pass.
- `gateway.sh` is VSLIM1's private gateway (netfix 3491, UDP 49032), plus `stall_vs_kias: 70` for the speed protection's minimum, which IAS needs. 1.3 x 70 is 91 kt, so IAS flies 96 kt and up. There is no Vne on this private config, so the maximum side is off.
- `iloop5_flight.py`:
  - the yoke held 10 s after the air start (VSLIM1's settle);
  - AP, then `ALTSEL` 6,000 ft above;
  - IAS: hold (45 s to settle, 30 s judged), up 10 kt, down 10 kt, then full throttle at 110 kt (60 s judged);
  - ALT, then DISC.
- The throttle is held by DREF every second, 0.70, then 1.0 for the climb; the mixture is not touched.

## What the flights did not test

- A blocked pitot and the fallback to VS (the model tests do: `test_a_blocked_pitot_in_an_ias_climb_drops_it_to_vs` and its mutant).
- `IASSEL` below the minimum, IAS in a turn, the capture from IAS, and IAS with the flight director alone.
- Turbulence, another airframe, an inner loop other than X-Plane's.

## Files

Each run directory holds:

- `truth.jsonl.gz` (X-Plane at 20 Hz, tagged with the step) and `fix.jsonl.gz` (the bus at 5 Hz);
- `steps.jsonl` and one `<step>.jsonl` per IAS step at 5 Hz;
- `flight.log`, `gateway.log`, `orch.log`, `session.json` and `timeline.jsonl`.

## Regenerate

```sh
# from the agent container (XPBENCH_TOKEN), the bench free:
KEY=<beelink key file> sh doc/evidence/iloop5/push.sh
KEY=<beelink key file> sh doc/evidence/iloop5/orchestrate.sh f5
```
