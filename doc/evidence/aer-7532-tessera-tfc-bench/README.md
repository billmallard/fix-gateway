# MAPCTL3 on the bench Tessera: the TFC key pressed on the real panel (AER-7532)

## Run 1

2026-12-08 14:31 UTC, on the Beelink. Its fixgw ran this branch at `da73bbe` (`run1/FGW_SHA`), staged with `bench-deploy.sh --ref fix-gateway=aer-7532/mapctl3-tessera-traffic`. pyEfis ran `dev` at `4b9e9d17` (`run1/PYEFIS_SHA`), which has pyEfis MAPCTL3 (#770). The panel was the bench's GUITION board on Tessera 1.2.12. **Result: 6 of 6 cases pass** (`run1/steps.jsonl`, `run1/DONE`).

| Step | What happened | Bus | Head lamp | Glass (map pane) |
|---|---|---|---|---|
| 1 | Four targets written, one in alert | `MAPTRAFFIC` on | TFC, ON | Targets drawn, the alert target yellow; no `TFC OFF` |
| 2 | `AD_PRESS 13` | `MAPTRAFFIC` on -> off, 0.02 s after the press; no other map key moved | TFC, OFF | `TFC OFF` on the chip; the quiet target gone, the alert target still drawn |
| 3 | The alert cleared (`TFC4ALRT 0`) | off | TFC, OFF | `TFC OFF`, no target drawn |
| 4 | `AD_PRESS 13` | off -> on, 0.02 s | TFC, ON | The targets back; no `TFC OFF` |

The table has four steps; the other two cases are the start check and the stop of the traffic source.

Each press was the firmware's own `AD_PRESS <id>`, which pyEfis's stock TRAFFIC binding (`TSBTN{id}62`) turned into a `MAPTRAFFIC` toggle. The case checks read the bus and the head's lamp, which is the shipped page drawn by the branch's own `Page` code from the bus. I checked the glass by eye in the frames below; the script does not read the chip.

![Each step: the glass's map pane above the panel](run1/bench_strip.png)

Left to right are steps 1 to 4. Top: the glass, grabbed with x11grab 1.5 s after each step, the map pane cropped (x 1260 to 1920) and halved. Bottom: the panel's layout at that moment, drawn by the firmware's own renderer (5ab2486e with the rail patch) at 0.3 of its size. `sheet.py` draws the strip.

**What the bench could not give:**
- **No live position.** X-Plane was not flying: `LAT` and `LONG` were old, and the map shows `NO POS` at the last position.
- **No traffic source.** The bench has none, and no X-Plane traffic reaches the TFC block at all; only the Stratux GDL90 and demo plugins write it.
- **The workaround.** A netfix client in `tfc.py` was the traffic source. Once a second it wrote four targets around the last position into TFC slots 1-4, fields first and `TFCkTGT` last, as the gateway's traffic writer does. Three were quiet and one, 2 NM east, was in alert. The alert is forced; nothing on the bus computes one.
- **Targets off the map.** Two of the four targets fall off the map pane at 10 NM track up.
- **Declutter.** The bench map held its own `DCLTR -2`; declutter never hides traffic.

## What the run changed on the bench, and put back

`session.sh start` backed up three files and changed them for the run. `session.sh stop` put each back, and `cmp` found no difference (`run1/session.log`). Then `--restore=fix-gateway` returned fixgw to `dev` and cleared the staging claim.

- **fixgw `connections/tessera.yaml`:** the rail is cut to the MAP page alone, as TESS9's run did, because no script can tap the rail.
- **pyEfis `databindings/default.yaml`:** `TSBTN{id}62`, copied from pyEfis's own `default.yaml.dist`. The bench's active file predates it.
- **pyEfis `screens/managed.yaml`:** `layer_keys: MAP` on the moving map. The served map bound only `range_key` (AER-7555).

## Commands

```sh
# On the Beelink, the bench fixgw staged on this branch:
sh session.sh start
# dismiss the start-up navdata screen (Continue), then:
DISPLAY=:0 FGW_SRC=~/src/fix-gateway/src ~/pyefis-venv/bin/python tfc.py run1
sh session.sh stop
# The panel renders: each run1/layouts/*.json with the rail run1/rail_one.json,
# through render_screens as in doc/plugins/images/tessera/README.md, then
python3 sheet.py run1 <dir of the .ppm renders>
```
