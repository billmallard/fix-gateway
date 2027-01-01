# ATTLAW2: LVL from 45 deg of bank, nose low, flown on X-Plane

Backlog item ATTLAW2 (AER-9183). The guidance computer took over the flight-path law's protections
from the inner loop (`doc/flight_guidance.md` 3.6.4, "As built"). Among them is the recovery's
unload-roll-pull order: no load factor over 1 g while the bank is over 30 deg. This is the item's
sim-bench flight of the LVL case on the SR22, with `dev` flown the same way for the A-B.

![LVL from 44 deg of bank: dev pulls 1.65 g through the roll-out and climbs to +430 fpm; this branch commands the nose down while banked](lvl45_dev_vs_branch.png)

## Setup

ATTKEYS1's kit (`../attkeys1/`): a private gateway of the tree under test on the Beelink, beside the
bench's own fixgw (`xplane`, `guidance`, `xplane_inner`, `compute`; netfix on 127.0.0.1:3491, the
`xplane` plugin on UDP 49032), and the bench lock held for the flight. X-Plane 12, Cirrus SR22, ATTX1's
`profile.yaml` (the air start 6 nm before RZS at 8,000 ft), the hardware throttle axis. Each flight was
one xplane-bench external-controller session with the autopilot epic's any-time pass, on 2026-12-27
around 23:00Z.

`attlaw2_flight.py` runs these steps:

1. LVL from the release, as ATTX1's first step, then DISC.
2. The SR22 rolled to 45 deg by the script on the yoke (`override_joystick`, X-Plane's servos off),
   the elevator left where it was. The nose drops as in a spiral's entry, until the bank reads 44 deg,
   the pitch -3 deg or less and the descent 1,000 fpm.
3. The yoke let go and LVL pressed in the same pass.

Truth is the script's own RREF socket at 20 Hz, with X-Plane's `g_nrml`; the bus is logged at 5 Hz.

| Run | Session | Gateway tree | What it is |
|---|---|---|---|
| `d1/` | `dev` A-B, 22:57Z | `0f49308c` (this branch's base) | ATTLAW1's law, no protections |
| `b1/` | 22:47Z | `6134b511` | this branch before the two fixes of `43a94f85` |
| `b2/` | 23:01Z | `43a94f85` | this branch as pushed: the flight that counts |
| `b3/` | 23:24Z | `f86e3034`, not kept | an experiment: the unload's path wanted moved as the airplane's path moves at 1 g, not the path flown. Not on the branch |

All four `FINISHED`, with nothing on `APMSG` or `ILMSG`.

## Results (`table.md`, from `compare.py`)

| | dev (`d1`) | this branch (`b2`) |
|---|---|---|
| from | bank 44.3, pitch -5.0, -1,397 fpm, 146 KIAS, 1.04 g | bank 44.3, pitch -5.1, -1,429 fpm, 142 KIAS, 1.05 g |
| most g while banked past 30 deg | **1.64** | **1.29** |
| g over the first 30 s, least / most | 0.93 / 1.65 | 0.99 / 1.29 |
| height lost | 54 ft | 140 ft |
| level (geometric VS under 150 fpm, bank under 3 deg) | 2.7 s | 9.4 s |
| highest VS after the press | **+431 fpm** | +2 fpm |

- **dev pulls through the roll-out.** It commands +4.6 deg at the press, and its 0.25 g arrest runs
  while the wings are still at 44 deg. The SR22 loads 1.6 g between 30 and 44 deg of bank, and goes on
  to climb at +430 fpm: past ATTLAW1's own 300 fpm bound for LVL.
- **This branch does not pull while banked.** Its command falls from -5.2 to -5.9 deg until the bank
  passes 30 deg, then the pull comes in over 2 s. The SR22 levels with no climb the other way.
- **The 1 g rule is not met on X-Plane.** The branch peaks at 1.29 g 0.4 s after the press, at 43 deg
  of bank, while its command is half a degree below the pitch flown. The flown pitch holds at -5.2 deg there,
  and X-Plane's pitch servo ratio reads +0.04: X-Plane's servos, coming on at 44 deg of bank, hold the
  pitch against a command that asks for less. `b3` commanded harder, to -8.5 deg, and still peaked at
  1.27 g, for 38 ft more height lost, so that is not the law's to fix. The provider's own limits
  (ATTBOUND1, 9.11 item 2) are where a load factor is capped. ATTSIM1's fitted SR22, whose servo
  follows the command, holds 1.02 g while banked in the test of the same case.
- **The cost is height.** Unloading before the pull is the standard nose-low order. It lost 140 ft
  against `dev`'s 54 and took 9.4 s against 2.7.
- `b1` flew the code before `43a94f85`, whose 0.25 g slew switched on at once as the wings passed
  30 deg: it stepped the command +3.6 deg in one cycle. `b2`'s largest change between two 5 Hz bus
  samples is 0.56 deg, against `d1`'s 0.59.

## What was not flown

The air-data response check on X-Plane (a frozen static needs a failure injection the kit does not
make), a provider clip (X-Plane flies the command it is given), the recovery band from a steep dive,
a speed bound's 0.2 g, ALT's entry clamp, another aircraft. Each has a stand-in or ATTSIM1 test in
`tests/plugins/guidance/`.

## Files

- `attlaw2_flight.py`, `orchestrate.sh`, `push.sh`, `gateway.sh`: the kit (see their headers).
- `compare.py`: the table. `plot_lvl45.py`: the figure.
- `d1/`, `b1/`, `b2/`, `b3/`: `truth.jsonl.gz` (20 Hz, tagged with the step), `fix.jsonl.gz` (the bus,
  with `ILPCMD`), `steps.jsonl`, `flight.log`, `gateway.log`, `orch.log`, the session and its timeline.

## Regenerate

```sh
cd doc/evidence/attlaw2
python3 compare.py d1 b1 b2 b3 > table.md
python3 plot_lvl45.py d1 b2 lvl45_dev_vs_branch.png
# flights, from the agent container (it holds XPBENCH_TOKEN), with the bench free:
KEY=<beelink key> sh push.sh                      # this tree -> ~/bench-scratch/AER-9183/fgw
KEY=<beelink key> sh push.sh 0f49308c dev         # the A-B tree
KEY=<beelink key> sh orchestrate.sh b4
TREE=dev KEY=<beelink key> sh orchestrate.sh d2
```
