# ILOOP4: the lateral steps on ArduPlane and on our own core, in one session

Backlog item ILOOP4 (fix-gateway#760, board AER-9634). The definition of done asks for one X-Plane
session against ArduPlane: section 11's three turns (steady bank within 0.7 deg, no overshoot),
ROLLIN1's bank-trace tests, and a NAV fly-by turn, then Bill flies it. Session `l4`
(`9b23fdae095b`, 2027-01-01 23:58Z, tree 27a4db59 on dev 1cbb1795) flew every step on both sides.

![Session l4: each side's bank (X-Plane) against the command it flies, from the first turn](https://raw.githubusercontent.com/billmallard/fix-gateway/08b2f09ee2401bc725a48aa05393baf42f37bf1a/doc/evidence/iloop4/l4/bank.png)

## Results: l4 (`l4/table.md`, from `analyze.py`; the figure from `plot.py`)

| Step | Yardstick | ArduPlane SITL (`ours`) | our core (the box) |
|---|---|---|---|
| `HDG` +60 | 0.7 deg, no overshoot, 50 ft | command held under 5 s, so no steady bank to judge; 0 past the bug; 8 ft | **bank 0.97 deg past the command** (19.5 on 18.6); 0 past; 2 ft |
| `HDG` -90 | as above | within 0.06 deg; 0 past; 5 ft | within 0.29 deg; 0 past; 1 ft |
| `HDG` +90 | as above | within 0.12 deg; 0 past; 7 ft | within 0.59 deg; 0 past; 1 ft |
| roll rate in the three turns | 6.0 deg/s at most | 5.0 to 5.2 deg/s; roll-in 3.9 to 4.5 s | 5.1 to 5.2 deg/s; roll-in 3.5 to 3.6 s |
| reversal, bug 60 deg the other way | through level, 6.0 deg/s at most | 5.8 deg/s; through level | 5.2 deg/s; through level |
| LVL from a turn | faster than 10 deg/s | 17.3 deg/s, level in 1.0 s | 12.2 deg/s, level in 2.0 s |
| NAV, 60 deg right fly-by | never lost | leg in 0.003 nm; through the fly-by 0.034 nm; bank 18.4 | leg in 0.009 nm; through the fly-by 0.041 nm; bank 19.0 |

- **Our core met the yardstick in two of the three turns, and the miss was mostly an engage
  defect** (AERO on AER-9678). It held the bank past its command in every turn, in both
  directions: 0.97 deg in the first turn, 0.29 and 0.59 in the next two, 0.5 in the reversal,
  with no overshoot.
  - **About 60% of the first turn's miss was the engage seed.** The box seeded its trim
    integrators from X-Plane's servo ratios, which read 0 while the kit's yoke held the trim
    aileron (-0.027). After the hand let go, the P term carried the difference as a standing
    right-wing-low error: 0.87 deg predicted, 0.83 measured 3 s after the engage, decaying at the
    roll trim's 50 s. It added to the right turns and took from the left, which is why +60 was
    worst and -90 best. Fixed after the session: the seed is the surface as flown, servo plus yoke,
    with the yoke held at the engage taken off the servo until the hand lets go
    (`test_engaged_while_the_yoke_holds_the_trim_the_core_takes_it_over`, 1.12 deg off before,
    inside 0.2 after; `..._pitch_trim_nothing_jumps`).
  - **The rest is a real, symmetric overbank of 0.36 to 0.50 deg**, inside the 0.7. About 0.23 deg
    is X-Plane's SR22 holding 0.007 of top aileron in an 18.5 deg bank. The remaining 0.11 to 0.19
    is the roll-in charging the integrator, with `k_p` 0 and the bank lagging the 5 deg/s ramp
    by about 2 deg. AERO holds neither: no change to `k_pi` and no turn feed-forward.
  - This session did not re-fly with a longer settle, nor after the fix; Bill's flight flies the
    fixed engage.
- **Both sides roll at the guidance computer's 5 deg/s** (ROLLIN1), LVL at the full rate, and fly
  the fly-by within 0.04 nm, never losing NAV.
- ArduPlane's `APMSG` carried "VS mistrack: -687 fpm diverging from -1800" at the air start, and
  "NAV lost: past the last waypoint" after its plan's last leg. Neither was in a judged step.
- The throttle axis read 0.50 at GO and was held at 0.60 for both sides (about 108 KIAS).
- The box's bounds log "command clipped: roll rate" about every cycle in a roll. Its 50 Hz cycle
  meets the guidance computer's 10 Hz command steps (0.5 deg each at 5 deg/s), and `Bounds`' 10
  deg/s slew holds each step to 0.2 deg for one cycle. The bank command is unaffected, but the log
  says a clip each time: a note for ILRATE2's pass over `Bounds`.

## The runs

| Run | Session | Result |
|---|---|---|
| `l1` | `c24a4e7e8c6e` | xplane-bench's own setup timed out talking to X-Plane (a cold start); never held |
| `l2/` | `590c30e3eee1` | ArduPlane `FINISHED`. At the hand-over the yoke let go 2 s before the box had the servo entry; the out-of-trim SR22 pitched to -6.7 deg and -1,600 fpm, and the core let go "Air data lost" in the recovery. The kit now hands over with no gap (27a4db59) |
| `l3/` | `aca77ac5f572` | ArduPlane `FINISHED`; the hand-over clean. 33 s into the first turn X-Plane stalled 2.6 s of wall time (0.7 s of its own; a gap in every socket, `truth.jsonl.gz`), the box let go on its 1 s link loss as designed, and the guidance computer disconnected "X-Plane link lost" |
| `l4/` | `9b23fdae095b` | **Both sides `FINISHED`** |

After `l4` the bench lock was held by another run, so the kit's restore of the bench's flight plan
timed out; a restore queued on the Beelink puts it back when the lock frees (AER-9634).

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
