# AER-7017 (PROV2): ALT is X-Plane's indicated altitude, on the sim bench

The live check for fix-gateway#319: a baro change moves `ALT` (the altimeter tape) by
about 1,000 ft per inHg, as the aircraft's altimeter does.

## How it runs

- **The session.** `profile.yaml` on xplane-bench: en route on V27 at 7,500 ft, autopilot
  coupled, the same route as AFC2b's session (`../aer-5856-xplane-settings`).
- **The gateway under test.** On the Beelink, `sim_follow.py` (from `../aer-6955-adf1-xplane`)
  runs `session.sh start` when the session flies. That starts `capture.py`, which loads this
  branch's database and runs, in one process, its xplane plugin with the shipped `ALT` and
  `TALT` datarefs and the autopilot adapter (which keeps `BARO` in step with the sim's
  pilot-side baro dial), the compute plugin (`PALT`), and a netfix server on 127.0.0.1:3597.
  The bench's own fixgw, its config, its checkout and the kiosk are not touched.
- **The glass.** A private pyEfis on Xvfb `:7`, from a copy of the bench's pyEfis config
  pointed at port 3597, so its tape is this branch's `ALT`. Its `HOME` is a scratch directory
  whose `.asoundrc` sends ALSA's default device to `null`, so its CAS tones do not sound.
- **The steps.** `BARO` is written on this branch's bus (the path the pyEfis baro knob uses):
  start + 0.25 inHg for 30 s, start - 0.25 for 30 s, back to start for 30 s. Frames of `:7`
  (branch) and of the kiosk `:0` (the bench's own gateway) 3 s after each step and at the end
  of each phase.
- **The truth.** A second socket reads X-Plane's own `altitude_ft_pilot`, baro dial and
  `elevation`, outside the code under test. The bench's own gateway is read for `ALT` and
  `BARO` over netfix 3490: its live config maps `ALT` from the sim's elevation, so it is the
  same flight with the old mapping.

## Result

Pending: session `a43593d1376d`, queued 2026-11-30 for the 23:00-06:00 Central window.

## Regenerate

```sh
# on the agent side, with XPBENCH_TOKEN
sh sim-session.sh submit doc/evidence/aer-7017-indicated-alt/profile.yaml AER-7017
# on the Beelink, in a directory holding fgw/ (this branch's src/ and HEAD_SHA),
# capture.py, session.sh and sim_follow.py
systemd-run --user --unit=aer7017-follow -p RuntimeMaxSec=86400 \
    --working-directory=$PWD /usr/bin/python3 $PWD/sim_follow.py --sid <id> --dir $PWD \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop'
```

Dry run with no sim: `fake_xplane.py` answers RREF and takes DREF on 127.0.0.1:49077, with
an altimeter that reads elevation + (baro - 29.92) x 1000 ft:

```sh
python3 fake_xplane.py --s 140 &
python3 capture.py fgw out --xp 127.0.0.1 --xp-port 49077 --max-s 150 --hold-scale 0.1 --glass
```
