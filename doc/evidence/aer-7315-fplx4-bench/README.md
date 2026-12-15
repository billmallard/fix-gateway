# FPLX4 bench evidence: the X-Plane crossfill against a live sim (AER-7315)

Brief FPLX1 (`makerplane/briefs/xplane_fpl_sync.md`) section 8.2 lists five bench
checks. Each has a passing run here, against X-Plane 12.4.4's default SR22 G1000,
with the in-sim plugin xplane-fpl-bridge 0.1.1 on the sim host and fix-gateway on
the Beelink. Code under test: fix-gateway #398 (`9f0a441` on dev), except the
`leg_E` and `leg_F` sessions (below).

## How it was run

- **Sim-bench sessions**, unattended, all with `profile.yaml`: SR22 from 4 nm before
  RZS at 7,000 ft, KSBA RZS GVO V27, ending at GVO. The sim-bench driver loads its
  own copy of the route into the G1000, couples the autopilot to GPS and flies.
- **`xf_night.py`** ran on the Beelink beside each night's sessions. It turns the
  crossfill on only inside these sessions, commits the test routes, logs the bus,
  and restores the config and the engine's saved route afterwards. It commits
  routes with pyEfis's own `FixBridge.publish` and airway graph (`nfxdb.py` adapts
  netfix to it): the bus sees what the FPL page writes, but no one tapped the page.
- **Routes:** `R1` is KSBA RZS GVO V27 (GOLET ... AVOLS) KSMX, the driver's own route.
  `R1U` adds a user waypoint XFT1 after AVOLS. `R2` adds BLOSS too, a fix in X-Plane's
  default 2406 data that its 2611 Custom Data lacks (FPLX2 `t8`). `R3` is `R1U` with
  an FC leg, which the engine refuses.
- **No photo** of the G1000's flight plan page: the sim bench has no screenshot path.
  The G1000's plan is the plugin's read-back of every entry, in `raw.jsonl`.

Files per night: `events.log` (the orchestrator), `checks.jsonl` (one row per
check), `raw.jsonl` (every line to and from the in-sim plugin, the adapter's
`raw_log`), `bus.csv` (2 Hz), the driver's `session_*.json` and `*_timeline.jsonl`,
and X-Plane's truth reduced to its active-entry and course changes.

Commands (the agent's container holds the sim-bench token; the Beelink runs the rest):

```sh
sh sim-session.sh submit profile.yaml AER-7315        # twice, back to back
~/pyefis-venv/bin/python xf_night.py --sid-a A --sid-b B --dir .            # night 1
~/pyefis-venv/bin/python xf_night.py --night2 --sid-a C --sid-b D --dir .   # night 2
~/pyefis-venv/bin/python xf_night.py --session-e --sid-a E --dir .          # leg_E, leg_F
sh sim-session.sh fetch <sid> <dir>                   # session.json, timeline, truth
```

## X-Plane's nav data in `raw.jsonl` (rebuilt 2026-12-13, AER-7986)

X-Plane's nav data on the bench is licensed (XPNavData, cycle 2611) and may not be
reproduced (`src/fixgw/sim/XPLANE_BEHAVIORS.md`, XPB-021). The plugin's read-backs in
`night1/`, `night2/`, `leg_E/` and `leg_F/` carried its fix positions and elevations, so those logs were rebuilt with
`tests/plugins/xplane/data/fplx3_faa_rebuild.py` (method in the README beside it):
every line, message, entry type, ident and order is X-Plane's, and every position and
elevation it read back is the FAA's, from the FAA CIFP (`FAACIFP18`, cycle 2611, public
domain). Lines the gateway sent are unchanged.

Against the recording, positions moved by at most 1.1e-5 deg (under 0.001 nm) and
KSBA's elevation from 13 to 14 ft. No finding here rests on those values: the checks
read entry types, idents, order, active entries and the courses in X-Plane's truth log.


## The five checks

| Check | Session | Result | What shows it |
|---|---|---|---|
| 1 positive | A `ae1a49223838` | PASS | A commit in flight (`R1U`) was in X-Plane 4.3 s later: the read-back has all 15 entries in order, XFT1 as a lat/lon entry (2048). `XFSTAT` 1. The text sent is in `night1/checks.jsonl` |
| 1, autopilot in NAV | A | PASS | X-Plane sequenced RZS and then GVO (`session_a_truth_waypoints.jsonl`). Its active entry went to GVO at 05:40:18.486 and our engine's `WPNAME` at 05:40:18.375 (`bus.csv`) |
| 2 missing fix | C `78702fdf71f6` | PASS | `R2` read back BLOSS as 2048 with our ident. Rolled back: the `rolled_back` entries equal the plan before. `XFSTAT` 4, `XFMSG` `XP NO FIX BLOSS`, `FPLLDSEQ` moved (our engine flies `R2`) |
| 3 refused commit | C | PASS | `R3` refused by the engine (`FPLMSG` `UNSUPP FC XFT1`, `FPLSEQ` 79, `FPLLDSEQ` 78). No request went to the plugin; `XFMSG` unchanged |
| 4 echo | A | PASS | 302 s after the push: no request to the plugin, no new generation, no edit reported |
| 5 link, lost | A and C | PASS | X-Plane quit at the session end: `XFSTAT` read 0, flagged old, in the same second |
| 5 link, X-Plane restarted | D `810d9e291ab7` | PASS | X-Plane restarted by the service. On hello (empty plan) the bridge sent the loaded plan at once, and `XFMSG` read `XP SENT 14` |
| 5, gateway reconnect | C | PASS | Crossfill turned on in flight (a fixgw restart): `XP SENT 15` |

The fixture tests the brief lists are in #398 (`tests/plugins/xplane/test_xplane_crossfill.py`).

## What else the sessions showed

1. **A plan load in flight puts the G1000 on entry 0, the departure airport.** In C,
   after the bridge's in-flight send, X-Plane's active entry went to KSBA, behind the
   airplane. The autopilot in NAV turned back, re-sequenced KSBA about 2.5 minutes
   later and only then went on to RZS (`night2/session_c_truth_course_changes.jsonl`,
   from t=79 s). In A it went back to entry 1 within 0.1 s by itself, for no reason
   these logs show. This is the active leg, FPLX5's subject.
2. **Putting it back is not as simple as the plugin's `set_dest` or `direct_to`.**
   `leg_E` and `leg_F` flew a candidate fix (branch `aer-7315/fplx4-keep-leg`, not
   merged) that re-selected the entry X-Plane had been flying to: `set_dest` in E,
   `direct_to` in F. Toward RZS (entry 1) it held. Toward GVO (entry 2), X-Plane
   reported GVO active but flew the course of the next leg, GVO to GOLET (131 deg),
   from 13 nm off. The driver aborted both sessions: "flying away from GVO for 60 s
   while coupled" (`leg_*/truth_course_changes.jsonl`). With neither command proven,
   the fix was dropped, and an in-flight send costs the detour in finding 1 until
   FPLX5. The plugin's own rollback restores the active entry with `set_dest`, so it
   may carry the same problem in flight.
3. **The bench driver and the bridge can race at X-Plane's start.** In B
   (`d7a8185170f5`) the reconnect push and the driver's own plan load landed in the
   same second. The 4 s read-back saw the driver's plan, which has no XFT1, so the
   bridge correctly rolled back. That restored the empty plan from before the push,
   the driver read an empty plan, and its session ended in error. Night 2 avoided
   this: crossfill came on only after the driver had coupled (C), and D's loaded plan
   matched the driver's route. A load by anything else during the bridge's settle
   time is discarded by the rollback; the plugin cannot tell it apart today.
4. **D's driver then failed to couple its autopilot** ("autopilot did not couple").
   D's plugin messages match A's step for step (a push at hello, a read-back of 14
   entries, then the active entry 0 to 1), and A coupled normally, as did C, which had
   no push at start. That is one failure in two sessions with a startup push, against
   none in the one without: the cause is not established.
