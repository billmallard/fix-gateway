# TESS6f on X-Plane: the one COM page, both radios (AER-7528)

Results go here after the sim-bench session (`7fa19e3bbae1`, queued for the
2026-12-08 23:00-06:00 Central window).

## How it is run

- `sim-session.sh submit profile.yaml AER-7528` (maos-workspace) queued the
  session. `sim_follow.py` on the Beelink runs `sh session.sh start` when it
  flies and `sh session.sh stop` after.
- `session.sh start`:
  - It refuses to stage if a sibling issue's live claim holds the bench.
    `bench-deploy.sh` lets an owner restage over its own claim, and every
    AVIONICS run shares that owner name.
  - Otherwise it stages this branch with `bench-deploy.sh --ref`. Under the
    bench lock it backs up the live `connections/tessera.yaml` and pyEfis's
    bindings, then cuts the rail to the COM page alone, because no script can
    tap the rail.
  - It adds a bench-only pyEfis binding, `TSBTN135`, that shows the RADIO
    screen, which carries both radios.
  - It restarts fixgw and pyEfis, and starts `tess6f.py` detached.
- `tess6f.py` works each radio's row in turn:
  - It presses COMn STANDBY with the firmware's own `AD_PRESS`, which pulses
    `TSBTN15n`.
  - It turns the knob one inner and one outer detent, as the Knobster's
    `ENC3`/`ENC4` over netfix.
  - It presses FLIP-FLOP.
  - It tunes X-Plane's standby straight by DREF, a tune made in the sim, not
    through the gateway.
  - Each case checks the bus, X-Plane's own dataref (RREF, `truth.jsonl`), the
    page drawn from the bus by the branch's `Page` code (`layouts/<case>.json`),
    and that the other radio did not move.
- `session.sh stop` restores both files (with `cmp`), runs
  `bench-deploy.sh --restore=fix-gateway` and restarts pyEfis.

## Dry run, 2026-12-07 22:38 UTC (no X-Plane)

The hooks were run once outside the window. The branch staged at `d949cf4`.
The panel connected and showed the COM page: `@xstatus` gave
`Connected: true, Page: COM`.

The staging restart loaded the bench's edited `connections/tessera.yaml`, which
still lists the old pages. The fixgw journal logged the retired-page warning for
`com_1.yaml` and `com_2.yaml`, and those pages loaded.

`stop` restored the bench to `dev` with no claim, and both files matched their
backups. `tess6f.py` waited for X-Plane, which was not running, and stopped
there.
