# GOMISS3: NAV kept coupled through the MAP's suspend, flown in X-Plane

Backlog item GOMISS3 (fix-gateway#863, board AER-9472). GOMISS1's two "climb
leg already behind" missed approaches, m1 (KTRI RNAV (GPS) RWY 9) and t1
(KTRI RNAV (GPS) RWY 5), flown again with this branch's guidance computer:
NAV engaged on final and never pressed again. The baseline is GOMISS1's runs
of the same approaches on `dev` (pyEfis `docs/evidence/gomiss1/`, AER-9376).

## The runs

Flown on the Beelink on 2026-12-30 with the autopilot epic's any-time pass,
fix-gateway staged at 388ca7e3 (this branch), pyEfis `dev` at b81ac406 for
the FPL page (the SHA `push.sh` wrote to the Beelink's `HEAD_SHA` at
22:20Z). That tree has GOMISS2's MAP strip words (pyEfis#1163), so the
frames read `MAP: STRAIGHT AHEAD 096°`, but not GOMISS5's ALT SEL fill
(pyEfis#1175, merged after these flights). The leg line (pyEfis#1169) is a
PFD instrument and was on no screen: only the FPL page was rendered. Both
sessions ended `finished`; neither had a disconnect.

| Run | Session | Approach | Pilot actions | From the MAP's suspend to Fly the missed | After Fly the missed |
|---|---|---|---|---|---|
| `m1/` | `cb2c848c21fe`, 22:31Z | KTRI RNAV (GPS) RWY 9, LNAV MDA 2,120 | 5, the last at 14.4 s | 14.4 s; lateral mode `GPS` throughout, no `APMSG`; heading 095-096 M | the climb leg (to 2,000) ended at once; the right turn began 2.9 s after the press, 0.57 nm past the MAP, at 2,201 ft; `GPS` throughout; the hold at BOYVA entered coupled at 391 s |
| `t1/` | `a94f3cd27a70`, 22:47Z | KTRI RNAV (GPS) RWY 5, LNAV MDA 1,998 | 5, the last at 14.4 s | 14.6 s; `GPS` throughout, no `APMSG`; heading 048-050 M | straight on to BUYBA (heading 049-050 M for 120 s, no bank past 5 deg); `GPS` throughout; the hold entered coupled at 358 s |

Against GOMISS1 on `dev` (the same approaches, Bill's presses): m1 took 8
actions and t1 7, NAV dropped to ROL wings level at the suspend ("NAV lost:
SUSP") in both, and NAV had to be pressed again after Fly the missed. Here
NAV is never pressed after final.

Not changed here, and the same as GOMISS1's m1: at full power and 700 fpm
the airplane accelerates (165 kt in the turn), so the right turn is wide and
overshoots the line to BOYVA by about 20 deg before it settles (hazard GM-14,
`timeline.png`). The climb rate is the pilot's; GOMISS7 and IAS mode address it.

`analyze.py`'s line "NAV flying a missed leg from" is GOMISS1's measure (a
leg past slot 3); on KTRI 05, whose approach has a step-down fix, it reads
1.1 s, before Fly the missed. The GOMISS3 summary is the measure to read.

Each run directory holds `actions.jsonl`, `legs.jsonl` (from the start of the
approach), `steps.jsonl`, `page.jsonl`, `fix.jsonl.gz` (the bus at 5 Hz),
`truth.jsonl.gz` (X-Plane at 20 Hz), `session.json`, four frames of the FPL
page in `shots/`, and `timeline.md` / `timeline.png`.

![m1: altitude, IAS and heading for 300 s from the decision; level and straight through the suspend, the right turn at Fly the missed](m1/timeline.png)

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
