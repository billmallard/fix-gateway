# CAS slice 2 on the Beelink: engine alarm points (AER-8763, fix-gateway#468)

Beelink bench, 2026-12-23, 16:21 to 16:29 UTC. One private fixgw at a time,
run from a `git archive` of this branch (a754abf0), with its own config tree
and netfix on a spare port. The live fixgw, pyefis.service, display :0,
their config trees and the bench lock were not touched. There is no X-Plane
on this run, and no pyEfis: the evidence is the CAS slots on the bus, read
over netfix four times a second.

## 1. The shipped config, as an install boots it

`watch-shipped.log`. The branch's shipped config unchanged, DEMO on, netfix
moved to 3596, watched for 150 s with no driver.

| From boot | Window |
|---|---|
| 0 s | `CAS TEST` |
| 66 s | `CHT 3` (warning) and `CAS TEST` |
| 98 s | `CAS TEST` |

The `CHT 3` line is the demo's own scripted event (DEMO3, `plugins/demo/
engine.py`): cylinder 3 is driven 10 degC past its high alarm, held, then
recovered. The line comes up with it and clears with it. Nothing else was
raised.

## 2. A cold start, driven

`drive-driven.log`. DEMO, STATE_PERSIST and FLIGHTPLAN off
(`preferences.yaml.custom`), so `drive.py` over netfix is the engine's only
source. Each reading is a data sentence with clear flags, so like a CAN-FIX
frame it also clears the annunciate bit on every write.

| Phase | What the airplane does | Engine lines |
|---|---|---|
| 1-cold, 60 s | Power on, engine stopped on the ground, all at 10 degC, tanks 1 and 2 at 20 gal, tank 3 never written | none |
| 2-start, 25 s | TACH 1000 on the ground, oil pressure up, CHT and EGT climbing | none |
| 3-warmup-end, 15 s | The 30 s warm-up runs out, CHT still about 50 degC, below its 80 degC low alarm | `CHT 1` .. `CHT 6`, one onset each |
| 4-warm | CHT 150, EGT 500 | clear within 2 s, the 1 s hold included |
| 5-cruise | IAS 120, TACH 2400, all inside limits | none |
| 6-oilp-low | Oil pressure 5 psi for 5 s, then 60 | `OIL PRESS`, one onset, cleared |
| 7-cht3-fail | CHT 3 failed (flags `0010`) reading 0 | none |
| 8-oilt-dither | Oil temperature swung 108/112 degC around its 110 degC alarm (deadband 4), 40 writes in 10 s | `OIL TEMP`, one onset, cleared after |

Phase 8 swings every 0.25 s, inside cas's 1 s clear hold, so it shows the
line does not flap on the bus but does not by itself show annunciate's
deadband: the hold would keep the line up without it. The deadband is shown
by `test_dither_across_each_limit_makes_one_onset_and_no_clear`, which holds
each sample past the hold (Safety and Compliance review, R1).

Phase 3 is the residual: on a cold morning, every cylinder still below its
low alarm when the warm-up ends raises a warning, as each gauge already goes
red today (AER-6137).

`drive-driven-run1-wrongflag.log` is the first run. Its phase 7 sent flags
`0001`, which is secfail, not fail: a valid reading of 0, so `CHT 3` was
raised, correctly. The driver was fixed to `0010` and run again.

## 3. The same cold start with the warm-up ended by the cylinder (AER-8763)

`drive-driven-until-warm.log`, 2026-12-24 00:13 UTC, branch
`aer-8763/warmup-until-warm` (19b2eda3). Bill ruled on 2026-12-23 that each
cylinder's low CHT and EGT hold ends when that cylinder is warm, or when IAS
reaches IAS.Vgnd, instead of after 30 s. The same driver, unchanged: phase 3,
where the six CHT lines came up, now raises nothing, and phases 6 and 8 raise
`OIL PRESS` and `OIL TEMP` as before. The driver does not fly a take-off with
a cold cylinder; the unit tests cover that case.

An earlier attempt the same minute broke the driver's netfix connection at
start (BrokenPipe after `sleep 2`); with `sleep 8` before the driver it ran
clean. The commands below use 8.

## To regenerate

From a fix-gateway checkout of the branch, with the Beelink key in `$K`:

```sh
S=$(mktemp -d)
git archive HEAD src > $S/fgw.tar; git rev-parse --short HEAD > $S/REV
cp doc/evidence/aer-8763-cas-engine/{prep.sh,session.sh,drive.py,preferences.yaml.custom} $S/
(cd $S && tar -cf - .) | ssh -i $K pyefis@10.110.10.241 \
  'rm -rf ~/bench-scratch/aer8763 && mkdir -p ~/bench-scratch/aer8763 && cd ~/bench-scratch/aer8763 && tar -xf - && sh prep.sh'
ssh -i $K pyefis@10.110.10.241 'cd ~/bench-scratch/aer8763 && sh session.sh start shipped && sleep 5 &&
  ~/pyefis-venv/bin/python drive.py watch $PWD 3596 150; sh session.sh stop shipped'
ssh -i $K pyefis@10.110.10.241 'cd ~/bench-scratch/aer8763 && sh session.sh start driven && sleep 8 &&
  ~/pyefis-venv/bin/python drive.py drive $PWD 3597; sh session.sh stop driven'
```
