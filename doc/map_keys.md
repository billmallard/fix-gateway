# Moving-map control keys

The keys a button, a knob or a Tessera head uses to drive the moving map. Each
is one key shared by every map and every head, so a change made on one shows
on the others. They are defined in `config/database/custom.yaml`. A map
follows a key only if its screen binds it (pyEfis `range_key`,
`declutter_key`, `layer_keys` and so on).

| Key | Type | Initial | What it is | Persisted |
| --- | --- | --- | --- | --- |
| `MAPRANGE` | float, NM | 10.0 | The map's range in NM (MAPNM1) | no |
| `MAPDCLTR` | int, 0 to 4 | 0 | Declutter level: 0 shows all, each step hides one more layer (DCLTR2) | yes |
| `MAPORIENT` | int | 0 | Orientation: 0 track up, 1 north up | no |
| `MAPNDMODE` | int | 0 | ND mode: 0 off, 1 expanded, 2 ctr | no |
| `MAPTERRAIN` | bool | true | Terrain layer | no |
| `MAPAIRPORTS` | bool | true | Airports layer (DCLTR8) | yes |
| `MAPFIXES` | bool | false | Fixes layer (DCLTR8) | yes |
| `MAPNAVAIDS` | bool | true | Navaids layer (DCLTR8) | yes |
| `MAPAIRWAYS` | bool | false | Airways layer (DCLTR8) | yes |
| `MAPROADS` | bool | true | Roads layer (DCLTR8) | yes |
| `MAPRIVERS` | bool | true | Rivers layer (DCLTR8) | yes |
| `MAPSTYLE` | int, 0 to 1 | 0 | Map style: 0 standard, 1 nav only, pyEfis `map_layers.MAP_STYLES` order (MAPCTL1) | yes |
| `MAPRADAR` | bool | false | FIS-B NEXRAD radar layer (MAPCTL1) | yes |
| `MAPMETAR` | bool | false | METAR flight category layer (MAPCTL1) | yes |
| `MAPTRAFFIC` | bool | true | ADS-B traffic layer (MAPCTL1) | yes |

Each layer key's initial is that layer's `default_on` in pyEfis
(`instruments/map/layers`), and `MAPSTYLE`'s is pyEfis's default style. So a
key that holds anything else was restored or set by the pilot.

**Writers.** The layer keys and `MAPSTYLE`, `MAPRADAR`, `MAPMETAR` and
`MAPTRAFFIC` are written by the pyEfis map (`pyefis/instruments/map` in
`database/writers.yaml`). `state_persist` writes back the last value of every
key marked persisted above at start (`config/connections/state_persist.yaml`),
as it restores `NAVSRC`; the writer register counts it as a relay, not a
second owner (`doc/key_writers.md`).
