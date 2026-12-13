# AER-7864 (BRF58): X-Plane's G1000 in OBS, against the engine

fix-gateway#475. X-Plane 12's own G1000 was put into OBS on V27, the OBS
course was set, the aircraft crossed the fix on the FROM side, and OBS was
cancelled. The keys X-Plane writes for it (`EXTSEQ`, `EXTOBSCRS`, beside
`EXTCRS`, `EXTCDI` and `EXTTF`) were logged and replayed through the engine.

![X-Plane's EXTCRS and EXTCDI against the engine's FPLCRS and FPLCDI through VTU](brf58_obs_strips.png)

`brf58_obs_strips.png` shows session `36d6643c5de4`, from the top:
- Course: X-Plane's `EXTCRS` in orange, the engine's `FPLCRS` in blue.
- CDI: `EXTCDI` and `FPLCDI`, in the same colours.
- The engine's CDI minus X-Plane's.

The light band is OBS (`EXTSEQ` = 1). The darker band is within 0.25 nm of VTU, where X-Plane shows the next leg's course (XPB-025). After OBS off, the engine has gone on to EXERT and X-Plane has not (XPB-028).

## The flights

All three flights used the X-Plane 12 SR22 (G1000) with XPNavData 2611 on the pilotless sim bench, on 2026-12-12. Each flew `profile.yaml`: V27 from 3 nm before HENER, at 7,000 ft, through VTU. VTU is collinear: 134.2 in, 133.2 out.

| | Session | OBS on | OBS off | Driver outcome |
|---|---|---|---|---|
| night 1 | `a84ddb040b40` 05:03Z | failed: `g1000n1_obs` and `g430n1_obs` do nothing (XPB-026) | - | `complete` |
| night 2 | `36d6643c5de4` 06:34Z | softkey 5, 5.8 nm before VTU | 25 s after FROM, 1.12 nm past VTU | `aborted`, flying away from VTU for 60 s |
| night 3 | `cfcaf30dd0d4` 06:46Z | softkey 5, 5.8 nm before VTU | 3 s after FROM, 0.37 nm past VTU | `aborted`, the same |

The abort is the driver's guard: a coupled flight that opens from its active fix by 1 nm over 60 s is ended. X-Plane did not sequence after OBS off (XPB-028), so its active fix stayed VTU and the guard fired. Nothing was lost before the guard. The fixtures end at the last row before the data stopped.

## What ran

`session.sh` was the bench hook, run by the sim-bench follower when each session started and stopped. It starts a private gateway on the Beelink from fix-gateway `dev` 079e6fa8:
- netfix on 3493;
- the `xplane` plugin on udp_in 49013, reading datarefs only, with no send, no dataref writes and every adapter off;
- the configuration in `overrides/`.

The hook then starts `obs58.py`. The bench's own fixgw and pyEfis were not touched.

`obs58.py` keeps its own RREF subscription as truth, logs the private gateway's keys at 5 Hz (`bus.csv`), and takes the pilot steps:
- arm within 6 nm of VTU;
- press OBS, probing PFD softkeys 5, 4 and 6 (XPB-026);
- step the course to 144 with `g1000n1_crs_up`/`crs_down`, one press per read-back;
- wait for FROM, hold, then press OBS again;
- watch.

Each step is written to `steps.jsonl`.

The committed `obs58.py` is night 3's. Night 2's differs in two constants only: `FROM_HOLD_S = 25.0`, and a 60 s watch at 5 s marks rather than 120 s at 2 s. Night 1 pressed the `g1000n1_obs` and `g430n1_obs` commands instead of the softkey probe.

`sessions/` holds:
- each night's `steps.jsonl`;
- the full bus logs of nights 2 and 3, gzipped (`night2_bus.csv.gz`, `night3_bus.csv.gz`).

## Regenerate

The fixtures, from the bus logs. The bounds run from 60 s before `EXTSEQ` first reads 1 to the last row where `LAT` changed. The second number of each pair is the bus clock's epoch.

```sh
cd doc/evidence/aer-7864-brf58
zcat sessions/night2_bus.csv.gz > /tmp/n2.csv
zcat sessions/night3_bus.csv.gz > /tmp/n3.csv
python3 build_fixture.py /tmp/n2.csv ../../../tests/sim/fixtures/brf58_obs_xplane_2026-12-12.csv.gz 1797057660.371 1797057938.691
python3 build_fixture.py /tmp/n3.csv ../../../tests/sim/fixtures/brf58_obs_off_xplane_2026-12-12.csv.gz 1797058379.434 1797058658.155
```

The plot, from the repo root:

```sh
PYTHONPATH=src:. python3 doc/evidence/aer-7864-brf58/plot_brf58.py
```

To fly it again, follow the sim-bench contract (`makerplane/processes/sim_bench.md`):
- submit `profile.yaml`;
- unpack this directory with fix-gateway's `src/` as `fgw/src` on the Beelink;
- arm `sim_follow.py` there with `--on-start "sh session.sh start" --on-end "sh session.sh stop"`.

Two things to set up first:
- The bench's NAV1 course decides X-Plane's first OBS course (XPB-027).
- `FROM_HOLD_S` must stay well inside the driver's 60 s guard.
