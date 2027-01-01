# Engine-out glide reach FIX keys (GLIDE2)

Spec: pyEfis `docs/glide_guidance.md` (GLIDE1, pyEfis #817 and #854, at
`829076e`), section 2, ratified by Bill on AER-7991 (2026-12-14, D1 to D4 as
recommended) and recorded in MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md`
section 9.1, "Engine-out glide reach". Backlog item GLIDE2 (fix-gateway#536,
AER-8094), capability CAP-505. "Brief section N" below is a section of
`docs/glide_guidance.md`.

The keys carry the reach of an unpowered glide at best-glide speed from the
present position, height, wind and terrain: a ring of 36 radials for the
moving map, and a list of the airports in reach, nearest first. The `GLD*`
keys are in `database/glide.yaml`, which the default `database.yaml` includes
before `custom.yaml`. `MAPGLIDE` is in `database/map.yaml` with the other map
layer toggles. `Vg` is an aux slot on `IAS` (`database/ahrs.yaml`).

The glide ratio and the arrival height are the `glide` plugin's
configuration, not keys (brief section 3).

## Writers

Every `GLD*` key's writer is the `glide` plugin, added by GLIDE3
(fix-gateway#614, AER-8478; `doc/plugins/glide.md`). It writes them once a
second, on the quorum leader only. It ships off (`GLIDE: false`), so on a
stock install every `GLD*` key reads its initial value and goes `old` at
its `tol`, and a reader sees a stale key, never a number the gateway
computed.

| Row | Repo | Adds the writer of |
|---|---|---|
| GLIDE3 | fix-gateway | The `glide` plugin: every `GLD*` key (landed) |
| GLIDE5 | pyEfis | `MAPGLIDE`, from the glide ring map layer and its toggle (`pyefis/instruments/map`) |

`MAPGLIDE`'s writer is the pyEfis map (`writers.yaml`), as for the other map
layer toggles. Its GLIDE button is touchscreen slot 68 (`TSBTN{id}68`,
`variables.yaml`'s `s`), which a control head can pulse. `IAS.Vg` has no live writer, like every other `IAS`
aux: it is init data, delivered by GLIDE4 (makerplane-data) from the
aircraft profile.

## The best-glide speed: `IAS.Vg`

`Vg` is an aux slot on `IAS`, beside `Vy`: the best-glide indicated airspeed,
in knots. It is set from an init file (`IAS.Vg = <kt>` in `aircraft.ini`) and
read by the `glide` plugin and by the best-glide bug on the airspeed tape
(GLIDE7). **No shipped init file sets it** (frozen decision (f); D3's
no-default ruling): unset, it reads `None`, and the plugin reports NO PERF.

A gateway from before this row raises on `IAS.Vg` as an unknown aux, and a
config-pull dry run then refuses the whole `aircraft.ini`. GLIDE4 omits the
line when the device's gateway lacks the slot (brief section 3).

## The keys

| Key | Type | Units | Range | Initial | tol (ms) | Writer | Meaning |
|---|---|---|---|---|---|---|---|
| `GLDSTAT` | int | - | 0 to 255 | 0 | 3000 | glide plugin (GLIDE3) | Status bitfield: `0x01` NO PERF (glide ratio, arrival height, turn bank or `IAS.Vg` unset; the turn bank is GLIDE3's, brief section 1.1 step 5), `0x02` NO POSITION (`LAT`, `LONG` or `TRACK` not fresh), `0x04` NO HEIGHT (`TALT` not fresh), `0x08` NO WIND (`WINDSPD` or `WINDDIR` not fresh, unless held: `0x80`), `0x10` NO AIR DATA (`DALT` or `MAGVAR` not fresh), `0x20` NO TERRAIN (a needed tile is missing), `0x40` NO AIRPORTS (the airport pack is missing, fails its table or `pack_meta` check, or a query fails), `0x80` WIND HELD (the ring and list use the wind WIND2 holds from before a turn, `WINDHELD` true; GLIDE-WIND, fix-gateway#638). The ring is valid only while `0x01` to `0x20` are all clear; `0x80` does not invalidate it. |
| `GLDRNG<i>` | float | nM | 0.0 to 999.9 | 0.0 | 3000 | glide plugin (GLIDE3) | Reach along a radial, `i` = 1 to 36, on **true** bearing `(i - 1) * 10` deg: `GLDRNG1` is 000, `GLDRNG10` 090, `GLDRNG19` 180, `GLDRNG36` 350. `fail` while the ring is not valid. |
| `GLDAPTCNT` | int | - | 0 to 99 | 0 | 3000 | glide plugin (GLIDE3) | Number of reachable airports listed, 0 to `j`. `fail` while the ring is not valid or `0x40` is set. |
| `GLDAPT<j>` | str | - | - | "" | 3000 | glide plugin (GLIDE3) | Reachable airport identifier, nearest first, `j` = 1 to 5. Rows past `GLDAPTCNT` are `fail`. |
| `GLDAPTBRG<j>` | float | deg | 0.0 to 359.9 | 0.0 | 3000 | glide plugin (GLIDE3) | Bearing to it, **magnetic**, bearing-TO. |
| `GLDAPTDIS<j>` | float | nM | 0.0 to 999.9 | 0.0 | 3000 | glide plugin (GLIDE3) | Distance to it. |
| `GLDAPTARR<j>` | float | ft | 0.0 to 60000.0 | 0.0 | 3000 | glide plugin (GLIDE3) | Height on arrival above its field elevation. |
| `GLDAPTRWY<j>` | int | ft | 0 to 30000 | 0 | 3000 | glide plugin (GLIDE3) | Its longest runway, from the same airport table pyEfis's `nearest()` reads. |
| `MAPGLIDE` | bool | - | - | false | 0 | panel (GLIDE5) | Moving map glide ring layer on/off, a layer toggle like `MAPAIRPORTS`. |

## Two indexed blocks, and the one variable

The ring and the list are fixed indexed blocks, as `TFC<k>` is for traffic.

- **The ring is a literal range, `GLDRNG1` to `GLDRNG36`**, written out in
  `glide.yaml`, not a variable. Each index is a bearing. A count a builder
  could change would move every radial to a different bearing under every
  reader (brief section 2, Architecture item 7).
- **The airport list is indexed by `j`**, the one variable this row adds
  (`j: 5` in `variables.yaml`, the ratified count). Changing it only
  lengthens or shortens the list. The letter is this row's choice, the one
  the block names: `r` is the encoders'.

An install can set `j` without editing a shipped file, as for any count:
`variables: {j: 8}` in `preferences.yaml.custom`. That is also the way back
for an install whose `variables.yaml` was edited before this row: an edited
shipped file is never updated, so it has no `j`, and the database then logs
`Variable j not set for GLDAPTj` and loads no `GLDAPT*<j>` key. `GLDSTAT`,
`GLDAPTCNT` and the ring still load, since they use no variable.

## Choices this row made

The ratified block gives each key's type, units and meaning, and the `tol`
of `GLDSTAT` and `GLDRNG<i>`. This row chose the rest. The `glide` plugin's
build row can revisit any of them:

- **`tol` 3000 ms on every `GLD*` key.** The block gives 3000 for `GLDSTAT`
  and the ring and says the plugin rewrites every second; brief section 5
  says every `GLD*` key goes `old` within its 3 s `tol` when the plugin
  stops. `MAPGLIDE` carries 0, as every map toggle does.
- **Ranges.** `GLDSTAT` 0 to 255, the eight bits the block defines (0 to 127
  until GLIDE-WIND added `0x80`, fix-gateway#638).
  Distances 0.0 to 999.9 nM, well past any glide: 50:1 from 45,000 ft is
  about 370 nm. `GLDAPTBRG<j>` 0.0 to 359.9, as the block says. Arrival height
  0.0 to 60000.0 ft: a listed airport is one in reach, so it never arrives
  below the configured arrival height. Runway 0 to 30000 ft.
- **`GLDAPTCNT` 0 to 99.** A key's range is fixed, so it cannot follow `j`;
  99 leaves room for any list a builder would set, and the plugin writes at
  most `j`.
- **Initial values** are zero and empty, as on the fuel keys. They mean
  nothing: every key is `old` until the plugin writes it, and a reader treats
  an `old` or never-written `GLDSTAT` as no ring (brief section 5).
- **`MAPGLIDE` initial `false`.** Every map toggle's initial is its pyEfis
  layer's `default_on`, and that layer is GLIDE5's, so nothing new appears on
  any map from this row alone. GLIDE5 sets the layer's default with Bill's
  look on the glass and changes this initial to match if it is on.
- **No `aux`** on any `GLD*` key. No alert, threshold, colour or default
  value belongs to the block (frozen decision (f)). Alerts are GLIDE-ALRT's
  (brief section 7).

## Frozen decisions

From the ratified block, unchanged except (d), amended by GLIDE-WIND:

- (a) Every key has exactly one writer: the `glide` plugin, except `IAS.Vg`
  (init data) and `MAPGLIDE` (the panel). The display reads the keys and
  never re-derives reach (roadmap section 9, governing rule).
- (b) The ring radials are indexed by **true** bearing, because the map
  draws in true and a magnetic index would rotate with `MAGVAR`. Airport
  bearings are magnetic and bearing-TO, like every bearing on the rose.
- (c) Height is `TALT`, never `ALT`.
- (d) The ring is published only when every input is fresh. There is no
  partial ring, no still-air ring when the wind is unknown, and no last good
  ring held over. One exception, Bill's ruling of 2026-12-20 (GLIDE-WIND,
  fix-gateway#638), which supersedes the no-ring-in-a-turn reading of this
  rule: no still-air ring; in a turn the ring uses WIND2's held wind and
  `GLDSTAT` `0x80` says so. The held wind is the one WIND2 marks with
  `WINDHELD` (ahrs.yaml); there is no age cap on it (Bill, 2026-12-22).
- (e) The list is reachable airports only, nearest first. The engine does not
  filter on runway length; the display dims short runways (NRSTRWY1's rule:
  dim, never hide).
- (f) No alert, threshold, colour or default value belongs to this block.
