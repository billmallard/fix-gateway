# FUELT2 on X-Plane: tank gauges read usable fuel (AER-8254)

Sim-bench session `c9670310f742` (xplane-bench, SR22, V27 from HENER, 06:08-06:20Z on
2026-12-17). Two private gateways ran on the Beelink beside the bench's own stack, both
reading the same X-Plane over RREF: fix-gateway `dev` (`e71d43ac`) and this branch
(`274a88de`, with `tank_unusable` pointed at the bench's delivered profile). Each had its own
pyEfis (`fcab95d`, pyEfis dev) on its own Xvfb, showing the Beelink's served panel on the
Engine tab. The profile (`profile.json`, copied from the bench) has two 42 gal tanks with
3 gal unusable, and the gauges' `FUELQn.Max` is 39 (the bench's compiled aircraft.ini).

![L Fuel and R Fuel on dev (top) and the branch (bottom) at five X-Plane tank settings](tank_gauges.png)

`drive.py` set both X-Plane tanks (DREF `m_fuel[n]`), waited for X-Plane's own
`fuel_quantity[n]` to read back, then read both buses over netfix and x11grabbed both panels.

| X-Plane tank 1 (gal) | dev FUELQ1 | branch FUELQ1 | X-Plane tank 2 | dev FUELQ2 | branch FUELQ2 |
|---|---|---|---|---|---|
| 41.978 | 41.978 | 38.978 | 42.000 | 42.000 | 39.000 |
| 19.996 | 19.996 | 16.996 | 20.000 | 20.000 | 17.000 |
| 3.978 | 3.978 | 0.978 | 4.000 | 4.000 | 1.000 |
| 2.978 | 2.978 | 0.000 | 3.000 | 3.000 | 0.000 |
| 1.979 | 1.979 | 0.000 | 2.000 | 2.000 | 0.000 |

Tank 1 reads slightly under the set value because the engine was burning from it. Every
value was unflagged on both buses. Full, dev reads 42.0 against a 39 gal scale (the pointer
pins at the top); the branch reads 39.0. Near empty, dev shows 4.0 where only 1 gal can be
burned; the branch shows 1.0, and 0.0 once only the unusable 3 gal is left. The tanks were
restored to 23.11 gal at the end (`drive.log`).

The frames were taken before the red-band aux (`redDepth`, `f7eba2aa`) was added. That commit
adds an aux and no code on this path, and no install sets it yet, so the bars draw as before.

## Files

- `steps.csv`: every step's X-Plane readback, FUELQ1/FUELQ2/FUELQT and flags on both buses,
  and FUELQ1.Max.
- `frames/`: the full x11grab of each panel at each step (`<step>_dev.png`, `<step>_br.png`).
- `tank_gauges.png`: the crop above, made by `python3 strip.py` (Pillow).
- `drive.log`, `session.log`, `events.log` (the follower, health polls removed),
  `fixgw-br.log`, `fixgw-dev.log`.
- `kit/`: what ran. `prep.sh` builds the session directory from three `git archive`s,
  `session.sh` is the follower's start/stop hook, `drive.py` the driver, `fake_xplane.py` the
  daytime rehearsal stand-in, `fuelt2.yaml` the sim profile, `config/` the overrides.

## To run it again

```sh
# in a scratch dir copied to ~/bench-scratch/aer8254 on the Beelink:
cp -r kit/. .; git archive <branch> > fgw-br.tar; git archive <dev> > fgw-dev.tar
git -C <pyEfis> archive <rev> > pr.tar; echo <rev> > REV-br; ...   # REV-dev, REV-pr
sh prep.sh
sh session.sh start --dry; sh session.sh stop            # rehearse against fake_xplane.py
sh sim-session.sh submit kit/fuelt2.yaml <ISSUE>          # from maos-workspace; prints <sid>
setsid nohup python3 sim_follow.py --sid <sid> --dir . \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop' > follow.out 2>&1 < /dev/null &
```

The private pyEfis copy rebinds R Fuel to FUELQ2 and opens on the Engine tab
(`default_tab: 2`); the Beelink's served panel binds both bars to FUELQ1.
