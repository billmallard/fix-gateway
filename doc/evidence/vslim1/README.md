# VSLIM1: a VS selection at the descent limit and one past it, flown in X-Plane

Backlog item VSLIM1 (fix-gateway#813, AER-9260). The guidance computer flies X-Plane's SR22 through the X-Plane inner loop (`xplane_inner`), commanded only through the panel's keys (`APCMD`, `ALTSEL`, `VSSEL`). It flies one selection at the limit (`VSSEL` -2,500) and one entered past it (`VSSEL` -6,000, which the guidance computer writes back at -2,500 and says so).

![The private pyEfis in run s6, cropped to the VS selection box, the altitude tape and the VSI: -2,500 entered and flown; -6,000 entered and held at -2,500; the -6,000 entry flown at -2,500](vslim1_s6_vs_box.png)

The figure is cropped from `s6/frames/at-2-flown.png`, `past-1-entered.png` and `past-2-flown.png` (x 990-1200, y 55-640), at native scale. The selection box sits partly under the FREEZE MONITOR banner, a caution of the bench's pyEfis config, not of this branch. The whole flight is recorded from that display at 2 fps in `s6/frames/flight.mp4`.

## Setup

- X-Plane 12, Cirrus SR22, `profile.yaml`: VORNAV1's route, air start at 12,500 ft. Each run was one xplane-bench external-controller session with the autopilot epic's any-time pass, flown on 2026-12-28 in daytime.
- The kit is VORNAV1's (`../aer-9148-vornav1/`): `push.sh` puts this tree on the Beelink at `~/bench-scratch/AER-9260/fgw`; `gateway.sh` runs a private gateway of it beside the bench's own (netfix 3491, UDP 49032); `glass.sh` runs a private pyEfis on Xvfb `:28` against it; `orchestrate.sh` submits, holds the bench lock, releases and collects.
- `vslim1_flight.py`, as flown in s6 (`--no-capture`):
  - **settle**: for 10 s after the release a P-D loop on the yoke holds -3 deg and wings level, so X-Plane's VSI catches up with the path after the air start (AIRLAG1, below). The yoke is let go in the pass that presses AP.
  - **ap**: AP, which engages ROL and VS at the current rate.
  - **at**: `ALTSEL` 4,000 ft below, `VSSEL` -2,500; 25 s at the rate, then ALT.
  - **past**: `ALTSEL` 4,000 ft below, `VSSEL` written -6,000; VS pressed; 25 s, then ALT. Then DISC.
  - The throttle is held by DREF every second: 0.62 level, 0.45 in the descents.

## Runs

| Run | Tree | What happened |
|---|---|---|
| `s1/` | branch | LVL at the 12,500 ft hand-over (-14.7 deg, -3,100 fpm): released "Air data lost" 6 s into the recovery, by the guidance computer's check. No VS step flown |
| `s2/` | branch | LVL at the 9,500 ft hand-over (-9.1 deg, -1,900 fpm): released "Air data lost" by the provider's own copy of the check (`ILMSG`). No VS step |
| `d1/` | clean `dev` d0400e93 | The s2 kit on `dev`: released "Air data lost" by the guidance computer's check, 5 s into the recovery. So s1 and s2 are not VSLIM1's |
| `s3/` | branch | AP at once at the hand-over, the VSI 1,260 fpm behind the path: released "Air data lost" 6 s later |
| `s4/` | branch | Left free 8 s after the release, the SR22 dived to -6,700 fpm and a bench guard paused it |
| `s5/` | branch | The yoke settle, AP, then VS -2,500 to a capture 1,500 ft below: flown at -2,510 to -2,537 fpm for 30 s; the capture passed `ALTSEL` by 125 ft and the rate bound released "Rate far from target" 13.8 s after it began |
| `d2/` | clean `dev` d0400e93 | The s5 kit on `dev`: the same, 125 ft past, released 13.4 s after the capture began. So the capture is not VSLIM1's (CAPRATE1, below) |
| `s6/` | branch | The full flight, `--no-capture`: `FINISHED`, no release |

## Results, s6

| Step | Entered | `VSSEL` on the bus | `APMSG` after the entry | Rate flown (truth, after 90%) | Peak past 2,500 | IAS |
|---|---|---|---|---|---|---|
| at | -2,500 | -2,500 | none | -2,463 to -2,536 fpm, mean -2,515 | 36 fpm | to 156 kt |
| past | -6,000 | -2,500 | "VS limited to 2,500 fpm down" | -2,471 to -2,535 fpm, mean -2,525 | 35 fpm | to 159 kt |

The inner loop never clipped a command for the rate (no "Command clipped" on `ILMSG`, no clip in the guidance computer's log): the guidance computer's own law flew the limit inside the provider's 250 fpm margin. ALT pressed at 2,500 fpm arrested 208 ft past the altitude at the press, an "ALT mistrack" caution and no release. VS for the past step was pressed while ALT was still climbing back at about +900 fpm, so the guidance computer raised "VS mistrack: climbing the wrong way" for a few seconds as the descent began (gateway log 16:49:07); that is the mistrack row doing its job on the kit's timing, not the limit.

The selection at the limit in s5 flew the same: -2,510 to -2,537 fpm for 30 s.

## The speed yield, after review (`downdraft_sim.py`)

Safety and Compliance (AER-9279) and AERO (AER-9280) both found that the first build's yield, 1 kt in 2 s, was a rate threshold that a slow steady bleed never tripped. It now yields while the TAS is more than 1 kt below the highest since the clip began. AERO's sim, run on both:

| Downdraft | f6d213f5 (rate yield): lowest TAS, times said | This branch: lowest TAS, times said |
|---|---|---|
| none | 95.0 kt, 0 | 95.0 kt, 0 |
| 2,000 fpm | 67.3 kt, 9 | 94.2 kt, 1 |
| 2,500 fpm | 51.1 kt, 27 | 93.3 kt, 1 |
| 3,500 fpm | 50.9 kt, 26 | 93.3 kt, 1 |

```sh
python3 doc/evidence/vslim1/downdraft_sim.py src
```

## Findings outside this item

- **AIRLAG1** (backlog, drafted the same day from NOPT1): LVL pressed at the air start's hand-over was released "Air data lost" in s1, s2 and on `dev` in d1, and AP pressed before the VSI caught up in s3. s2 shows the provider's copy of the check trips as well as the guidance computer's. Added to the AIRLAG1 row.
- **CAPRATE1** (backlog, drafted from s5 and d2): a capture from 2,500 fpm on X-Plane's SR22 at attitude level passes `ALTSEL` by 125 ft, against 4.4's 50 ft budget, and the rate bound releases it.

## What the flights did not test

- The provider's rate clip. It acts only on a command past the limit plus 250 fpm, which a right law never sends; the wrong-law cases are the stand-in tests (`tests/plugins/guidance/test_bounds.py`).
- The climb limit: the SR22 cannot climb 4,000 fpm. The 4,000 fpm entry is a stand-in test.
- A capture from the limit (CAPRATE1), another aircraft, turbulence, ArduPlane as the inner loop.

## Files

- `profile.yaml`, `push.sh`, `gateway.sh`, `glass.sh`, `orchestrate.sh` and `vslim1_flight.py` are the kit. `downdraft_sim.py` is AERO's review sim.
- Each run directory holds `truth.jsonl.gz` (X-Plane at 20 Hz, tagged with the step), `fix.jsonl.gz` (the bus at 5 Hz), `steps.jsonl`, `flight.log`, `gateway.log`, `orch.log`, `session.json`, `timeline.jsonl` and `frames/` (the private pyEfis, with `flight.mp4`). `at.jsonl` and `past.jsonl` are the VS steps at 5 Hz.

## Regenerate

```sh
# a flight, from the agent container (XPBENCH_TOKEN), the bench free:
KEY=<beelink key file> sh doc/evidence/vslim1/push.sh
FLIGHT_ARGS=--no-capture KEY=<beelink key file> sh doc/evidence/vslim1/orchestrate.sh s7
```
