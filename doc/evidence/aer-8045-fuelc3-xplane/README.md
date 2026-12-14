# FUELC3 on X-Plane: FUELUSED against the sim's own fuel burned (AER-8045)

Sim-bench session `044f09f649b4` (xplane-bench, SR22, V27 from HENER, 06:31-06:52Z on
2026-12-14, ended on `max_s` 1200 as planned). The fuel plugin of fix-gateway#549 ran in a
second fixgw on the Beelink, beside the bench's own gateway. It read X-Plane's fuel flow,
engine RPM and fuel on board over RREF.

![FUELUSED and X-Plane's burn over 20 minutes; FUELDIFF below](fuelused_vs_xplane.png)

Top: X-Plane's fuel burned (its fuel on board when `1 TANKS` was accepted, minus its fuel on
board now) and `FUELUSED`. Bottom: `FUELDIFF`, which after `TANKS` is X-Plane's burn minus
`FUELUSED`.

## Result

| | gal |
|---|---|
| Fuel on board at `1 TANKS` (06:32:21Z), the load | 46.223 |
| X-Plane fuel burned, 06:32:21Z to 06:52:29Z | 3.569 |
| `FUELUSED` over the same time | 3.584 |
| `FUELDIFF` at the end | -0.015 (0.4% of the burn) |
| `FUELDIFF`, the most negative it read | -0.023 |

`FUELUSED` read 0.4% above X-Plane's burn. The gap never grew past 0.023 gal and closed
again over the second half, so it is not a proportional (K-factor-type) error. The steps in
`FUELDIFF` come from X-Plane's fuel-on-board figure, which moves in small steps. Flow ranged
2.9 to 16.9 gal/hr (mean 10.7). The same fuel density converts both X-Plane figures to
gallons, so the comparison does not depend on it.

Along the way, on the live bus:

- **Restore (D3).** The scratch gateway found a `fuel_state.json` left by the afternoon's
  dry run, which had set no load. It restored it and published `FUELSTAT` 2, RESTORED, with
  `FUELREM` failed for want of a load (`fixgw.log` 06:31:19; `fuel_bus.csv` from 06:31:25).
  The first flow sample showed fuel flowing, so it also set GAP ("the engine was running when
  the gateway started", `fixgw.log` 06:32:17). That `FUELSTAT` 6 fell inside the logger's 3 s
  pause before it sent `TANKS`, so it is in the log and not in the CSV. `TANKS` cleared both:
  `FUELSTAT` 1 from 06:32:21.
- **`TANKS`** was accepted at 46.223 gal and logged to the calibration log (`fuel_log.jsonl`).
- **GAP at the end.** When the driver quit X-Plane, the flow went silent. More than 2 s later
  the plugin set GAP (06:52:31). `FUELREM` then went bad, and `FUELUSED` stopped counting.
  The last rows of `fuel_bus.csv` show `FUELSTAT` 5 and `FUELREM` flagged `b`.

## Files

- `fuel_bus.csv`: the logger's reading of every fuel key, value and flags, once a second.
- `fixgw.log`, `events.log`: the scratch gateway's log and the follower's hooks.
- `fuel_log.jsonl`: the plugin's calibration log.
- `plot.py`: makes the figure from `fuel_bus.csv` (`python3 plot.py`, matplotlib).
- `kit/`: what ran on the bench. `fuelc3-burn.yaml` is the profile. `session.sh` is the
  start and stop hooks for `sim_follow.py` (maos-workspace `processes/paperclip/scripts/`).
  `logger.py` is the logger that sent `1 TANKS`. `config/` holds the two files that differ
  from this branch's stock config: `preferences.yaml.custom` (FUEL, XPLANE and COMPUTE on;
  DEMO, FLIGHTPLAN, STATE_PERSIST, CAS and ANNUNCIATE off) and `connections/xplane.yaml` (a
  `datarefs:` block only). `connections/netfix.yaml` was the stock file with port 3591.

## To run it again

```sh
git archive <branch> src/fixgw | tar -x -C kitdir    # then mv kitdir/src/fixgw/config kitdir/config
cp kit/session.sh kit/logger.py kitdir/; cp -r kit/config/* kitdir/config/
sed -i 's/port: 3490/port: 3591/' kitdir/config/connections/netfix.yaml
# copy kitdir to ~/bench-scratch/aer8045 on the Beelink, then
sh sim-session.sh submit kit/fuelc3-burn.yaml AER-8045            # prints <sid>
ssh pyefis@10.110.10.241 'cd ~/bench-scratch/aer8045; setsid nohup python3 sim_follow.py \
    --sid <sid> --dir . --on-start "sh session.sh start" --on-end "sh session.sh stop" \
    > follow.out 2>&1 < /dev/null &'
```

The scratch gateway is started with `main()`, not `python -m fixgw.server`. That form runs
the setup twice and loads every plugin twice.
