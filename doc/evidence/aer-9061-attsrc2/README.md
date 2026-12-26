# ATTSRC2 evidence (AER-9061, fix-gateway#724)

mavlink's `HEAD` is magnetic: ArduPilot's true heading plus `MAGVAR`, read on
SITL against X-Plane's own magnetic heading.

## The kit

| File | What it is |
|---|---|
| `drive.py` | The session's driver, run on the Beelink. Ours is engaged over netfix in HDG and ALT, and three headings 90 deg apart are flown. On each, after 10 s on the bug with the wings level, 15 s of samples at 5 Hz: the bus's `HEAD` with its flags and `MAGVAR`, and X-Plane's `psi` (true), `mag_psi` (magnetic) and `magnetic_variation`. A leg passes when the median of `HEAD - mag_psi` is within 2 deg and `HEAD` reads good at every sample. It writes `drive.log`, `rref.csv`, `samples.csv` and `summary.json` |
| `orchestrate.sh`, `profile.yaml` | That session, run from the agent container: XPAPOFF1's (`doc/evidence/aer-8977-xpapoff1/`), an external-controller session on the standing service, listed in `~/sitlbench/flythrough` |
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

## The X-Plane session

Owed: flown in the next sim window with this branch staged as the bench
gateway:

```sh
ssh ... 'sh -s' < bench-deploy.sh -- --ref fix-gateway=aer-9061/attsrc2-mavlink-head-magnetic --owner AVIONICS --issue AER-9061
scp -i <key> drive.py pyefis@10.110.10.241:bench-scratch/AER-9061/
KEY=<key> sh orchestrate.sh xp1
```
