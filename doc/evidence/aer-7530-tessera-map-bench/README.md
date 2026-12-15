# TESS9 on the bench Tessera: the MAP page pressed on the real panel (AER-7530)

## Run 1

2026-12-07 22:34 UTC, the Beelink. Its fixgw ran this branch at `3752cdd`
(`run1/FGW_SHA`), staged with `bench-deploy.sh --ref
fix-gateway=aer-7530/tessera-map-page`, and pyEfis ran `dev` at `6337454b`
(`run1/PYEFIS_SHA`). The panel was the bench's GUITION board on Tessera
1.2.12. Result: **19 of 19 cases pass**: the start check and two presses on
each of the nine keys (`run1/steps.jsonl`, `run1/tess9.out`).

| Key | Key it lights from | Press 1 | Press 2 | Lamp after each |
|---|---|---|---|---|
| 4 STYLE | `MAPSTYLE` | 0 -> 1 | 1 -> 0 | NAV, STD |
| 5 RADAR | `MAPRADAR` | on -> off | off -> on | OFF, ON |
| 6 METAR | `MAPMETAR` | on -> off | off -> on | OFF, ON |
| 7 APT | `MAPAIRPORTS` | on -> off | off -> on | OFF, ON |
| 8 WPT | `MAPFIXES` | on -> off | off -> on | OFF, ON |
| 9 NAVS | `MAPNAVAIDS` | on -> off | off -> on | OFF, ON |
| 10 AWY | `MAPAIRWAYS` | on -> off | off -> on | OFF, ON |
| 11 ROADS | `MAPROADS` | on -> off | off -> on | OFF, ON |
| 12 RIVERS | `MAPRIVERS` | on -> off | off -> on | OFF, ON |

Every press was the firmware's own `AD_PRESS <id>`. pyEfis wrote the key
0.02 s later each time. No other map key changed, `MAPDCLTR` included, and
the lamp (the shipped page drawn by the branch's own `Page` code from the bus)
showed the new state. Every layer key started on, as `state_persist` had kept
it on this bench.

![After the first press of each key: the glass's map pane with its layer panel open, above the panel](run1/bench_strip.png)

Left to right, the first press on keys 4 to 12. Top: the glass, grabbed with
x11grab 1 s after the press, the map pane cropped (x 1250 to 1920) and
halved, with pyEfis's layer panel opened by a scripted click on LAYERS.
Bottom: the panel's layout at that moment, drawn by the firmware's own
renderer (5ab2486e with the rail patch), a third of its size. Each
column shows the layer the head turned off as an outline on the glass's
panel (or, for STYLE, the nav-only map) and the head's key dark. `sheet.py`
draws the strip from the frames and the renders.

**On but hidden.** The bench map held a declutter level of 2 (`DCLTR -2` on
the chip, set on the glass), so the glass panel shows AIRWAYS, ROADS and
RIVERS as on but hidden, with a `DCLTR` tag, while the head shows them ON.
That is the case `doc/plugins/tessera.md` names: the head shows the pilot's
toggle, not what a declutter level hides.

## What the run changed on the bench, and put back

`session.sh start` backed up three files and changed them for the run;
`session.sh stop` put each back and `cmp` found no difference (`run1/session.log`):

- fixgw `connections/tessera.yaml`: the rail cut to the MAP page alone, as
  AUD2's runs did, because no script can tap the rail.
- pyEfis `databindings/default.yaml`: the nine MAPCTL2 bindings
  (`TSBTN{id}53` to 61) copied from pyEfis's own `default.yaml.dist`. The
  bench's active file predates them, so a pulse there did nothing.
- pyEfis `screens/managed.yaml` (the screen the configurator serves):
  `layer_keys: MAP`, `map_style_key`, `nexrad_key` and `flight_category_key`
  on the moving map. The served map bound only `range_key`, so it did not
  follow the layer keys.

The last two are a gap outside this PR: on a panel set up by the configurator,
the head's lamps follow the keys but a press changes nothing on the map until
the bindings and the map options are there.

## Commands

```sh
# On the Beelink, the bench fixgw staged on this branch:
sh session.sh start
DISPLAY=:0 LAYERS_XY=1328,1004 FGW_SRC=~/src/fix-gateway/src \
    ~/pyefis-venv/bin/python tess9.py run1
sh session.sh stop
# The panel renders: each run1/layouts/*.json with the rail run1/rail_one.json,
# through render_screens as in doc/plugins/images/tessera/README.md; then
python3 sheet.py run1
```

The start-up navdata screen was dismissed by a click on Continue before the run.
