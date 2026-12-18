# WIND2 on X-Plane: the stock wind stages against the sim's own wind (AER-8363)

Sim-bench session `dd328cb2db38` (xplane-bench, SR22, profile `kit/wind2-hener-turn.yaml`,
2026-12-18 05:38:11-05:54:40Z, outcome `complete`, sequence HENER 57.8 s, VTU 568.7 s, EXERT
988.1 s). The route was V27 from 20 nm before HENER (about 084), a right turn at HENER onto
about 145, then to VTU.

The kit ran a second, read-only fixgw on the Beelink, beside the bench's own gateway, which
was not touched. It ran fix-gateway `53655c94` (the head of #609, merged to `dev` as
`a3c8d81b`), so the stock `compute.yaml` wind stages, the gate and the closed-gate hold are the
ones on `dev`. It read X-Plane over RREF. A private pyEfis (`dev` `e8a98f28`, with a copy of
the bench's own panel config) drew the PFD on Xvfb :26. At 05:40:05Z the kit wrote 270 true at
20 kt to all 13 region wind layers. The wind held, so it never had to write it again. X-Plane's
own `sim/weather/aircraft/wind_now_direction_degt` / `wind_now_speed_msc` against its true
heading `psi` is the truth. At the end of the session the kit set the weather preset back to
Clear.

![PFD wind block and map wind line, 3x nearest-neighbour](wind_blocks_x3.png)

Left: the PFD wind block, cropped (130,670)-(290,745) and scaled 3x nearest-neighbour. Right:
the moving map's wind line, cropped (1265,30)-(1480,110) and scaled 2x. Top to bottom:

| Frame (UTC) | Glass | Bus (HWIND / XWIND, flags) | X-Plane (head / cross) |
|---|---|---|---|
| `straight-3` 05:42:06, leg to HENER, HDG 085 | TW 20, LX 3; map 260/20 | -19.9 / -2.9, good | -19.9 / -2.4 |
| `turn2-b` 05:47:33, turn at HENER, bank 19.9 deg | **amber TW X, RX X**; map 259/20 in grey | -19.9 / +2.5, `bad` | -19.7 / +3.2 |
| `p-054837` 05:48:38, leg to VTU, HDG 145 | TW 9, RX 17; map 259/20 | -9.0 / +17.5, good | -9.0 / +17.9 |

The full frames are in `frames/`. WINDDIR reads 259-260 magnetic: that is 270 true with
X-Plane's -11.7 deg variation (east). HWIND is positive for a headwind, and XWIND positive
from the right.

In the turn, WINDSPD/WINDDIR held 20.0 kt / 259.3 from before the turn, still `bad`, and the
components resolved that held wind against the turning heading (Safety and Compliance's
ruling, AER-8365). This is why the bus components follow the truth through the turn while
both show `bad`. The map draws the held wind in grey.

## Over the whole session (`bus.csv.gz`, 2 Hz)

- Level flight with the wind set and the key good: 1,673 rows. The largest difference from
  X-Plane was 0.03 kt head and 1.9 kt cross. DoD 3 asks for 3 kt.
- No row read good with more than 10 deg of bank. 39 rows were over 10 deg, and all of them
  were `bad`.
- `bad`/`old` stretches:
  - 05:38:36-05:39:05: start-up, before X-Plane answered, then the 5 s settle;
  - 05:47:29-05:47:54: the turn at HENER, including the settle;
  - from 05:54:42: the session ending and X-Plane going quiet.
- On the straight legs the gate never flickered.

`captures.jsonl` holds each frame's bus values and the truth at that instant. Its `turn1-*`
and `turn3-*` frames fired at session start and end, when X-Plane was not answering and the
kit's bank read as unknown. They show no turn; disregard them.

## Files

- `wind_blocks_x3.png`, `frames/`: as above.
- `captures.jsonl`: per frame, the bus (value, netfix flags `aobfs` letters) and the truth.
- `bus.csv.gz`: the private gateway's wind keys, inputs and gate keys, with the truth, twice a
  second.
- `kit/`: what ran.
  - `prep.sh` builds the session directory from `git archive`s of the branch and of pyEfis.
  - `session.sh` holds the `sim_follow.py` start and stop hooks.
  - `wind.py` is the logger. It sets the wind, takes the truth and grabs the frames.
  - `fake_xplane.py` is the stand-in used for the dry run.
  - `config/` holds the two files that differ from stock: `preferences.yaml.custom` and a
    `datarefs:`-only `xplane.yaml`. netfix moved to 3593.

## To run it again

```sh
git archive <rev> src > fgw-br.tar; git rev-parse --short <rev> > REV-br
git -C $PYEFIS archive origin/dev src pyEfis.py > pr.tar; git -C $PYEFIS rev-parse --short origin/dev > REV-pr
cp $MAOS/makerplane/processes/paperclip/scripts/sim_follow.py kit/    # maos-workspace
tar -cf - -C kit . fgw-br.tar pr.tar REV-br REV-pr | \
  ssh pyefis@10.110.10.241 'mkdir -p ~/bench-scratch/aer8363 && cd ~/bench-scratch/aer8363 && tar -xf - && sh prep.sh 10.110.10.167 49000'
sid=$(sh sim-session.sh submit kit/wind2-hener-turn.yaml AER-8363)    # maos-workspace processes/paperclip/scripts
ssh pyefis@10.110.10.241 "cd ~/bench-scratch/aer8363 && setsid nohup python3 sim_follow.py --sid $sid --dir . \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop' > follow.out 2>&1 < /dev/null &"
```

For a dry run, run `prep.sh 127.0.0.1 49100`, start `python3 fake_xplane.py --port 49100`,
then `sh session.sh start`. The stand-in flies 084, turns at 25 deg of bank to 145, honours
the region wind DREFs, and adds a 0.1 g slip from 200 s to 230 s.
