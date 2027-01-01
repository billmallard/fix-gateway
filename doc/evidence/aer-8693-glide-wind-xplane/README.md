# GLIDE-WIND on X-Plane: the glide ring through a turn on the held wind (AER-8693)

Sim-bench session `adbd039fe206` (xplane-bench, SR22, external-controller kind,
profile `kit/glidewind-smx.yaml`), flown 2026-12-22 23:33-23:41Z on Bill's
go-ahead to fly early. The gateway is fix-gateway `dev` at `6d278b7e`, the merge
of #656, on a private gateway beside the bench's own. The glide ratio is 6.0:1.

![The cycle against time, and the two rings at roll-out](glide_wind.png)

- **Left:** the bank from the engine cut to ARRIVAL (1,000 ft above the
  terrain). Under it three bands: the ring valid, the ring marked held
  (`GLDSTAT` `0x80`), and `WINDSPD` flagged bad.
- **Right:** at roll-out from the orbit (L, 23:38:31Z), the march replayed from
  the same position and height, once on the held wind (orange) and once on the
  live wind after WIND2's settle (blue). North up, nm from the aircraft.

The figure was drawn with `kit/figure.py run1 0`, from `run1/`.

## Results

| | |
|---|---|
| Ring absent after the cut | **never** (GLIDE3: 33.1 s in an 82 deg turn) |
| Descending orbit | 360 deg left in 124 s, bank about 16 deg, **3,663 ft lost** (`TALT` 7,648 to 3,757 ft) |
| Ring through the orbit | valid on 100 % of rows; `0x80` set on 98 % (the first glide tick after the bank) |
| Turn toward KSMX | 29.6 s over 10 deg of bank; ring valid throughout, `0x80` set |
| `0x80` with `WINDHELD` not true | 2 rows, at most 0.5 s, within glide's 1 s tick; none on a bad wind that was not held |
| Wind held through the orbit (bus) | 15.9 kt from 115 mag |
| Live wind after the settle (bus) | 22.8 kt from 160 mag |
| X-Plane's own wind at roll-out | 21.9 kt from 174 true |
| Held-wind ring minus live-wind ring at L, largest overstatement | **+0.32 nm at 270 true** (1.29 against 0.97 nm, 32 % of that radial) |
| Safety's line (AER-8701): arrival height x glide ratio | 0.99 nm; **no radial over it** |
| Largest difference either way | 0.33 nm (understated, at 020 true) |
| To the field, P0 (first valid ring after the turn, `0x80` set) | predicted 0.75 nm along 296 true, flown 0.85 nm; X-Plane flew 5.85:1, replay at that ratio 0.71 nm |

Per radial, held minus live at L, nm, 000 to 350 true in steps of 10
(`run1/report.md`):

    -0.27 -0.27 -0.33 -0.32 -0.27 -0.24 -0.30 -0.14 -0.19 -0.14 -0.04 -0.05
    +0.00 +0.02 +0.04 +0.05 +0.05 +0.05 +0.09 +0.04 +0.06 +0.09 +0.08 +0.23
    +0.17 +0.17 +0.25 +0.32 +0.18 +0.07 +0.05 -0.00 -0.04 -0.16 -0.17 -0.21

**Reading it:**

1. **The ring stayed up through both turns, marked held.** That holds for a
   360 deg descending orbit and for the turn toward the field. GLIDE3 lost the
   ring for 33.1 s in the turn toward the field.
2. **The held wind went wrong with height, as Bill's note expected.** X-Plane's
   wind veered 45 deg and strengthened 7 kt between the top and the bottom of the
   orbit (on the bus), and the ring on the held wind overstated reach by up to
   0.32 nm toward the west, where the held wind gave more tailwind than the
   live one, and understated it toward the north and north-east. That is under Safety's 0.99 nm line, so
   by their criterion no height-lost limit goes to Bill.
3. **The line is absolute, the error is not.** The roll-out was only about
   2,900 ft above the terrain, so the whole ring was 0.4 to 2.5 nm, and 0.32 nm
   is 32 % of the radial it sits on. An error of 0.99 nm would be at least
   40 % of every radial here, so at this height the line catches only very
   large errors. Whether the
   criterion should also be relative is a question for Safety and Compliance,
   not a finding against the code.
4. **One wind profile, one orbit.** X-Plane's lowest two wind layers here were
   at 3,929 and 7,857 ft, so the shear was linear between them. A real friction
   layer can turn faster near the ground.

## What went wrong, and what it does not affect

- **The climb after ARRIVAL porpoised.** The VS toggle is fixed: the kit logged
  "VS already engaged: alt_vs not sent" and VS stayed engaged. But the speed
  loop's glide rule (below the target less 6 kt, force -1,800 fpm) also ran in
  the climb under power. It swung 92 to 122 KIAS around 1,500 to 1,800 ft MSL,
  about 750 ft above the terrain. **The session was cancelled at 23:41Z, after
  ARRIVAL, by the requester**, before the 500 ft MSL floor came into play. Every
  number above comes from before ARRIVAL. The kit now applies that rule only
  with the engine failed (`kit/glide_fly.py`, `trim_speed`). **That fix has not
  been flown.**

Not claimed: a second cycle; a held wind older than one orbit; any profile
other than this one.

The kit is GLIDE3's (`doc/evidence/aer-8478-glide3-xplane`, AER-8478), changed
for fix-gateway#638:

- **A descending 360 deg orbit**, engine out, after the 45 s straight glide
  and before the turn toward KSMX. It ends when the heading has turned
  360 deg and at least 2,000 ft is lost (Bill's note on fix-gateway#638:
  wind changes more with height than with time).
- **A wind that changes with height.** X-Plane's 13 region layers get 120 true
  at 15 kt at and above 8,000 ft, 180 true at 25 kt at and below 3,000 ft, and a
  linear blend between, at each layer's own height. GLIDE3 set the same wind at
  every height, so a held wind could not go wrong there.
- **The ring and the turn.** The flight logs `WINDHELD` and `GLDSTAT` twice a
  second, so the record shows whether the ring stayed valid through the orbit
  and the turn toward the field, and whether it was marked held (`0x80`).
  GLIDE3 lost the ring for 33.1 s in an 82 deg turn.
- **The held wind against the live one.** `analyze.py` replays the march at
  the first row after the roll-out with the live wind back. It runs once with
  the held wind and once with the live wind, from the same position and
  height, and reports how far apart the two rings are.
  It lists the difference radial by radial and flags any radial where the
  held-wind reach exceeds the live-wind reach by more than arrival height x
  glide ratio (1,000 ft x 6.0, 0.99 nm): Safety's line on AER-8701 for sending
  a height-lost limit to Bill.
- **The post-ARRIVAL climb.** `sim/autopilot/alt_vs` toggles VS, so the kit
  sends it only when `vvi_status` says VS is not engaged, and checks that VS
  came on. GLIDE3's run 3 sent it again with VS engaged and descended into the
  500 ft floor. The climb is +500 fpm, not +700, because +700 once aborted an
  SR22 on low airspeed.
- **The glide ratio** on the private gateway is 6.0:1, the ratio GLIDE3
  measured X-Plane's SR22 flying (5.99:1). The POH's 8.8:1 is not used.
- **Its own directory and ports** (`~/bench-scratch/aer8693`, netfix 3594, UDP
  49044-49046), so it cannot collide with GLIDE3's kit or another session.

## Dry runs before the flight (kit checks only)

On 2026-12-22 the kit ran twice on the Beelink against `kit/fake_xplane.py`,
with the branch's own compute and glide on the private gateway. The fake
models VS toggling, `vvi_status` and the wind layers. Neither run is evidence
about X-Plane, but both exercise the real plugin code:

- `--fast 2`: the ring stayed valid from the cut through a 360 deg orbit that
  lost 4,666 ft, and `0x80` was set while the wind was held. The guard took
  power back before ARRIVAL, and VS was not toggled off ("VS already engaged:
  alt_vs not sent").
- `--fast 1.2`: the whole cycle ran, with the cut, a 360 deg orbit that lost
  2,802 ft, the roll-out, the settle, the turn toward KSMX, ARRIVAL and power.
  The climb held 100 KIAS with VS engaged.
  - The ring was never absent after the cut.
  - The bus held 14.9 kt from 110 mag through the orbit. The live wind after
    the settle was 18.6 kt from 152.
  - The replayed rings differed by up to 0.42 nm (18 %).
  - One row had `0x80` set with `WINDHELD` already false (0.5 s, within
    glide's 1 s tick). No row had `0x80` on a bad wind that was not held.

## To run it (inside the 23:00-06:00 Central window, live in the agent container)

```sh
git archive <rev> src > fgw-br.tar; git rev-parse --short <rev> > REV-br
tar -cf - glide_fly.py fake_xplane.py prep.sh session.sh analyze.py figure.py config fgw-br.tar REV-br | \
  ssh pyefis@10.110.10.241 'mkdir -p ~/bench-scratch/aer8693 && cd ~/bench-scratch/aer8693 && tar -xf - && sh prep.sh 10.110.10.167 49000'
cd kit && KEY=<beelink key> sh orchestrate.sh run1   # submit, hold, start the kit, release, follow, analyse, fetch
python3 figure.py run1 0                              # in the container: the Beelink has no matplotlib
```

Dry run on the Beelink, from the session directory after `prep.sh 127.0.0.1 49100`:
`python3 fake_xplane.py --port 49100 --fast 1.2 &` then `sh session.sh start --dry`;
`sh session.sh stop` and stop the fake by its pid.
