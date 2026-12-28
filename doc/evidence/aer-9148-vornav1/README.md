# VORNAV1: NAV flies a VOR radial in, over the station and out, in a crosswind

Backlog item VORNAV1 (fix-gateway#717, AER-9148). The guidance computer flies X-Plane's SR22 through the X-Plane inner loop (`xplane_inner`) with NAV1 on the HSI. It intercepts the San Marcus (RZS) 032 course inbound, holds it over the station and tracks it outbound to 5 nm, in a 20 kt crosswind. It is commanded only through the panel's keys: `APCMD`, `HEADBUG`, `NAVSRC`, `NAV1CRS` and `NAV1FREQSET`.

![Cross-track (top) and bank (bottom) against distance along the radial, run v3. The station is the dashed line](vornav1_v3.png)

The figure is `plot_vornav1.py v3/xtrack.csv vornav1_v3.png`, at native scale.

![The private pyEfis in run v3: captured, 1 nm before the station, 20 s after it. FMA `AP | VOR | ALT 9260`, HSI source VOR1, CRS 032](vornav1_v3_annunciation.png)

The FMA and HSI are cropped from the three frames in `v3/frames/` and shown at half scale (Lanczos).

## Setup

- X-Plane 12, Cirrus SR22, `profile.yaml`: an air start 10 nm before RZS at 9,500 ft. Each run was one xplane-bench external-controller session with the autopilot epic's any-time pass, flown on 2026-12-27 in daytime.
- The private-gateway kit is ATTLAW1's (`../attlaw1/`, unchanged), with this branch's tree on the Beelink at `~/bench-scratch/AER-9148/fgw` (`push.sh`, `gateway.sh`). The bench gateway was neither reconfigured nor restarted by the kit.
- `glass.sh` runs a private pyEfis on Xvfb `:27` against the private gateway (netfix 3491), for the frames. It uses the bench checkout of pyEfis as it was (`v3/glass/pyefis_sha`) and a copy of the bench config with only `FixPort` changed.
- `vornav1_flight.py` does the following:
  - It tunes NAV1 to 114.90 on `NAV1FREQSET` and sets `NAVSRC` 0 during the hold.
  - After the release it engages LVL, then ALT.
  - It sets the OBS 6 deg right of the bearing to the station: 032, which puts the airplane 6 deg right of the course, inbound. The OBS is set by DREF in the sim and on `NAV1CRS` on the bus.
  - It writes the wind by DREF (`sim/weather/region/*`, every layer, again every 60 s): 20 kt from 134 true, 88 deg right of the radial. X-Plane read it back at the airplane as 134/20.0.
  - It sets HDG to the course less 30 deg, presses NAV, and follows the radial to 5 nm DME outbound. Then DISC.
  - The throttle is held at 0.70 by DREF every second (`override_throttles`); the workstation's hardware axis otherwise sets it.
- `orchestrate.sh` submits, releases and ends the session from the agent container. Since v3 it holds the bench lock (`/tmp/pyefis-bench.lock`) from the hold to the end; see v2 below.

## Runs

| Run | Session | Tree | What happened |
|---|---|---|---|
| `v1/` | `eda7a5a931b1` | `2904f34c` (before dev's merge) | Captured and tracked inbound from 8.2 to 5.3 nm. Then the agent run that held `orchestrate.sh` ended, and its exit trap stopped the flight ("cancelled by the requester"). Capture and inbound only |
| `v2/` | `7250383885df` | `8d818203` (dev merged) | Captured and tracked for 46 s. At 22:44:48Z another run restarted the bench's own fixgw. Its standing `xplane_inner` writes X-Plane's `override_flightdir` to 0 as it starts. Truth shows the flag at 0 at 22:44:52.08, written back to 1 by the private gateway twice, then the servos off. The guidance computer saw `ILENG` false, "Inner loop disengaged", and disconnected. With no one flying, the SR22 rolled to the bench's 60 deg guard. This is bench interference, not the VOR law. The fix is the bench lock |
| `v3/` | `724a7eb68aaa` | `43d39723` | The full flight: `FINISHED`, no `APMSG`, no disconnect |

## Results, v3

Cross-track is from X-Plane's position alone (`xtrack.py`):

- The station is where the FAA puts RZS: 34.50953197 N, 119.77098813 W (makerplane-data navaids pack 2613).
- The radial is the OBS made true with the station's declination, as X-Plane measures it: 13.93 deg E. That is the median over 4,531 samples of the true bearing to that position less X-Plane's `nav1_bearing_deg_mag`. The variation at the airplane was 11.6 deg.
- No DME enters the cross-track.

The DME-based figure (`dme x sin(course - bearing)`, `steps.jsonl` "track") agrees away from the station: 0.66 nm at capture, 0.05 nm outbound peak, -0.04 nm at 5 nm. It is not usable near the station, because DME is slant range.

| Measure | v3 |
|---|---|
| NAV pressed in HDG 002 (a 30 deg cut) | engaged `VOR` at once (needle 0.47 of full scale, 0.63 nm right). No arm: the needle was alive and closing |
| Capture turn | 17.9 deg bank at most; the cross-track decays with no overshoot past 0.04 nm |
| Inbound, 60 s after capture to 1 nm before the station | 0.077 nm at most; about 0.03 nm left, steady |
| Within 1 nm of the station | 0.038 nm at most; bank 2.8 deg at most |
| Station passage | X-Plane FROM 0.09 nm past the station, 197 s after capture. `VOR` held, no flag on X-Plane's receiver |
| Outbound, 1 nm to 5 nm | 0.040 nm at most; 0.040 nm left at 4.93 nm |
| Wind correction | heading 7.7 deg right of track inbound and 7.6 outbound, against asin(20 sin 88 / 150) = 7.6 |

v1 repeats the capture and inbound: engaged `VOR` at once 0.65 nm right, 0.077 nm at most inbound after 60 s.

## What the flights did not test

- **A receiver that flags in the cone.** X-Plane's NAV1 went from TO to FROM with `CDIV` 1 throughout, so the flag-through path of `station.py` was not flown. The stand-in test `test_a_receiver_that_flags_in_the_cone_is_flown_through` covers it.
- **The loss cases**: a lost signal, a changed source, a retune or a localizer. These are covered by the stand-in tests in `tests/plugins/guidance/test_vor_nav.py`, not flown.
- Also not flown: NAV2; a full-scale needle (the arm, then capture); an OBS change in flight; another aircraft or speed; turbulence; ArduPlane as the inner loop.

## Files

- `profile.yaml`, `push.sh`, `gateway.sh`, `glass.sh`, `orchestrate.sh` and `vornav1_flight.py` are the kit (see their headers).
- `xtrack.py` and `plot_vornav1.py` produce the cross-track and the figure.
- Each run directory holds:
  - `truth.jsonl.gz`: X-Plane at 20 Hz, tagged with the step.
  - `fix.jsonl.gz`: the bus at 5 Hz.
  - `track.jsonl`: one row a second while tracking.
  - `steps.jsonl`, `flight.log`, `gateway.log`, `orch.log`, `session.json`, `timeline.jsonl`, and `frames/` (the private pyEfis).
- `v3/xtrack.csv` is the cross-track behind the figure.

## Regenerate

```sh
cd doc/evidence/aer-9148-vornav1
python3 xtrack.py v3 --csv v3/xtrack.csv
python3 plot_vornav1.py v3/xtrack.csv vornav1_v3.png
# a flight, from the agent container (XPBENCH_TOKEN), the bench free:
KEY=<beelink key file> sh push.sh
KEY=<beelink key file> sh orchestrate.sh v4
```
