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

## Bench run (2026-12-26, Beelink, live X-Plane): run 4 passes

![run 4, the glass at 10:39:46 UTC, 33 s after X-Plane took MAGVAR from the magnetic model: TRK 319 MAG on the map](https://raw.githubusercontent.com/billmallard/fix-gateway/011205c4f1edbcb7c2b15688c158f4b7cb9b4962/doc/evidence/aer-8931-wold1-bench/run4/C_live.png)

Every session flown in this window errored at about 90 s (`XPlaneError: autopilot did not couple`, 86-95 s). That includes AER-8982's session and all three of mine, so the cause is the bench, not this change. Those 90 s are still live X-Plane, and run 4 measures inside them.

**Run 4, session 57f350624950** (`session.sh live-now 57f350624950`, output in `run4/`):
- fixgw pid 2747252 started at 10:38:30 on bench dev `f82b6a8b`, which contains WOLD1 (`7998420b`). It started as the session did, so X-Plane fed a running gateway.
- At 10:39:13 the journal logs `FIX key MAGVAR has a second writer: xplane now writes it, compute already did`. That is the session-start handover that left MAGVAR, and TRACKM with it, old all run before MAGV1.
- LAT went fresh at 10:39:18 and was still `00000` at 10:39:46. Every probe below ran inside that span.

| probe | result |
|---|---|
| scan of all 6,121 keys, twice (10:39:29, 10:39:44) | 80 live; 3 live and flagged: DALT (old), ADF1RB (bad), ADF1BRG (bad). Each flag is its own live writer's (below) |
| handover MAGVAR: Net-FIX writes it at -11.852, sets old, X-Plane keeps writing | old in 1/20 samples: the first only, then X-Plane's write cleared it. 20 distinct values in 4 s |
| flag-only AOA: Net-FIX sets fail on a key only X-Plane writes | fail held in 20/20 samples while AOA took 20 distinct values; read clean after put-back |

The three flagged keys are each flagged by their own live writer:
- DALT reads old because OAT is old. Nothing on the bench writes OAT, so compute writes DALT old from a stale input. This is the AER-4450 case working as designed.
- ADF1RB is X-Plane's own `bad` for "no station received" (`plugins/xplane/adf.py`, `ident0 == 0`). The ADF sat at 210 kHz with no station in range.
- ADF1BRG is compute's copy of HEAD + ADF1RB and carries that flag.

No key read a flag that a different writer had left behind.

**What run 4 does not show:**
- A live baseline. The pre-WOLD1 phase (`aer-8931/bench-base`) needs a staging claim, and other issues held the bench all window. The baseline is the unit tests: six of the nine new database tests, and MAGV1's test without its hand clear, fail on `09a30237`.
- A restart in the middle of a flight. fixgw restarted at the session's start, not during it.

**Runs 1-3 (not evidence):**
- Run 1 (session 560b0f752c64, 05:00Z): the kit refused to stage over AER-8978's claim, and the session errored at 92 s.
- Run 2 (119a0231fb28): the session errored before the phase began. Another run then moved the checkout and restarted fixgw during the probes.
- Run 3: the probes ran during AER-8979's held session on its staged branch, and a fixgw restart broke the first scan.
