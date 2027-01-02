# MISSHDG1: the KHKY ILS RWY 24 missed flown coupled in X-Plane

Backlog item MISSHDG1 (fix-gateway#899, board AER-9630). The definition of
done asks for "the KHKY missed flown coupled from Fly the missed to the BZM
hold with no leg activated by hand, with the log". Run `k1/` is that flight.

![k1: altitude, IAS and heading for 300 s from the decision: the climb, the right turn to 340, the heading held, the right turn onto 094 and the hold](k1/timeline.png)

## The run

Flown on the Beelink on 2027-01-02 at 06:42Z in the night window (xplane-bench
session `d4bbf27cdb61`, X-Plane 12, SR22, air start 6 nm before TAWBA at 2,700
ft on the inbound course). fix-gateway at `952a057f` (this branch), run as a
private gateway beside the bench's own (below). pyEfis `dev` for the FPL page.
The session ended `finished`, with no disconnect.

The missed as coded in cycle 2613: `CA 241.4 +1700`, `VI 340 R`, `CF BZM 094
R`, `HM BZM`. From `k1/timeline.md` and `k1/legs.jsonl`, times from the
decision at the MAP's suspend:

| t (s) | Event | Lateral | Alt (ft) |
|---|---|---|---|
| 0 | MAP suspend, the decision; NAV GPS on the final course's extension | GPS | 1,598 |
| 14.3 | Fly the missed (the last of 5 pilot actions: power, VS +700, VS, ALT SEL 4,000, Fly the missed) | GPS | 1,647 |
| 14.6 | the CA leg | GPS | 1,650 |
| 17.6 | the CA's altitude: `FPLPHASE` HEADING, "NAV: heading 340" | GPS | 1,686 |
| ~20-50 | the right turn, 241 to 340 (HDG target, the coded way) | GPS | |
| 162.6 | the turn onto the course starts (the engine's fly-by point) | GPS | 3,395 |
| 196.8 | "SEQ HDG 340 -> BZM": the CF, right turn through north onto 094 | GPS | 3,793 |
| 408.4 | `FPLPHASE` HOLD at BZM, entered coupled | GPS | 4,000 |

- `APLAT` GPS from the approach to the hold; no "NAV lost", no leg activated
  by hand (`actions.jsonl`).
- On the heading leg the heading held at 340.7 M once turned to it.
- From the turn onto the course to the hold, the worst cross-track was 0.50
  nm, 0.50 of full scale (`FPLXTK` over `CDISCALE` in `fix.jsonl.gz`).
- Safety and Compliance's measures (AER-9651): the first steady track (2 deg
  for 3 s) 42 s into the heading leg, the first settled one (10 s halves
  within 5 deg) 44 s in, the largest 3 s track spread once settled 1.2 deg.
  The 120 s backstop was never near.

Against Bill's flight on `dev` (2026-12-31): the engine stopped at the heading
leg as VECTORS, NAV dropped, and GPS was coupled again about 4.5 min after the
climb began, with the legs activated by hand.

Not this item's, seen here: at full power and 700-1,000 fpm the SR22
accelerates to 165-178 kt in the missed (GOMISS1's hazard GM-14; GOMISS7 and
IAS mode address it).

## How it is flown

GOMISS3's kit (`../gomiss3/`) with its approach table widened to KHKY
(`misshdg1_flight.py`, mode `k1`; `profile_khky.yaml`). The bench gateway was
held that night by another issue's staged pyEfis (bench-deploy refused, as it
should), so the flight ran on a private gateway of this tree beside it,
VORNAV1's pattern:

- `gateway.sh`: a private fixgw (netfix 3491, xplane on UDP 49032, guidance,
  xplane_inner, compute and the flightplan plugin), the bench gateway
  untouched.
- `orchestrate_private.sh`: the session (data_out 49032, listed in the
  flythrough list), the bench lock for the flight, the gateway, then the
  flight 30 s later.
- `misshdg1_flight.py`: the FPL page loads the approach on the private bus and
  goes Direct-To the FAF's own slot; the flight writes `GPSSRC` 0, as a
  pyEfis HSI would; at the MAP's suspend it makes the five presses; then
  nothing until 60 s into the hold.
- `analyze.py`: GOMISS3's timeline and suspend summary, plus the heading-leg
  summary above.

Two attempts before `k1` failed in the kit, not the branch, and are not kept:
the page connected while the private gateway was starting and was dropped
(fixed by the 30 s wait), then NAV was refused "no GPS guidance" because
nothing wrote `GPSSRC` on a private bus, and the Direct-To took the first of
three TAWBA slots so the engine flew the procedure turn (both fixed in the
flight script).

`orchestrate.sh` and `bench_hold.sh` fly the same on the bench's own gateway
when the branch can be staged.

## Regenerate

```sh
# from the agent container, in the night window, with XPBENCH_TOKEN
KEY=<beelink key> PYEFIS=<pyEfis checkout> sh push.sh        # pyEfis src and this kit
KEY=<beelink key> sh push_private.sh                          # this tree
KEY=<beelink key> OUTD=$PWD/k1 sh orchestrate_private.sh k1
python analyze.py k1
```
