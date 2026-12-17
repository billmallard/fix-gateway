# FPLX5: can X-Plane's G1000 be put on a leg without a plan load? (AER-8026)

FPLX5a (`../aer-7875-fplx5a-bench/`) found that after an in-flight plan load no
call kept the G1000 on its leg toward GVO. FPLX5's `GPSSRC` = 0 follower would
make the same calls, `set_dest` and `direct_to`, on a plan X-Plane already
holds, with no load. These three sessions measure that case. They also record
what X-Plane reports, unprompted, through natural sequencing, approach
activation and the missed approach, for the `GPSSRC` = 1 follower.

**Result: 5 of 29 calls that asked for a leg change flew the leg asked for.**
The outcome depends on the call before it, so X-Plane's leg is read, never set
(Bill accepted that scope on AER-8026, 2026-12-14).

## Sessions (2026-12-14, xplane-fpl-bridge 0.1.1, SR22 G1000, route KSBA RZS GVO V27 AVOLS KSMX)

| Dir | Session | Profile | What it flew | Outcome |
|---|---|---|---|---|
| `n1/` | `221086202af2` | `n1.yaml`: 5.5 nm before RZS, on to GOLET | steps toward RZS (entry 1), then toward GVO (entry 2) | aborted by the driver, "flying away from GVO for 60 s while coupled" |
| `n2/` | `156940b3266b` | `n2.yaml`: 14 nm before GVO, on to KWANG | steps toward GVO, established; then natural sequencing at GVO and GOLET | complete |
| `n3/` | `aa4fbfe63134` | `n3.yaml`: GOLET, then KSMX RNAV 30 via GVO, the missed to HANNU | log only: the driver activated the approach and flew the missed | timeout (`max_s`, as missed-approach profiles do) |

## The steps (`n1/judged.txt`, `n2/judged.txt`)

`xf5.py` ran on the Beelink inside each session as the in-sim plugin's only
client. Per case, with X-Plane established toward entry j and no plan load:

| Step | Call | Wanted |
|---|---|---|
| `same` | `set_dest j` | entry j, leg j's course (a re-select: changes nothing) |
| `skip` | `set_dest j+1` | entry j+1, leg j+1's course (Activate Leg forward) |
| `back` | `set_dest j` | entry j, leg j's course (Activate Leg back) |
| `dto_next` | `direct_to j+1` | entry j+1, the bearing from present position |
| `dto_back` | `direct_to j` | entry j, the bearing from present position |
| `back2` | `set_dest j` | entry j, leg j's course (after a direct-to) |
| `skip#2`, `back#2` | repeated | as above |

Each step is judged 7 to 15 s after its call by `judge5.py`. It uses X-Plane's
own truth log (`truth.jsonl`, `gps_crs_mag`, `dest`), aligned to the probe's
clock on aircraft position (median error 0.00004 deg). Pass means the entry is
the one wanted and the course is within 2 deg of the wanted course. The truth
verdict agrees with the probe's live verdict on all 32 steps. `flies` names the
route leg whose course the flown course matches. A course of 72.81 is GOLET to
KWANG, leg 4, which the table does not list.

| Session | Leg-changing calls | Passed |
|---|---|---|
| n1, toward RZS | 7 (incl. the restore) | 1 |
| n1, toward GVO | 11 | 2 |
| n2, toward GVO | 11 | 2 |
| Re-selects (`same`) | 3 | 3 |

- `set_dest 2` back toward GVO passed in n2 (263.04) and flew the leg after it
  (131.45) in n1.
- After a `direct_to`, every later `set_dest` kept the direct-to course
  (n2: 257.8 against 263.1; n1: 357.2 against 22.75).
- X-Plane reported the asked-for entry on every step. Only its course shows the
  failure.

## What X-Plane reports on its own (`n2/sequencing.txt`, `n3/sequencing.txt`)

- **Natural sequencing.** At a turn, X-Plane's course is on the new leg 6.7,
  7.7, 8.7, 14.6, 23.1 and 23.9 s before its reported entry changes. About
  120 s means a new leg with the same course. n2's 23.9 s, at GVO's 132 deg
  turn, comes after the steps had left X-Plane off its leg.
- **Approach activation** (n3). The primary plan's entry stays on KSMX, the
  destination airport, through the whole approach. The approach plan's entry
  reads 0 before and after activation (a direct-to its entry 0, GVO). Only the
  GPS ident changes, KSMX to GVO.
- **The missed** (n3). The driver's direct-to HANNU moves the approach plan's
  entry from 6 to 7, like a sequence. X-Plane did not stop at the MAP.

## Files

Per session: `events.log` and `trials.jsonl` (the probe), `judged.jsonl` and
`judged.txt` (truth verdicts), `live.jsonl` (the probe's 5 Hz RREF reading),
`truth.jsonl`, `timeline.jsonl` and `session.json` (the driver's), and
`plugin.jsonl`.

`plugin.jsonl` is the probe's plugin log, cut down to what was sent (calls)
and the plugin's active entries and counts. X-Plane's read-back entries are
left out, because their positions are X-Plane's licensed nav data
(`src/fixgw/sim/XPLANE_BEHAVIORS.md`, XPB-021).

## Commands

```sh
sh sim-session.sh submit n1.yaml AER-8026          # and n2, n3; prints the session id
# on the Beelink, one follower per session (sim_follow.py, as for FPLX5a):
XF5_ARGS='--cases 1,2' python3 sim_follow.py --sid <n1> --dir n1 \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop' --deadline 2026-12-14T12:00
XF5_ARGS='--cases 2' ...                           # n2
XF5_ARGS='--cases 99 --rref-port 49077' ...        # n3, log only: no entry 99
sh sim-session.sh fetch <sid> n1                   # session.json, timeline, truth
python3 judge5.py n1                               # judged.jsonl; > judged.txt
python3 sequencing.py n2                           # > sequencing.txt
# the day-time stand-in, for a rehearsal:
python3 fake_xp.py --port 49821 --xp-port 49100 --start 1
python3 xf5.py --dir reh --xp 127.0.0.1 --xp-port 49100 --port 49821 --couple-s 2
```

`xf5.py` imports `xf5a.py` (FPLX5a's probe, copied here) for its plugin, RREF
and logging plumbing.
