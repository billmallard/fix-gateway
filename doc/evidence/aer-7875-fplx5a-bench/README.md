# FPLX5a bench evidence: no call keeps X-Plane's G1000 on its leg after an in-flight load (AER-7875)

fix-gateway#494. FPLX4 (`../aer-7315-fplx4-bench/`) found that loading a plan in flight
puts X-Plane's G1000 on entry 0, and that re-selecting the leg did not reliably restore
it. This directory is the measurement that settles whether any call sequence does, and
the bench run of what replaced it: the crossfill now sends only on the ground.

## Result

**No call sequence the in-sim plugin can make is reliable.** Toward GVO (entry 2) every
sequence failed, in both sessions, 17 of 17, and so did the plugin's own rollback. Each
time X-Plane reported GVO active and flew the course of the leg after it, GVO to GOLET,
131.45 deg, 10 to 17 nm off. Toward RZS (entry 1) 2 of 5 tries did the same, with RZS
to GVO (263.04 deg). Toward SXC (entry 11) and AVOLS (entry 12, the last en-route leg)
all 16 passed.

| Leg (entry) | Tries | On the leg after | Failing course flown |
|---|---|---|---|
| RZS (1), first en-route leg | 5 | 3 | 263.04 deg, the RZS -> GVO leg |
| GVO (2), the FPLX4 failure, s1 (8 s after RZS) and s2 (established) | 17 | 0 | 131.45 deg, the GVO -> GOLET leg |
| SXC (11) | 7 | 7 | - |
| AVOLS (12), last en-route leg | 9 | 9 | - |

The failure is not one call: `direct_to`, `set_dest`, a walk up the plan, the same
after a delay or twice, and the plugin's rollback restore all failed identically toward
GVO. Every failure flew the *next* leg's course with the right fix reported active.
A pattern that fits three of the four fixes is the turn after the fix: 120 deg after RZS
and 132 deg after GVO failed, 46 deg after SXC passed. AVOLS (148 deg to KSMX, the
destination) passed and does not fit, so this is a note, not an explanation.

So the gateway's crossfill sends a plan only on the ground (`IAS` below `IAS.Vgnd`), and
holds it in flight with `XP HELD IN FLIGHT`, or `XP HELD NO IAS` without a usable
airspeed. The `glass/` run below shows it on the FPL page.

## How it was run

Three sim-bench sessions on 2026-12-12 (05:22-05:44 UTC), X-Plane 12.4.4, SR22 G1000,
xplane-fpl-bridge 0.1.1, route KSBA RZS GVO V27 AVOLS KSMX (`s1.yaml` to `s3.yaml`):

| Session | Profile | Outcome |
|---|---|---|
| `d06553e9875f` (`s1/`) | 5.5 nm before RZS to GVO; GVO tried 8 s after RZS sequenced | aborted: "flying away from GVO for 60 s while coupled" |
| `94f14909129d` (`s2/`) | 13 nm before GVO, established, to GOLET | aborted: the same |
| `1c5a8e442c21` (`s3/`) | 8 nm before SXC to AVOLS | complete |

`xf5a.py` ran on the Beelink inside each session (via `sim_follow.py` and `session.sh`)
as the in-sim plugin's only client; the bench's own crossfill was off and nothing on the
bench was restarted. Per leg it waited for the autopilot to couple and for X-Plane's
desired course to be steady and match the leg's course computed from the plan (within
4 deg); that course is C0. Each trial then:

1. pushed the route, as fix-gateway writes it (`r1.fms`; `r1u.fms`, R1 plus a user
   waypoint after AVOLS, for a changed plan), which puts the G1000 on entry 0;
2. made one call sequence (below), timed from the push's ack or its read-back;
3. was judged 7 to 15 s after its last call: the active entry is the leg's, and the
   desired course is within 2 deg of C0 or of the direct-to course from where the call
   was made.

| Method | Calls |
|---|---|
| `A_dto` | `direct_to j` at the read-back (FPLX4's branch) |
| `B_dest` | `set_dest j` at the read-back |
| `C_walk` | `set_dest 1`, `2`, ... `j`, 1 s apart |
| `H_prev_dest` | `set_dest j-1`, then `j` (the same as `C_walk` for j = 2, so not run there) |
| `E_dto_ack` | `direct_to j` 0.3 s after the push ack, before the read-back |
| `D_dto_late` | `direct_to j` 5 s after the read-back |
| `F_dest_dto` | `set_dest j`, then `direct_to j` 1 s later |
| `G_dto_twice` | `direct_to j` twice, 2 s apart |
| `RB_plugin` | push R1U, roll it back: the plugin's own restore (`set_dest` to the entry before the push) |
| `RB_<m>` | the same, then method `m` after `rolled_back` |
| `<m>+R1U` | method `m` after pushing the changed plan |

The first method that passed on a leg was repeated, then run with R1U and through a
rollback, before the rest were tried. A leg's trials stopped 2 nm before its fix.

## X-Plane's nav data in `raw.jsonl` (rebuilt 2026-12-13, AER-7986)

X-Plane's nav data on the bench is licensed (XPNavData, cycle 2611) and may not be
reproduced (`src/fixgw/sim/XPLANE_BEHAVIORS.md`, XPB-021). The plugin's read-backs in
`s1/`, `s2/` and `s3/` carried its fix positions and elevations, so those logs were rebuilt with
`tests/plugins/xplane/data/fplx3_faa_rebuild.py` (method in the README beside it):
every line, message, entry type, ident and order is X-Plane's, and every position and
elevation it read back is the FAA's, from the FAA CIFP (`FAACIFP18`, cycle 2611, public
domain). Lines the gateway sent are unchanged.

Against the recording, positions moved by at most 1.1e-5 deg (under 0.001 nm) and
KSBA's elevation from 13 to 14 ft. No finding here rests on those values: the checks
read entry types, idents, order, active entries and the courses in X-Plane's truth log.

`live.jsonl` and `truth.jsonl` are the aircraft's state (position, course, bearing,
distance), not nav data records, and are as recorded. `glass/raw.jsonl` is the stand-in
plugin's, which only echoes what the gateway sent.


## Judged from X-Plane's truth log

`judge.py <dir>` re-judges every trial from the session's `truth.jsonl` (X-Plane's own
state at 5 Hz, `gps_crs_mag`, `dest`, `gps_xtk_nm`). The two clocks are aligned by the
aircraft's position, which both the truth log and the probe's RREF log (`live.jsonl`)
record: median position error 0.00004 to 0.00005 deg (about 5 m). The truth verdict
matches the live one for every trial.

| Session | Leg | Trial | Truth | Course flown | C0 | Direct-to | XTK nm |
|---|---|---|---|---|---|---|---|
| s1 | 1 RZS | A_dto | FAIL | 263.04 | 23.2 | 26.53 | -2.92 |
| s1 | 1 RZS | B_dest | PASS | 23.19 | 23.2 | - | -0.59 |
| s1 | 1 RZS | B_dest | FAIL | 263.04 | 23.2 | - | -2.19 |
| s1 | 1 RZS | B_dest+R1U | PASS | 23.2 | 23.2 | - | -0.39 |
| s1 | 1 RZS | RB_plugin | PASS | 23.2 | 23.2 | - | -0.12 |
| s1 | 2 GVO | A_dto | FAIL | 131.45 | 263.1 | 263.79 | -12.89 |
| s1 | 2 GVO | B_dest | FAIL | 131.45 | 263.1 | - | -12.27 |
| s1 | 2 GVO | C_walk | FAIL | 131.45 | 263.1 | - | -12.29 |
| s1 | 2 GVO | E_dto_ack | FAIL | 131.45 | 263.1 | 268.91 | -13.04 |
| s1 | 2 GVO | D_dto_late | FAIL | 131.45 | 263.1 | 269.91 | -13.83 |
| s1 | 2 GVO | F_dest_dto | FAIL | 131.45 | 263.1 | 269.85 | -14.74 |
| s1 | 2 GVO | G_dto_twice | FAIL | 131.45 | 263.1 | 270.15 | -15.55 |
| s1 | 2 GVO | RB_plugin | FAIL | 131.45 | 263.1 | - | -16.28 |
| s1 | 2 GVO | B_dest (recovery) | FAIL | 131.45 | 263.1 | - | -17.03 |
| s2 | 2 GVO | A_dto | FAIL | 131.45 | 263.1 | 263.15 | -10.31 |
| s2 | 2 GVO | B_dest | FAIL | 131.45 | 263.1 | - | -9.86 |
| s2 | 2 GVO | C_walk | FAIL | 131.45 | 263.1 | - | -10.41 |
| s2 | 2 GVO | E_dto_ack | FAIL | 131.45 | 263.1 | 270.09 | -11.26 |
| s2 | 2 GVO | D_dto_late | FAIL | 131.45 | 263.1 | 271.19 | -12.07 |
| s2 | 2 GVO | F_dest_dto | FAIL | 131.45 | 263.1 | 272.49 | -12.82 |
| s2 | 2 GVO | G_dto_twice | FAIL | 131.45 | 263.1 | 273.22 | -13.61 |
| s2 | 2 GVO | RB_plugin | FAIL | 131.45 | 263.1 | - | -14.32 |
| s3 | 11 SXC | A_dto | PASS | 133.67 | 133.8 | 133.68 | -0.04 |
| s3 | 11 SXC | A_dto | PASS | 133.29 | 133.8 | 133.3 | -0.05 |
| s3 | 11 SXC | A_dto+R1U | PASS | 132.77 | 133.8 | 132.78 | -0.05 |
| s3 | 11 SXC | RB_plugin | PASS | 133.89 | 133.8 | - | -0.28 |
| s3 | 11 SXC | RB_A_dto | PASS | 131.34 | 133.8 | 130.8 | 0.09 |
| s3 | 11 SXC | B_dest | PASS | 133.91 | 133.8 | - | -0.11 |
| s3 | 11 SXC | B_dest | PASS | 133.91 | 133.8 | - | -0.11 |
| s3 | 12 AVOLS | A_dto | PASS | 87.86 | 87.7 | 87.85 | 0.04 |
| s3 | 12 AVOLS | A_dto | PASS | 88.15 | 87.7 | 88.13 | 0.05 |
| s3 | 12 AVOLS | A_dto+R1U | PASS | 88.55 | 87.7 | 88.53 | 0.05 |
| s3 | 12 AVOLS | RB_plugin | PASS | 87.7 | 87.7 | - | 0.27 |
| s3 | 12 AVOLS | RB_A_dto | PASS | 90.32 | 87.7 | 90.25 | 0.06 |
| s3 | 12 AVOLS | B_dest | PASS | 87.73 | 87.7 | - | 0.3 |
| s3 | 12 AVOLS | B_dest | PASS | 87.74 | 87.7 | - | 0.21 |
| s3 | 12 AVOLS | B_dest+R1U | PASS | 87.75 | 87.7 | - | 0.18 |
| s3 | 12 AVOLS | RB_plugin | PASS | 87.76 | 87.7 | - | 0.25 |

## The hold on the glass (`glass/`)

`glass.py` on the Beelink, 2026-12-12 09:19 UTC, with fix-gateway staged on this branch
(`bench-deploy.sh --ref fix-gateway=aer-7875/fplx5a-keep-leg`, `5171d6bb`) and X-Plane
not running. It backed up `connections/xplane.yaml`, `flightplan_state.json` and
`persist_state.json`, turned crossfill on aimed at a stand-in plugin (`fake_bridge.py`,
from the FPLX7 kit) on 127.0.0.1:49824, restarted fixgw and pyEfis, committed
KSBA RZS GVO KSMX with pyEfis's own `FixBridge.publish`, and wrote `IAS` over netfix:

| Step | IAS | XFSTAT | XFMSG |
|---|---|---|---|
| 0 | never written (old) | 4 | `XP HELD NO IAS` |
| 1 | 110 kt, refreshed at 2 Hz | 4 | `XP HELD IN FLIGHT` |
| 2 | 20 kt (Vgnd 40) | 1 | `XP SENT 4` |

Each step tapped the Flight Plan tab and took a SIGUSR1 frame (`step<n>.png`) and an
x11grab frame (`step<n>_x11.png`); the two agree on every step.
`header_steps_2x.png` is the FPL header of all six, nearest-neighbour 2x (rows: steps 0
to 2; left SIGUSR1, right x11grab). The restore put all three files back (`cmp` same),
and `bench-deploy.sh --restore=fix-gateway` returned the bench to `dev`.

## Not covered

- A middle leg other than GVO: s2 aborted before GOLET (entry 3), so the middle entry
  rests on GVO alone, the case the issue names.
- Methods `E` to `H` ran only toward GVO; toward RZS, SXC and AVOLS the first passing
  method's follow-ups used the time. They would not change the result: GVO refused all.
- A rollback that follows a push begun on the ground and finishing after takeoff (a
  4 s window) is not held; the rollback restores with the plugin's `set_dest`.
- No path through the G1000's own Activate Leg or Direct-To keys was tried: there is no
  scripted press on the sim bench.

## Commands

```sh
sh sim-session.sh submit s1.yaml AER-7875      # and s2, s3; the token is the agent's
# on the Beelink, one follower per session:
XF5A_ARGS="--repro 2" python3 sim_follow.py --sid <s1> --dir s1 \
    --on-start "sh session.sh start" --on-end "sh session.sh stop" --deadline 2026-12-12T12:00
sh sim-session.sh fetch <sid> s1                # session.json, timeline, truth
python3 judge.py s1                             # judged.jsonl and the table above
~/pyefis-venv/bin/python glass.py --dir glass   # the hold on the FPL page
python3 fake_xp.py --port 49821 --xp-port 49100 --start 2   # the day-time stand-in
python3 xf5a.py --dir reh --xp 127.0.0.1 --xp-port 49100 --port 49821 --couple-s 2
```
