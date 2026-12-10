# NAVR2 on X-Plane: the one NAV page, both radios (AER-7760)

## Sim run: queued

Sim-bench session `3e9315eca07e`, queued 2026-12-10 22:18 UTC for the window
that opens 23:00 America/Chicago (05:00 UTC, 2026-12-11). The follower is armed
on the Beelink in `~/bench-scratch/aer7760-run1`. Results go here.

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
