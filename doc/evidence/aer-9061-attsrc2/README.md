# ATTSRC2 evidence (AER-9061, fix-gateway#724)

mavlink's `HEAD` is magnetic: ArduPilot's true heading plus `MAGVAR`, read on
SITL against X-Plane's own magnetic heading.

## The kit

| File | What it is |
|---|---|
| `drive.py` | The session's driver, run on the Beelink. Ours is engaged over netfix in HDG and ALT, and three headings 90 deg apart are flown. On each, after 10 s on the bug with the wings level, 15 s of samples at 5 Hz: the bus's `HEAD` with its flags and `MAGVAR`, and X-Plane's `psi` (true), `mag_psi` (magnetic) and `magnetic_variation`. A leg passes when the median of `HEAD - mag_psi` is within 2 deg and `HEAD` reads good at every sample. It writes `drive.log`, `rref.csv`, `samples.csv` and `summary.json` |
| `orchestrate.sh`, `profile.yaml` | That session, run from the agent container: XPAPOFF1's (`doc/evidence/aer-8977-xpapoff1/`), an external-controller session on the standing service, listed in `~/sitlbench/flythrough` |
| `probe.py` | The check itself: the tree's mavlink plugin on SITL's spare port beside the flight, its `HEAD` against X-Plane's `mag_psi` (below). It writes `probe.csv`, `probe.log` and `summary.json` |
| `dry_fake.py` | The dry run's stand-ins: a netfix server with an autopilot that engages on `APCMD` and flies the bug, and an X-Plane that answers RREF. `HEAD` is the true heading plus `MAGVAR`, or with `dev`, the true heading unchanged. It checks the driver's code paths and nothing of the gateway's |

The 2 deg bar is the driver's, not a requirement: `HEAD` is a running mean of
up to 15 samples, and compute's magnetic model and X-Plane's need not agree to
the tenth. On dev the difference was the whole variation, about 12 deg where
the bench flies (ATTSRC1's xp3 read 36.5 deg true against 24.9 deg magnetic,
`doc/attitude_source.md` section 2.3).

## Dry runs (agent container, 2026-12-26)

```sh
python3 dry_fake.py 3598 49098 400 &
python3 drive.py dry --go-file GO --no-service --netfix-port 3598 \
  --xplane 127.0.0.1 --xplane-port 49098     # touch GO after READY
python3 dry_fake.py 3599 49099 300 dev &     # HEAD true, as on dev
python3 drive.py drydev --go-file GO2 --no-service --netfix-port 3599 \
  --xplane 127.0.0.1 --xplane-port 49099
```

With `HEAD` the true heading plus `MAGVAR`, every leg passed, `HEAD - mag_psi`
0.0 and `HEAD - psi` -11.6. With `dev`, leg 1 failed, `HEAD - mag_psi` 11.6.
This shows only that the driver tells the two apart.

## The X-Plane session (2026-12-27, the branch staged at 7ea1ece9)

**The bench's own bus cannot show this.** On the standing service the bench
gateway's MAVLink plugin is the inner loop only (`ahrs: false`, its overlay
`connections/mavlink.yaml.custom`). So the bench bus's `HEAD` is the `xplane`
plugin's (`mag_psi` over RREF), never mavlink's. `drive.py`'s own legs
therefore check only the driver and the bench, not this change. `probe.py`
is the check: the tree's `Mav` class itself, with `ahrs` on, on SITL's spare
SERIAL2 (TCP 6163), into a private fixgw database whose `MAGVAR` is X-Plane's
own variation. It sends nothing on the link but the plugin's own
message-interval requests, which ArduPilot keeps per channel.

```sh
ssh ... 'sh -s' < bench-deploy.sh -- --ref fix-gateway=aer-9061/attsrc2-mavlink-head-magnetic --owner AVIONICS --issue AER-9061
scp -i <key> drive.py probe.py pyefis@10.110.10.241:bench-scratch/AER-9061/
ssh ... '~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch ours'
PROBE_S=170 DRIVE_ARGS="--throttle 0.55" KEY=<key> sh orchestrate.sh xp2
ssh ... '~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch attitude'
ssh ... 'sh -s' < bench-deploy.sh -- --restore=fix-gateway --owner AVIONICS --issue AER-9061
```

### `xp2/`: passed (session `284dc4496904`)

Ours flew HDG and ALT on 030, 120 and 210 deg magnetic. `xp2/probe/`, 849
samples at 5 Hz over the flight, 380 of them with the wings within 2 deg of
level:

| | median | worst |
|---|---|---|
| the branch's `HEAD` - X-Plane's `mag_psi` | -0.06 deg | 0.52 deg |
| the plugin's own true mean (dev's `HEAD`) - `mag_psi` | +11.63 deg | |

`HEAD` was written at 847 of 849 samples (the first second is the plugin's
connect) and never bad. X-Plane's variation read -11.703 to -11.685 deg (east).
In the turns `HEAD` lags `mag_psi` by at most 4.86 deg: the plugin's 15-sample
mean, as on dev. SITL sent `GLOBAL_POSITION_INT` 854 times on the spare port.

`drive.py`'s three legs passed too, but on the `xplane` plugin's `HEAD`
(above); they show the session flew the three headings level.

### `xp1/`: aborted (session `02292a03de80`)

The same flight at throttle 0.75, without the probe. After leg 1 the SR22
dived under ALT hold on the turn and the bench's overspeed guard ended the
session at 205 KIAS (`xp1/timeline.jsonl`). Leg 1 is the run that found that
the bench bus's `HEAD` is the `xplane` plugin's: it matched `mag_psi` to six
decimals, a float from X-Plane, not mavlink's two-decimal mean.
