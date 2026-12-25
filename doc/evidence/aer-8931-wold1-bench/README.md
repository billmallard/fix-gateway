# WOLD1 bench evidence (AER-8931, fix-gateway#592)

This folder holds the kit for the definition-of-done bench check: on X-Plane (Beelink), after a fixgw restart, no key reads old, bad or fail while its live writer is fresh. It also runs a live A-B of the database rule itself, with X-Plane as the second writer.

## The kit

- `probe.py` (stdlib, Net-FIX only):
  - `scan <label>` reads every key twice, 5 s apart. A key is *live* when its value changed between the reads and *flagged* when the second read has old, bad or fail. A live, flagged key is the case the definition of done rules out, unless its own live writer set the flag.
  - `handover <label> MAGVAR` makes Net-FIX a value writer of MAGVAR (one data sentence at the current value), then sets old (`@f`). It then samples MAGVAR for 4 s while X-Plane keeps writing it. On dev the old flag survives X-Plane's bare writes. Under WOLD1, X-Plane's first write clears it. Old goes back to 0 at the end.
  - `flagonly <label> AOA` sets fail on a key Net-FIX never wrote and samples it for 4 s (ruling precision 3: the flag holds). Fail goes back to 0 at the end.
- `session.sh start|stop|dry` is run by `sim_follow.py` on the Beelink:
  - phase A is the baseline. It stages dev from before WOLD1 (`aer-8931/bench-base`, `09a30237`) with `bench-deploy.sh --ref`, which restarts fixgw;
  - phase B restores fix-gateway to the bench's dev, which has WOLD1 since #708 merged (`7998420b`). It runs a routine deploy first if dev lacks it, then restarts fixgw;
  - (#708 merged before the session flew, so the kit was re-pointed on 2026-12-25. Before that, phase A was the bench's dev and phase B the PR branch.)
  - each phase waits 90 s, then runs scan, the handover probe, the flag-only probe and a second scan. It also grabs a frame and records the running fixgw's second-writer journal lines;
  - `stop` restores fix-gateway only if this kit staged it.

Queued with maos-workspace `sim-session.sh submit fp8-ksmx-rnav30-missed AER-8931`. Armed on the Beelink as `sim_follow.py --sid <id> --dir . --on-start "sh session.sh start" --on-end "sh session.sh stop"`.

## Local dry run (2026-12-25, sandbox, no X-Plane)

Two private gateways ran from this branch (netfix 3593) and from dev `09a30237` (netfix 3594). Each had netfix, compute and demo, with demo as the live writer. The records are in `dry-local.jsonl`.

| probe | branch | dev |
|---|---|---|
| handover MAGVAR: old samples / 20 | 1 (cleared by demo's next write) | 20 (stuck) |
| flagonly TRACK: fail samples / 20 | 20 (holds) | 20 (holds) |
| scan: live and flagged | GPSBRGT GPSBRG ADF1BRG | the same three |

Limits of the dry run: demo stops itself as soon as another plugin writes MAGVAR (`demo: stopped: MAGVAR (netfix) also written by another plugin`), so only one more demo write followed the probe. TRACK was not live during the flag-only probe either. X-Plane has no such policy, so the bench run is the real test. The three live, flagged bearings are the same on both sides. Each one's live writer flags it itself, for no station in demo.

## Bench run

Pending: the session is queued for the 2026-12-26 window. Results go here.
