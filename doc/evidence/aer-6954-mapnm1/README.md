# AER-6954 (MAPNM1): MAPRANGE carries the range in NM

Beelink sim bench, 2026-11-29, with `aer-6954/mapnm1` staged in both
fix-gateway (27719f3) and pyEfis (198f138). The live screen
(`screens/managed.yaml`) has its moving map on the ladder
`2,10,50,200,500,2000` with `range_key: MAPRANGE`. That `range_key` line was
added by hand in AER-6622. Before the probe, the bench's `MAPRANGE = 1` block
was removed from `init_data/custom.ini`, with a backup beside it
(`custom.ini.bak-aer6954-20261129T221045Z`). The active
`database/custom.yaml` still had fixgw's unedited mtime, so fixgw replaced it
from the branch on its restart: MAPRANGE there is now float, NM, initial 10.

`mapnm1_probe.py` restarts fixgw, then pyEfis, so frame 00 is a boot. It
then presses the Tessera keys with the firmware's own `AD_PRESS`: 12 is
RANGE +, 11 is RANGE -, and 10 is MAP RANGE, which gives the map the knob.
It also writes the inner knob (`ENC3`) on the bus, as the Knobster plugin
does. After each step it reads MAPRANGE, renders key 10's centre text with
the Tessera plugin's own page code from that value, and grabs the screen.

    flock -w 900 /tmp/pyefis-bench.lock python3 -u mapnm1_probe.py aer6954-mapnm1

`probe.log` is its output. `mapnm1-range-strip.png` puts each frame's map
status text beside that log line. The crop is x 1255-1555, y 20-52, scaled
2x nearest-neighbour. The cyan box marks knob focus.

What it shows:

- **Boot:** the map comes up at 10 NM on a non-default ladder, with no
  `custom.ini` line, and MAPRANGE reads 10.0. Before this change, the
  database initial of 2 put this ladder at 50 NM (AER-6622).
- **RANGE - and +** step this map's own rungs: 10, 50, 200, 50, 10, 2, then
  2 again at the end of the ladder, then 10.
- **The knob zoom publishes a free range.** Three inner detents take the map
  to 19.53 NM, and MAPRANGE carries 19.53125. RANGE + from there goes to the
  next rung, 50, and RANGE - goes to 10.
- **The MAP RANGE key** reads "10 NM", "50 NM", "200 NM", "2 NM" and "20 NM".
  That is the plugin's rendering from the bus value. It is not a photo of the
  panel.

The strip is rebuilt from the frames with `python3 make_strip.py <frames dir>`.

## Pi 5 (hardware bench, no screenshot)

Same branches staged. Two hand changes first, with backups beside them
(`.bak-aer6954-*`):

- The Pi's `database/custom.yaml` was edited on 2026-10-26, so fixgw never
  refreshes it. It still defined MAPRANGE as the int index. Only that block
  was rewritten to the branch's float, NM, initial 10. **Any install with an
  edited `custom.yaml` needs the same edit.**
- Its live map (`screens/managed.yaml`, ladder `2,200,500,1500`) had no
  `range_key`, so `range_key: MAPRANGE` was added. That stays until the
  configurator writes it on every map (the configurator half of MAPNM1).

`pi5_probe.py` restarts both units and pulses RANGE + and - on the bus, as
the Tessera plugin does for keys 12 and 11. No panel was plugged in. The
probe then reads MAPRANGE, which the bound map publishes:

    boot MAPRANGE 10.0
    TSBTN138 MAPRANGE 200.0
    TSBTN138 MAPRANGE 500.0
    TSBTN138 MAPRANGE 1500.0
    TSBTN138 MAPRANGE 1500.0
    TSBTN137 MAPRANGE 500.0
    TSBTN137 MAPRANGE 200.0
    TSBTN137 MAPRANGE 2.0
    TSBTN137 MAPRANGE 2.0

This ladder has no 10 NM rung. The map boots at its configured 10 NM, and
the gateway's initial 10 is equal to that, so nothing snaps it. Both units
were active afterwards. The pyEfis journal has no traceback, only the two
"No frame from FIX gateway" lines from the fixgw restarts.
