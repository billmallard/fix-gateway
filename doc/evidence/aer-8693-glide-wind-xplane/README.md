# GLIDE-WIND on X-Plane: the glide ring through a turn on the held wind (AER-8693)

**Kit only, not flown yet.** The results of the X-Plane re-fly are added here
by a later PR, with the run's data and figure. Until then nothing in this
directory is evidence about X-Plane.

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

## Dry runs (kit checks only)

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
