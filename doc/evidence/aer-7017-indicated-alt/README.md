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

Session `a43593d1376d`, flown 2026-12-01 05:21-05:38 UTC on the SR22, fix-gateway `91aae56`
(this branch's change, before the merge of `dev`). Data in `run-a43593d1376d/`: `capture.csv`
(5 Hz), `capture.log`, the follower's log, and the eight frames the strip is cut from.

![The tape at each baro step](tape_strip.png)

Top row: this branch's `ALT` on a private pyEfis. Bottom row: the bench kiosk, whose own
gateway maps `ALT` from elevation. Each frame is 3 s after the step, except the first.

| Step | `ALT` before | Peak within 3 s | Change | ft per inHg |
|---|---|---|---|---|
| 29.93 to 30.18 | 7,462 | 7,687 | +225 | 900 |
| 30.18 to 29.68 | 7,453 | 7,005 | -448 | 896 |
| 29.68 to 29.93 | 7,458 | 7,691 | +233 | 932 |

- `ALT` equals X-Plane's own `altitude_ft_pilot` on all 640 rows, to within 0.4 ft.
- The sim's baro dial followed the bus `BARO` within one 0.2 s row of each step.
- For comparison, the standard-atmosphere altimeter equation gives about 870 ft per inHg at
  7,450 ft and about 920 at sea level. The 1,000 ft per inHg figure is a rule of thumb.
- After each jump, X-Plane's coupled autopilot flew back to the indicated altitude it was
  holding: the aircraft moved about 230 ft per 0.25 inHg, and the tape returned to 7,450.
  The bench row shows the old mapping: its tape followed the aircraft's true height through
  the step and disagreed with the sim's altimeter by up to about 230 ft.
- Not shown: the step was written on the bus, not turned on the pyEfis knob. The knob writes
  the same key. The private panel lacks some keys, so its VSI and airspeed are flagged.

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

The strip: `python3 make_strip.py run-a43593d1376d/frames tape_strip.png`.

Dry run with no sim: `fake_xplane.py` answers RREF and takes DREF on 127.0.0.1:49077, with
an altimeter that reads elevation + (baro - 29.92) x 1000 ft:

```sh
python3 fake_xplane.py --s 140 &
python3 capture.py fgw out --xp 127.0.0.1 --xp-port 49077 --max-s 150 --hold-scale 0.1 --glass
```
