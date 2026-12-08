# AIRSP5 on the bench Tessera: the ARSPC key pressed on the real panel, and its lamp following the glass (AER-7613)

## Run 1

2026-12-08 21:54 UTC, on the Beelink. Its fixgw ran this branch at `563e185` (`run1/FGW_SHA`), staged with `bench-deploy.sh --ref fix-gateway=aer-7613/airsp5-airspace-key`. pyEfis ran `dev` at `68a728fa` (`run1/PYEFIS_SHA`), which has AIRSP4 (the airspace layer and its panel key), plus the one AIRSPACE data binding from the pyEfis AIRSP5 branch (`binding.yaml`, below). The panel was the bench's GUITION board on Tessera 1.2.12. **Result: 8 of 8 cases pass** (`run1/steps.jsonl`, `run1/DONE`).

The gateway persists `MAPAIRSPACE`, and the bench held it off when the run began. So each path turns airspace on and back off, and the bench ended as it started.

| Step | What happened | Bus | Head lamp | Glass (map pane) |
|---|---|---|---|---|
| 1 | Ownship held over KSBA, 10 NM | `MAPAIRSPACE` off | ARSPC, OFF | No airspace drawn |
| 2 | `AD_PRESS 14` on the head | off -> on, 0.02 s after the press; no other map key moved | ARSPC, ON | Santa Barbara's Class C ring and its `40 / SFC` label |
| 3 | `AD_PRESS 14` | on -> off, 0.02 s | ARSPC, OFF | The ring gone |
| 4 | A tap on the glass's LAYERS key | off, nothing written | ARSPC, OFF | The layer panel open, AIRSPACE an outline |
| 5 | A tap on the panel's AIRSPACE key | off -> on, 0.10 s after the tap | ARSPC, ON | AIRSPACE filled; the ring back |
| 6 | A second tap on AIRSPACE | on -> off, 0.10 s | ARSPC, OFF | AIRSPACE an outline; the ring gone |

The table has six steps. The other two cases are the start check and the close: a tap on the map shut the panel, the position source stopped, and `MAPAIRSPACE` was off, as it began.

Each head press was the firmware's own `AD_PRESS <id>`. pyEfis's stock AIRSPACE binding (`TSBTN{id}63`) turned it into a `MAPAIRSPACE` toggle. Each glass tap was an xdotool click, which the kiosk takes as a touch. The case checks read the bus and the head's lamp. The lamp is the shipped page drawn from the bus by the branch's own `Page` code, the same code the plugin sends the panel. I checked the glass by eye in the frames below; the script does not read the map.

![Each step: the glass's map pane above the panel](run1/bench_strip.png)

Left to right: steps 1, 2, 3, 5 and 6. Top: the glass, grabbed with x11grab 2.5 s after each step, the map pane cropped (x 1260 to 1920) and halved. Bottom: the panel's layout at that moment, drawn by the firmware's own renderer (5ab2486e with the rail patch, built on the Beelink with gcc) at 0.3 of its size. `sheet.py` draws the strip. Frames 4 (panel open, nothing toggled) and 7 (panel closed) are in `run1/frames`.

**What the bench could not give:**
- **No live position.** X-Plane was not flying. A netfix client in `asp.py` held `LAT`, `LONG`, `GS` and the track at KSBA, five times a second, so the map sat over a Class C airspace.
- **No airspace pack on the live map.** The served screen names none, and the updater does not install the airspace kind yet. The run pointed the map at the published `airspace-conus` 2612 pack that AIRSP4's run left on the bench.
- **pyEfis was on `dev`, not the AIRSP5 branch.** The head's path is the data binding, which the run added from the branch. The branch's button file (`buttons/map-airspace.yaml`), the glass button for a panel screen, was not on screen; its unit tests cover it.
- **Declutter.** The bench map held its own `DCLTR -2`. Airspace is hidden only at level 4.

## What the run changed on the bench, and put back

`session.sh start` backed up three files and changed them for the run. `session.sh stop` put each back, and `cmp` found no difference (`run1/session.log` has no `RESTORE MISMATCH` line). Then `--restore=fix-gateway` returned fixgw to `dev` and cleared the staging claim; "heads now" read pyEfis, fix-gateway and makerplane-data all on `dev`.

- **fixgw `connections/tessera.yaml`:** the rail is cut to the MAP page alone, as TESS9's and MAPCTL3's runs did, because no script can tap the rail.
- **pyEfis `databindings/default.yaml`:** `TSBTN{id}63`, the block in `binding.yaml`, taken from the pyEfis AIRSP5 branch's stock file.
- **pyEfis `screens/managed.yaml`:** `airspace_db_path` on the moving map, pointed at the pack above.

## Commands

```sh
# On the Beelink, the bench fixgw staged on this branch:
sh session.sh start
# dismiss the start-up navdata screen (Continue), then:
DISPLAY=:0 FGW_SRC=~/src/fix-gateway/src ~/pyefis-venv/bin/python asp.py run1
sh session.sh stop
# The panel renders: each run1/layouts/*.json with the rail run1/rail_one.json,
# through render_screens as in doc/plugins/images/tessera/README.md, then
python3 sheet.py run1 <dir of the .ppm renders>
```
