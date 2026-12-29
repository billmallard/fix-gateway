# Moving-map control keys

The keys a button, a knob or a Tessera head uses to drive the moving map. Each
is one key shared by every map and every head, so a change made on one shows
on the others. They are defined in `config/database/map.yaml`, a shipped
database file, so an update delivers a new one like any other key. Until
AER-7665 they lived in `custom.yaml`, the user's file, which an update never
replaces once edited: an install with an edited copy never got the later
keys, and `state_persist` stopped at start for want of `MAPAIRSPACE`. An
older `custom.yaml` that still defines one of them is harmless, since it is
included after `map.yaml` and its definition wins. A map follows a key only
if its screen binds it (pyEfis `range_key`, `declutter_key`, `layer_keys`
and so on).

An index key here (`MAPDCLTR`, `MAPORIENT`, `MAPNDMODE`, `MAPSTYLE`) names
its values in a `values:` map in its entry, and its `max` is the highest of
them, inclusive (BRF38). A button that cycles one passes its span
explicitly, so a later value on the key does not join the cycle.

| Key | Type | Initial | What it is | Persisted |
| --- | --- | --- | --- | --- |
| `MAPRANGE` | float, NM | 10.0 | The map's range in NM (MAPNM1) | no |
| `MAPDCLTR` | int, 0 to 4 | 0 | Declutter level: 0 shows all, each step hides one more layer (DCLTR2) | yes |
| `MAPORIENT` | int, 0 to 1 | 0 | Orientation: 0 track up, 1 north up | no |
| `MAPNDMODE` | int, 0 to 2 | 0 | ND mode: 0 off, 1 expanded, 2 ctr | no |
| `MAPTERRAIN` | bool | true | Terrain layer | no |
| `MAPAIRPORTS` | bool | true | Airports layer (DCLTR8) | yes |
| `MAPAIRSPACE` | bool | true | Airspace layer: Class B, C, D and special-use outlines (AIRSP4) | yes |
| `MAPFIXES` | bool | false | Fixes layer (DCLTR8) | yes |
| `MAPNAVAIDS` | bool | true | Navaids layer (DCLTR8) | yes |
| `MAPAIRWAYS` | bool | false | Airways layer (DCLTR8) | yes |
| `MAPROADS` | bool | true | Roads layer (DCLTR8) | yes |
| `MAPRIVERS` | bool | true | Rivers layer (DCLTR8) | yes |
| `MAPSTYLE` | int, 0 to 2 | 0 | Map style: 0 standard, 1 nav only, 2 VFR (the standard map with the VFR chart, CHARTSTYLE1), pyEfis `map_layers.MAP_STYLES` order (MAPCTL1) | yes |
| `MAPRADAR` | bool | false | FIS-B NEXRAD radar layer (MAPCTL1) | yes |
| `MAPMETAR` | bool | false | METAR flight category layer (MAPCTL1) | yes |
| `MAPTRAFFIC` | bool | true | ADS-B traffic layer (MAPCTL1) | yes |
| `MAPGLIDE` | bool | false | Engine-out glide ring layer (GLIDE2; its writer, pyEfis GLIDE5) | yes |

Each layer key's initial is that layer's `default_on` in pyEfis
(`instruments/map/layers`), and `MAPSTYLE`'s is pyEfis's default style. So a
key that holds anything else was restored or set by the pilot.

**Writers.** The layer keys, `MAPTRAFFIC`, `MAPRADAR` and `MAPMETAR` are
written by the pyEfis map (`pyefis/instruments/map` in
`database/writers.yaml`): its layer panel, where traffic is a toggle since
MAPCTL3, and its RADAR key publish there. `MAPSTYLE`, like `MAPDCLTR`, is written
only through pyEfis's panel config (the STYLE button's data binding) and a live
binding's start-up seed, which the register does not see (`doc/key_writers.md`),
so it lists no pyEfis module. Since CHARTSTYLE1 the map also writes `MAPSTYLE`
back through that binding, as it writes `MAPRANGE`: when its LAYERS panel's VFR
chart row is tapped, and when the key lands on VFR on a map with no chart to
draw, which steps on to standard. `state_persist` writes back the last value of every
key marked persisted above at start (`config/connections/state_persist.yaml`),
as it restores `NAVSRC`; the writer register counts it as a relay, not a
second owner (`doc/key_writers.md`).

**Buttons (MAPCTL2).** pyEfis ships one button per map toggle, each on its own
touchscreen slot, so a head presses it by pulsing `TSBTN<node><slot>` and
pyEfis stays the one writer of the key. `s` in
`config/database/variables.yaml` is 68 so every node has the slots.

| Slot | pyEfis button | Key |
| --- | --- | --- |
| 50 | DCLTR (`map-declutter`) | `MAPDCLTR` |
| 53 | AIRPORTS (`map-airports`) | `MAPAIRPORTS` |
| 54 | WAYPOINTS (`map-waypoints`) | `MAPFIXES` |
| 55 | NAVAIDS (`map-navaids`) | `MAPNAVAIDS` |
| 56 | AIRWAYS (`map-airways`) | `MAPAIRWAYS` |
| 57 | ROADS (`map-roads`) | `MAPROADS` |
| 58 | RIVERS (`map-rivers`) | `MAPRIVERS` |
| 59 | STYLE (`map-style`, cycles STD, NAV and VFR) | `MAPSTYLE` |
| 60 | RADAR (`map-radar`) | `MAPRADAR` |
| 61 | METAR (`map-metar`) | `MAPMETAR` |
| 62 | TRAFFIC (`map-traffic`, MAPCTL3) | `MAPTRAFFIC` |
| 63 | AIRSPACE (`map-airspace`, AIRSP5) | `MAPAIRSPACE` |
| 68 | GLIDE (`map-glide`, GLIDE5) | `MAPGLIDE` |
