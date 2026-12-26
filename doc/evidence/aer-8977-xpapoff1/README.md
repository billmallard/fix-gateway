# XPAPOFF1 evidence (AER-8977, fix-gateway#715)

X-Plane's own autopilot and flight director stay off while ours flies.

## The kit

| File | What it is |
|---|---|
| `drive.py` | The session's driver, run on the Beelink. X-Plane's own autopilot is put on in HDG and ALT. The `override_joystick` probe runs. Ours is engaged over netfix, then a heading change and a sim-side engage are flown while ours is engaged. Finally ours is disconnected. It writes `drive.log`, `rref.csv` (X-Plane's side, every reply), `keys.csv` (the bus at 5 Hz) and `summary.json` |
| `orchestrate.sh`, `profile.yaml` | That session, run from the agent container. This is SITLBENCH1's `orchestrate.sh` without the rail cut and the plan backup: an external-controller session on the standing service, listed in `~/sitlbench/flythrough` |
| `dry_fake.py` | The dry run's stand-ins: a netfix server with an autopilot that engages on `APCMD`, and an X-Plane that answers RREF, takes CMND and DREF, and turns its own servos and FD off 0.3 s after ours engages. It checks the driver's code paths and nothing of the gateway's |

## `dry3/`: the driver on the stand-ins (agent container, 2026-12-25)

```sh
python3 dry_fake.py 3597 49097 220 &
python3 drive.py dry3 --go-file GO --no-service --netfix-port 3597 \
  --xplane 127.0.0.1 --xplane-port 49097     # touch GO after READY
```

Every step passed (`summary.json`). This shows only that the driver runs from
start to end: the stand-in turns X-Plane's autopilot off by itself, as the
branch's adapter is meant to.

## The X-Plane session

Before the session, stage the branch as the bench's fixgw and copy the driver
to the Beelink:

```sh
ssh -i $BEELINK_SSH_KEY pyefis@10.110.10.241 'sh -s' < bench-deploy.sh -- \
  --ref fix-gateway=aer-8977/xp-autopilot-off --owner AVIONICS --issue AER-8977
scp -i $BEELINK_SSH_KEY drive.py pyefis@10.110.10.241:bench-scratch/AER-8977/
KEY=$BEELINK_SSH_KEY sh orchestrate.sh xp1
```

Not flown yet.
