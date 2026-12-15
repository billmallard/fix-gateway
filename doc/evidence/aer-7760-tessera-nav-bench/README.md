# NAVR2 on X-Plane: the one NAV page, both radios (AER-7760)

## Run 1: both radios pass, 14 of 14

Sim-bench session `3e9315eca07e`, flown 2026-12-11 05:01:42 to 05:18:19 UTC.
The Beelink ran fix-gateway at `3858e9c` (`run1/FGW_SHA`) and pyEfis's bench
stack at `57f45dc7` (`run1/PYEFIS_SHA`: pyEfis#771's `nav_radio` with #825's
focus buttons), with X-Plane 12 as both NAV receivers. Result: **14 of 14
cases pass, 0 fail, 0 inconclusive** (`run1/steps.jsonl`). X-Plane's own NAV
datarefs over RREF are in `run1/truth.jsonl`, and in every case the other
radio did not move.

| Case | Input | Result |
|---|---|---|
| rail | the shipped connection, before the cut | 7 pages live, `Connected: true`, rail sent (`run1/RAIL.txt`) |
| 00 | panel status | `Page: NAV`, connected |
| A1 | NAV1 STANDBY (`AD_PRESS 3`) | `TSBTN164` pulsed; pyEfis's RADIO screen took `NAV1STDFREQ` |
| B11, B12 | knob inner, then outer, 1 detent | NAV1 standby 113.35 -> 113.40 -> 114.40, X-Plane the same |
| D1 | FLIP-FLOP (`AD_PRESS 2`) | `NAVCMD1 = 1 SWAP`; NAV1 active 114.40, standby 108.70 |
| S1 | NAV1 active set in X-Plane by DREF | 113.80 on the bus and the page 0.05 s later |
| I1 | the ident | `NAV1ID = GVO`, fresh, 0.2 s after; IDENT shows GVO |
| A2 | NAV2 STANDBY (`AD_PRESS 9`) | `TSBTN165` pulsed; the RADIO screen took `NAV2STDFREQ` |
| B21, B22 | knob inner, then outer, 1 detent | NAV2 standby 111.75 -> 111.80 -> 112.80, X-Plane the same |
| D2 | FLIP-FLOP (`AD_PRESS 8`) | `NAVCMD2 = 1 SWAP`; NAV2 active 112.80, standby 111.75 |
| S2 | NAV2 active set in X-Plane by DREF | 114.90 on the bus and the page 0.05 s later |
| I2 | the ident | `NAV2ID = RZS`, fresh; IDENT shows RZS |
| N1 | NAV1 active set in X-Plane to 108.05, no station on the route | `NAV1ID` empty and bad; IDENT blank, white, no dashes |

The `xplane` field in S1 and S2 still shows the old active because it was
read 0.05 s after the DREF, before X-Plane's next RREF reply. `truth.jsonl`
has X-Plane's own `nav1_frequency_hz` at 11380 and `nav2_frequency_hz` at
11490 within a second of each DREF. `run1/pyefis_focus.txt` lists screens
that refused each focus (PFD, PFD_AI_ONLY, EMS, EMS2, FLIGHTPLAN), never
RADIO.

![The page at B12, D1, I1, B22, I2 and N1](run1/bench_steps.png)

Left to right, top to bottom: B12 (NAV1 tuned), D1 (NAV1 swapped), I1 (NAV1
tuned in the sim to GVO, its ident shown), B22 (NAV2 tuned), I2 (NAV2 tuned in
the sim to RZS), N1 (NAV1 on 108.05, no station, IDENT blank). Each is the
page as the branch's `Page` code drew it from the bus at that moment
(`run1/layouts/`), rendered by the firmware's own renderer, at half scale.
On the bench the rail was cut to NAV alone, because no script can tap the
rail; the drawing shows the shipped seven-page rail. The panel has no
screenshot of its own.

![pyEfis at B12 and B22](run1/glass_focus.png)

pyEfis's RADIO screen at B12 and B22, at half scale: the knob's cyan focus
box is on NAV1 standby (114.40), then on NAV2 standby (112.80).

## Dry runs, 2026-12-10 (no X-Plane)

Both ran `DRY=1 sh session.sh start`, then `sh session.sh stop`, on the
Beelink with the real Tessera panel (firmware 1.2.12).

- **Staging.** pyEfis `aer-7760/bench-nav-stack` at `57f45dc7` (pyEfis#771's
  `nav_radio` merged with this issue's focus buttons), fix-gateway this branch.
- **The shipped seven-page rail loads** (second run, `b9eb3f8`): the live
  connection listed page, map, autopilot, flightplan, com, nav and audio;
  `s: 65`; `@xstatus` gave `Connected: true`, `Rails: 1`, two pushes and two
  acks, `Last Error` empty.
- **The NAV page, alone on the rail:** 3 of 3 pass in both runs. The panel was
  on `Page: NAV`. `AD_PRESS 3` (NAV1 STANDBY) pulsed `TSBTN164`, and
  `AD_PRESS 2` (FLIP-FLOP) wrote `NAVCMD1 = 1 SWAP`. pyEfis's journal lists
  `focus NAV1STDFREQ: no value on screen X` for PFD, PFD_AI_ONLY, EMS, EMS2
  and FLIGHTPLAN, but not RADIO. So the RADIO screen's `nav_radio` took the
  knob, the same check the COM run used.
- **Restore:** both repos back on `dev` (fix-gateway `fbac466`, pyEfis
  `2b431744`), no claim, `s: 63`, the panel connected on SPIKE.

The first dry run found that the Beelink's live `connections/tessera.yaml`
has its own port line. fixgw's updater therefore only writes a `.dist` beside
it, and dev's six pages stayed live. `pages.py` now writes the branch's pages
block into the live file before the rail check.

## How it is run

- `sim-session.sh submit profile.yaml AER-7760` (maos-workspace) queues the
  session. `sim_follow.py` on the Beelink runs `sh session.sh start` when it
  flies, and `sh session.sh stop` after.
- `session.sh start`:
  - It refuses a sibling issue's live claim.
  - It stages pyEfis, then fix-gateway, with `bench-deploy.sh --ref`.
  - Under the bench lock it backs up the live `tessera.yaml`, `xplane.yaml`,
    pyEfis's `radio.yaml` and its bindings.
  - It puts the shipped seven-page rail live, restarts fixgw and records
    `RAIL.txt`.
  - It then cuts the rail to NAV alone, because no script can tap the rail. It
    makes sure X-Plane's `nav:` block is on, puts two `nav_radio` instruments
    on the RADIO screen, and adds a bench-only binding (`TSBTN135`, show
    RADIO).
  - It restarts both, and starts `navr2.py` detached.
- `navr2.py` works each radio's row in turn:
  - STANDBY with `AD_PRESS`, which pulses `TSBTN164` or `TSBTN165`.
  - One inner and one outer knob detent (`ENC3`, `ENC4` over netfix): 50 kHz
    inside the MHz, then 1 MHz inside 108-117.
  - FLIP-FLOP.
  - X-Plane's active tuned straight by DREF to GVO 113.80 (NAV1) or RZS 114.90
    (NAV2), a tune made in the sim. Then the decoded ident must show, fresh,
    on the bus and on the page.
  - Last, NAV1 is tuned in the sim to 108.05, a channel with no station on the
    route: `NAV1ID` must go empty and bad, and IDENT blank, not dashes. If
    X-Plane receives a station there, the case is INCONCLUSIVE, not FAIL.
  - Each case checks the bus, X-Plane's own NAV datarefs (RREF,
    `truth.jsonl`), the page drawn from the bus by the branch's `Page` code
    (`layouts/<case>.json`), and that the other radio did not move. A frame of
    the glass goes to `frames/`.
- `session.sh stop` restores the four files (with `cmp`), then runs
  `bench-deploy.sh --restore=fix-gateway` and `--restore=pyEfis`.
