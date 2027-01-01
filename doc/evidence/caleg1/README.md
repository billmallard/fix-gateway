# CALEG1: a missed approach's climb leg, flown coupled, turns to the next fix by itself

Backlog item CALEG1 (fix-gateway#849), board AER-9380. The engine now counts a CA, an FA past its fix and an
HA hold as reached 20 ft short of the coded altitude (`ALT_TERM_BAND_FT`, `src/fixgw/plugins/flightplan/engine.py`).
This directory is the X-Plane half of the done-when: "a missed approach with a climb leg, flown with the coded
altitude selected, turns to the next fix by itself."

## Result

**c3 passes.** X-Plane's SR22, NAV coupled on the KSVH RNAV (GPS) RWY 10 missed approach, `ALTSEL` the CA's
altitude, climbing in VS at 700 fpm:

| Check | c3 (2026-12-29 17:18Z) |
|---|---|
| NAV coupled on the CA (`APLAT` GPS) | 22.9 s after GO, 0.02 nm off the course |
| The CA ends, `SEQ ALT -> SANFI` | at bus `ALT` 4,921.6 ft, 18.4 ft short of +4,940, climbing 460 fpm, still in VS |
| It turns to SANFI by itself, the coded way (left) | 60 deg of track left 27.7 s after the CA ended, at up to 21.3 deg of bank. A minute after, the track (351.2 true) was 0.2 deg off the bearing to SANFI |
| No disconnect or autopilot message the script did not ask for | none: no `APMSG`, the only disconnect is the script's DISC |

`c3/summary.json` holds the same, written by `analyze.py` from `c3/fix.jsonl` (the bus at 5 Hz).

**What this flight does not show.** In both flights the guidance computer's capture reached the coded altitude anyway, 3.3 s (c2)
and 3.8 s (c3) after the CA ended. So on `dev` this CA would also have ended, a few seconds later. X-Plane did
not reproduce the airplane that levels short and never ends the leg. That case is shown by the engine tests
(`tests/plugins/flightplan/test_engine.py`, which fail on `dev`) and by `plan.py --check` below.

**The altitude was not one the panel can select.** `ALTSEL` 4,940 was written over netfix. pyEfis steps
`ALTSEL` in 100 ft, so a pilot would dial 4,900 or 5,000. At 4,900 the airplane levels 40 ft short, outside
the band, and the CA still never ends, with no message. Safety and Compliance drafted that as CALEG2
(needs-Bill) on review AER-9395. The case is not flown here.

**The altitudes are shifted.** The procedure's CA ends at +1,440, about 500 ft above the field. That is too
low for an X-Plane air start: the hand-over noses the SR22 over 12-15 deg (`../vslim1/README.md`). So
`plan.py` raises every coded altitude 3,500 ft (CA +4,940, SANFI +6,900). The lateral legs are the
procedure's own, from the bench engine's KSVH plan (`../attexit1/ksvh_r10_aldoh_2612.json`, cycle 2612).

## The runs

| Run | What happened |
|---|---|
| c1 | Cancelled at the hold, before the flight. Another run's flight hold had the bench lock for more than the 300 s the kit waited (AER-9376, GOMISS1). Its hold restarts the bench fixgw before it lets go, so the wait is now 900 s |
| c2 | NAV was refused, `NAV refused: no GPS guidance`, so the airplane flew ROL straight ahead. The CA ended at 4,921.9 ft (18.1 ft short, 456 fpm). This gateway has no state_persist, so `GPSSRC` was never written, and compute's GPS select never routed `FPLCRS`/`FPLXTK` to `GPSCRS`/`XTRACK`. Reproduced against a local gateway, where a write of `GPSSRC 0` routed it at once. The flight now writes it at preflight, as the bench's state_persist restores it |
| c3 | The pass above. Its `steps.jsonl` says FAIL: the script waited for `APLAT` NAV, but NAV on the GPS reads `GPS`. Fixed in the script; `analyze.py` judges from the bus record |

## The kit

- `plan.py` writes the engine's state file: the plan active on the missed approach's CA (slot 5), as the
  engine holds it after RESUME at the MAP. `plan.py --check TREE/src [SHORT]` restores it into that tree's
  engine and flies the CA into a capture that levels SHORT ft below. On this branch at 15 ft short the CA
  ends at 4,920 ft and the plan goes to SANFI; on `dev` it never ends.
- `gateway.sh`: `../vslim1/gateway.sh` with the flight plan engine on and this plan as its state file. A
  private fixgw on the Beelink beside the bench's own (netfix 3491, UDP 49032).
- `caleg1_flight.py`: `GPSSRC` 0; the yoke held 10 s; AP (ROL, VS at the current rate); `ALTSEL` the CA's
  altitude, `VSSEL` +700 and NAV; flown until the CA ends and the track has turned 60 deg toward SANFI;
  DISC. The throttle is written once a second by DREF, as in `../vslim1/` (0.9 in the climb, 0.62
  after); X-Plane's `throttle_ratio_all` read 0.46 at the end of c3, so the hardware axis may have
  overridden it. The climb held regardless: bus VS 701-715 fpm from 40 to 100 s, against 700 selected.
- `orchestrate.sh`: one xplane-bench external-controller session on the autopilot epic's any-time pass
  (pyEfis#651), holding the bench lock from the hold to DONE.
- `analyze.py RUN`: the checks above, from `RUN/fix.jsonl`.

```sh
KEY=<beelink key> sh doc/evidence/caleg1/push.sh
KEY=<beelink key> sh doc/evidence/caleg1/orchestrate.sh c3      # needs XPBENCH_TOKEN
python3 doc/evidence/caleg1/analyze.py doc/evidence/caleg1/c3
python3 doc/evidence/caleg1/plan.py --check src 15
```
