# GOMISS3: NAV kept coupled through the MAP's suspend, flown in X-Plane

Backlog item GOMISS3 (fix-gateway#863, board AER-9472). GOMISS1's two "climb
leg already behind" missed approaches, m1 (KTRI RNAV (GPS) RWY 9) and t1
(KTRI RNAV (GPS) RWY 5), flown again with this branch's guidance computer:
NAV engaged on final and never pressed again. The baseline is GOMISS1's runs
of the same approaches on `dev` (pyEfis `docs/evidence/gomiss1/`, AER-9376).

## How it is flown

The kit is GOMISS1's, adapted:

- `orchestrate.sh` (in the agent container): an xplane-bench
  external-controller session, X-Plane 12, SR22, air start 6 nm before the
  FAF at 3,400 ft on the inbound course (`profile_r09.yaml` for m1,
  `profile_r05.yaml` for t1). It checks that the Beelink's
  `~/src/fix-gateway` is this branch (staged with `bench-deploy.sh --ref
  fix-gateway=<branch>`), and refuses to fly while a bench session marker
  is live.
- `bench_hold.sh` (on the Beelink): the bench lock for the whole flight; the
  bench gateway's flight plan state kept aside and put back after.
- `gomiss3_flight.py` (on the Beelink): the FPL page (pyEfis's FlightPlan
  widget, offscreen, on the live bus) loads the approach through its own
  PROC page and goes Direct-To the FAF; the flight descends in VS at 700 fpm
  to the LNAV MDA at approach power and, at the MAP's suspend, makes option
  1's presses at a pilot's pace (pyEfis `docs/going_missed_spike.md`
  section 5): power, VS rate +700, VS, ALT SEL to the missed's altitude, Fly
  the missed. LVL and NAV are not pressed, and nothing recovers if NAV does
  not fly the missed. `legs.jsonl` records the leg and the modes from the
  start of the approach, so the suspend itself is on it.
- `analyze.py`: GOMISS1's timeline, plus a summary of the suspend: the
  lateral modes and messages from the suspend to Fly the missed, the heading
  held, and where the turn began after the press (the airplane's position
  on the suspend's first cycle stands for the MAP).

## Regenerate

```sh
# the branch on the bench (owner AVIONICS), then from the agent container,
# with XPBENCH_TOKEN (any time: the autopilot epic's pass)
ssh -i <beelink key> pyefis@10.110.10.241 'sh -s' < bench-deploy.sh -- --ref fix-gateway=<branch> --owner AVIONICS --issue AER-9472
KEY=<beelink key> PYEFIS=<pyEfis checkout> sh push.sh
KEY=<beelink key> OUTD=$PWD/m1 sh orchestrate.sh m1 m1
KEY=<beelink key> OUTD=$PWD/t1 sh orchestrate.sh t1 t1
python analyze.py m1 t1
```
