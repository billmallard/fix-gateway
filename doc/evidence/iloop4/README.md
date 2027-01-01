# ILOOP4: the lateral steps on ArduPlane and on our own core, in one session (kit)

Backlog item ILOOP4 (fix-gateway#760, board AER-9634). The definition of done asks for one X-Plane
session against ArduPlane: section 11's three turns (steady bank within 0.7 deg, no overshoot),
ROLLIN1's bank-trace tests, and a NAV fly-by turn, then Bill flies it. This directory holds the
kit for that session. **It has not flown yet.** Until ILBOUND1 the guidance computer refused AP
on the box (below), so the core side could not be engaged; since ILBOUND1 it can.

## The kit

| File | What it is |
|---|---|
| `orchestrate.sh` | Runs in the agent container. Switches the standing service to `ours` (no outer lock), submits the session (`any_time`, data output to the clutch relay on 49001, the id in `~/sitlbench/flythrough`), starts the core side, holds the bench lock from READY to DONE, releases, follows, and tears down: the box and gateway stopped, the service back to its mode, the bench's flight plan put back |
| `iloop4_flight.py` | The flight, on the Beelink. Side A, ArduPlane: the bench's own gateway (netfix 3490). Side B, our core: the private gateway (netfix 3492) and the box. The same steps on each: engage (the yoke held 10 s, then AP in the same pass; ALT), `HDG` +60, -90 and +90, a reversal, LVL from a turn, NAV through a 60 deg fly-by on a plan written round the airplane, ALT 20 s. Side A's DISC hands over to side B's yoke hold |
| `gateway.sh` | The core side's private gateway: ILOOP2's core side with the flight plan engine on, reading X-Plane by RREF only (the DATA output goes to the relay) |
| `box.sh` | The box on ILOOP3's t3 gains (`../iloop3/t3/tune.json.gz`) |
| `bench_plan.sh` | Saves the bench gateway's flight plan before the flight and puts it back after it (stop fixgw, the file back, start fixgw, under the bench lock): side A's NAV writes a plan into the bench engine, which persists it |
| `analyze.py` | The table: the three turns against section 11 (ILOOP2's measures), the roll rate of each turn, the reversal and the NAV turn against ROLLIN1's 5 deg/s, LVL's full rate, and the fly-by's cross-track |
| `standin_xp.py` | ILOOP3's stand-in X-Plane with a position that moves, for rehearsing side B |
| `profile.yaml`, `push.sh` | ILOOP2's air start (6 nm before RZS at 8,000 ft), and the tree's copy to the Beelink |

The turns are scored against the command each side flies: `ILRCMD` for our core (the guidance
computer's bank), `ILROLL` for ArduPlane (its `nav_roll`: at the target level it is sent a target
and a bank limit, not a bank). The throttle is held at 0.60 for both sides unless the axis reads
0.55 to 0.62 at GO (0.75 took SITL's ALT into the overspeed guard in a turn, AER-9061).

## What the rehearsals found

Side B alone (`--sides B --no-service`), against `standin_xp.py` in the agent sandbox, on this tree:

- **r1:** `AP refused: servo controller has no limits of its own`. Since ILMON1 (#843) an
  attitude-level provider must declare `BOUNDS` and `LIMITS` on `ILMON`, and the box declares
  only `SIM` (`fixgw/ilbox/host.py`, `MON_WORDS`), because 9.11 item 1's bounds and item 2's
  per-target bank clip are owed to it (ILBOUND1). The rule holds at every tier: the exemption is
  an in-process inner loop's `SIMULATOR`, which a box across netfix cannot show.
- **r2,** on a scratch copy with the box patched to declare `BOUNDS` and `LIMITS` (a rehearsal
  only, not in this tree): `AP refused: servo controller has no attitude sensor of its own`. The
  contract also asks for `OWNATT`.
- **r3,** with `OWNATT` patched in too: every step flew to `FINISHED` (`r3_standin/`: the table,
  the step records and the flight log; r1's and r2's logs beside them). On the stand-in, whose roll
  is the SR22 surface model's and whose heading is the stand-in's own, not X-Plane's: the turns
  held the bank within 0.31 deg of `ILRCMD` with no overshoot; the bank moved at 5.4 to 5.6 deg/s
  at most (under ROLLIN1's 6.0); the reversal came back through level at 5.4; LVL from 25 deg
  levelled in 2.3 s at up to 14.9 deg/s; NAV flew the fly-by within 0.155 nm at 151 KIAS. The
  first turn's steady bank reads `n/a`: its command never sat at its most for 5 s. This shows the
  kit runs end to end. It is no evidence about X-Plane's SR22.

So the session waited on ILBOUND1, and on a ruling on `OWNATT` for a simulator's box. Bill ruled
on 2027-01-01 (AER-9634): ILBOUND1 first, with `OWNATT` declared on the bench. Since ILBOUND1 the
box declares `BOUNDS,LIMITS,OWNATT,SIM`, and no patch is needed.

## Run it, once the box is accepted

```sh
cd doc/evidence/iloop4
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh l1          # XPBENCH_TOKEN in the environment
python3 analyze.py l1 > l1/table.md
# the rehearsal, in the agent sandbox (CC for the core; the box as patched, if it must be):
PYTHONPATH=<tree>:<tree>/src python3 standin_xp.py 49100 150 &
XP=127.0.0.1 XP_PORT=49100 PY=python3 sh gateway.sh <tree> <home>
XP=127.0.0.1 XP_PORT=49100 PY=python3 sh box.sh <tree> <home>
python3 iloop4_flight.py --out <dir> --src <tree>/src --sides B --no-service --xp 127.0.0.1 --xp-port 49100
```
