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

Flown 2026-12-26 on the bench gateway's own `dev` (`~/src/fix-gateway`, with
#735's merge `bb2cd91e`; fixgw restarted at 08:31Z, after the pull). No staging
was needed. The driver was copied to the Beelink and the session run from the
agent container:

```sh
scp -i <key> drive.py pyefis@10.110.10.241:bench-scratch/AER-8977/
KEY=<key> sh orchestrate.sh xp3
```

### `xp1/` and `xp2/`: did not fly (sessions `203d610bcf08`, `2094e479cfb9`)

- **xp1:** the driver waited in the paused hold for `APCAPS` to offer AP, and it
  never did. The inner loop's `ILMSG` read "No altitude datum yet": with X-Plane
  paused, SITL has no altitude to set its datum from. The driver now waits for AP
  only after the release, before step 3. In the hold, `override_joystick` also
  read 1 with the clutch out, so the driver now logs it at GO and clears it.
- **xp2:** it launched straight after another session, while the standing service
  was still in its return delay (`position` `xplane`, SITL down). The driver now
  waits up to 240 s for the service to fly `ours`.

### `xp3/`: flown (session `2c3934d272e6`)

| Step | Result |
|---|---|
| X-Plane's own autopilot and FD on, in HDG and ALT, ours off | servos 1, FD 2, `heading_mode` 1, clutch out |
| The `override_joystick` probe | see XPB-033 in `src/fixgw/sim/XPLANE_BEHAVIORS.md`: with the override at 1 and the yoke ratio held at 0, the bank still followed X-Plane's FD roll command (-12 to -28 deg and back to -3, within about 3 deg) |
| AP on ours, with X-Plane's servos and FD on | AP pressed at 104.2 s; X-Plane's servos and FD read 0 at 104.82 s (`rref.csv`), the engage itself included. No message, as designed |
| HDG, ALT on ours | both at once |
| HEADBUG 30 deg right on ours | heading within 5 deg of the bug in 19 s; X-Plane's servos and FD off at every one of 97 samples |
| X-Plane's `fdir_on` pressed while ours flies | turned off again; `APMSG` "X-Plane's own FD came on: turned off"; ours stayed engaged |
| X-Plane's `servos_on` pressed while ours flies | turned off again; `APMSG` "X-Plane's own AP and FD came on: turned off"; ours stayed engaged |
| AP on ours (the disconnect) | `APDISCSRC` PILOT |

From the engage to the disconnect (105.5 to 148 s), `rref.csv` holds 390 replies
and none shows X-Plane's servos or FD on. The fixgw journal (`fixgw.journal`)
has the two comebacks, at 10:37:50Z and 10:37:57Z.

`summary.json` marks the two sim-side steps FAILED. That is the driver's own check
that each press "came on", which waited for a reply showing it on. None came: the
gateway turned each one off before X-Plane's next reply to the driver's 10 Hz
subscription. `APMSG` and the journal are the evidence that each came on and was
turned off. `keys.csv` covers only the hold: its recorder thread died when
the gateway restarted for the session, and the bus reads at each step are in
`drive.log`.

At the release, before step 1, nobody was flying the SR22, and it was in a 36 to
42 deg right bank (`rref.csv` t 55 to 58 s) until X-Plane's own autopilot came on.
