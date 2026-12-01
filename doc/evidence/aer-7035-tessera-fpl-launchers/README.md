# TESS7 on the bench: the Tessera flight plan launcher keys (AER-7035)

Beelink, 2026-12-01 18:49 to 18:50 UTC, no X-Plane. The bench ran fix-gateway
`aer-7035/tessera-fpl-launchers` at a8de5f1 and pyEfis
`aer-7035/tessera-fpl-launchers` (pyEfis #692) at 193c7242, both staged with
`bench-deploy.sh --ref`. The panel was a GUITION board on Tessera firmware
1.2.12, on `/dev/tessera`, with the bench's own fixgw.

## Results

Each key was pressed with the firmware's own `AD_PRESS <id>`. A detent is one
`ENC3` step, as the Knobster's inner knob writes it.

| Key | Bus | Glass after the press | Glass after one detent |
|---|---|---|---|
| 1 FPL (from the PFD, baro holding the knob) | `TSBTN144` True, False | FLIGHTPLAN screen, FPL page | amber focus on the first plan row |
| 2 DIRECT TO | `TSBTN145` | Direct To page | the ident field spells `A` (ARIIN suggested) |
| 3 PROC | `TSBTN146` | PROCEDURES page | focus on the Approach field |
| 4 CATALOG | `TSBTN147` | CATALOG page | focus on NEW |
| 5 ADD WPT | `TSBTN148` | Entry page | the ident field spells `A` (APPLS suggested) |
| 6 MENU | `TSBTN149` | the FPL page's menu | focus on Invert |

- The panel counted 6 presses and 0 alerts (netfix `@xstatus`).
- `BARO` stayed 29.92, `MAPRANGE` stayed 10 and `HEADBUG` stayed 0 through
  every detent (`run1/bus.jsonl`). The knob turned the page and nothing else.
- No `FPLCMD` or `FPLSEQ` write: both kept their values from before the run.
- `run1/01_baro_holds_knob.png` is the PFD before key 1, with the baro box
  focused. Key 1 left the PFD, which releases the baro (pyEfis #308).
- Before keys 2 to 6, a `TSBTN139` pulse asked the moving map to take the knob.
  No frame was taken between that pulse and the key, so these frames do not
  show whether the map took it. They show only that the page had the knob
  after the key.

![After one detent, left to right and down: FPL, DIRECT TO, PROC, CATALOG, ADD WPT, MENU](launchers_after_detent.png)

## Seen, not caused by this change

- The Direct To page's suggestion row runs its idents together (`3_dto_*`).
- The Entry page's Recent list rows overlap (`6_entry_*`).

Both are pyEfis page layout at this size, and neither came from TESS7.

## How it was run

1. Staged with `bench-deploy.sh --ref pyEfis=aer-7035/tessera-fpl-launchers`,
   then `--ref fix-gateway=...`, with `--owner AVIONICS --issue AER-7035`. The
   second deploy refreshed the active `database/variables.yaml` (`s` 43 to 49),
   and fixgw's start seeded `tessera/flightplan.yaml` and the pyEfis buttons.
   The pyEfis deploy also refreshed the active `databindings/default.yaml`.
2. Under the bench lock, the active `connections/tessera.yaml` was backed up
   and its `pages:` cut to `tessera/flightplan.yaml` alone, so the panel
   opened on FPL (nothing can tap the rail by script). fixgw and pyEfis were
   restarted.
3. `python3 tess7.py run1` (this directory), under
   `flock /tmp/pyefis-bench.lock`. Frames are x11grab of the real X display.
   `python3 sheet.py run1 launchers_after_detent.png` builds the sheet.
4. Restored: `--restore=fix-gateway` and `--restore=pyEfis` (both on `dev`),
   `tessera.yaml` from the backup, `databindings/default.yaml` from the `dev`
   checkout, and the seeded `tessera/flightplan.yaml(.dist)` and six
   `fpl-launch-*.yaml` moved to `~/bench-scratch/aer7035b/bak/`. A final
   `--check` exited 0, with the same two bench-only LOCAL EDITS as before.

## Not covered

- A real touch on the panel, and Bill's eye on the glass. The press path is the
  firmware's own synthetic press, the one a touch tile's click goes into.
- The rail tap onto the page. The run cut the rail to FPL alone. The four-page
  rail is covered by the plugin tests and the firmware render
  (`doc/plugins/images/tessera/fpl_launchers.png`).
