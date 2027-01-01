# Glide plugin (engine-out glide reach)

`fixgw.plugins.glide` computes how far the aircraft can glide with the engine
out, from the present position, height, wind and terrain. It publishes a ring
of 36 radials for the moving map and a list of the airports still in reach,
nearest first. The design is the GLIDE1 brief, pyEfis
`docs/glide_guidance.md`, sections 1, 2, 5 and 10, ratified by Bill on AER-7991
(2026-12-14). The keys are GLIDE2's (`database/glide.yaml`,
`doc/glide_keys.md`). This is GLIDE3 (fix-gateway#614, AER-8478).

Reach is an estimate for situational awareness, of the same class as the
commercial engine-out functions. It is not an approved function. The
aircraft's POH procedure governs.

It ships off (`GLIDE: false` in `preferences.yaml`). To turn it on, set
`GLIDE: true` in `preferences.yaml.custom`, set `IAS.Vg` (best-glide indicated
airspeed, kt) in `aircraft.ini`, and set the three numbers below. Until all of
these are set, `GLDSTAT` reads NO PERF and nothing is drawn.

## Configuration

`connections/glide.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `glide_ratio` | none | The POH glide ratio, clean, at best glide (10.0 is 10:1) |
| `arrival_height_ft` | none | The height above the ground the glide must keep, and above the field on arrival. One number for the ring and the list (brief section 1.1; D3: no default) |
| `turn_bank_deg` | none | The bank of the turn onto each radial or airport. It sets the height the turn costs |
| `step_nm` | 0.25 | The march's terrain spacing |
| `max_range_nm` | 400 | No radial is marched further |
| `exclude_site_types` | `[H]` | NASR facility types never listed. Heliports, as pyEfis's Direct-To nearest list leaves them out for a fixed-wing aircraft |
| `airports_pack` | from the data root | The airports pack, `<data root>/navdata/current/airports.sqlite` |
| `terrain_dir` | from the data root | The terrain tile tree, `<data root>/terrain/tiles` |

`glide_ratio`, `arrival_height_ft` and `turn_bank_deg` may instead come from
the top-level preferences, as `glide_ratio`, `glide_arrival_height_ft` and
`glide_turn_bank_deg`. That is where makerplane-data's config-pull puts the
aircraft profile (GLIDE4). A value in the connection file wins. A value that
is not a number, a glide ratio of 0 or less, a negative arrival height or a
bank outside 0 to 90 deg is treated as unset.

The data root is the updater's (`fixgw.data_root`): `root:` in
`~/.makerplane/pyefis/data.yaml`, else `~/makerplane-data`. A new pack is read
when the updater installs it, with no restart.

## What it writes

Once a second, and only on the quorum leader. Every `GLD*` key is rewritten
every tick, so when the plugin stops, every key goes `old` within its 3 s
`tol`. A follower computes nothing. The computation keeps no state between
ticks, so a new leader needs nothing handed over.

| Key | Value | Flags |
|---|---|---|
| `GLDSTAT` | The bits below | none |
| `GLDRNG1` .. `GLDRNG36` | Reach along true bearing `(i - 1) * 10` deg, nm | `fail` unless bits `0x01` to `0x20` are all clear |
| `GLDAPTCNT` | Airports listed, 0 to `j` | `fail` as the ring, and while `0x40` is set |
| `GLDAPT<j>`, `GLDAPTBRG<j>`, `GLDAPTDIS<j>`, `GLDAPTARR<j>`, `GLDAPTRWY<j>` | Ident, magnetic bearing-TO, distance (nm), height above the field on arrival (ft), longest runway (ft; 0 when it has none) | `fail` as `GLDAPTCNT`, and on every row past it |

| Bit | Name | Set when |
|---|---|---|
| `0x01` | NO PERF | `glide_ratio`, `arrival_height_ft`, `turn_bank_deg` or `IAS.Vg` unset |
| `0x02` | NO POSITION | `LAT`, `LONG` or `TRACK` old, bad, failed or never written |
| `0x04` | NO HEIGHT | `TALT` the same. There is no fallback to `ALT` |
| `0x08` | NO WIND | `WINDSPD` or `WINDDIR` the same, unless the wind is held (`0x80`). There is no still-air ring |
| `0x10` | NO AIR DATA | `DALT` or `MAGVAR` the same |
| `0x20` | NO TERRAIN | The march needs a tile that is neither installed nor listed as ocean |
| `0x40` | NO AIRPORTS | The airports pack is missing, lacks the `airports` or `runways` table, carries a `pack_meta` kind other than `navdata`, or a query fails. The ring still stands |
| `0x80` | WIND HELD | The ring and the list use the wind WIND2 holds from before a turn (`WINDHELD` true). The ring still stands |

When any of bits `0x02` to `0x10` is set the march does not run, so
NO TERRAIN cannot also be set.

**In a turn the ring stays up, on the held wind** (Bill's ruling of
2026-12-20, card a2bee612 on AER-8478; GLIDE-WIND, fix-gateway#638). It
supersedes the old rule that a flagged wind is no ring in a turn (frozen
decision (d) as first ratified, AER-8468), which lost the ring and the list
for 33.1 s through an 82 deg turn toward the field on the X-Plane bench
(`doc/evidence/aer-8478-glide3-xplane`).

The compute stage's `windTriangle` (WIND2) flags `WINDSPD` and `WINDDIR` bad
above 10 deg of bank, or with the ball out, and for 5 s after. While it does,
it holds the last good wind from before the turn and sets `WINDHELD` true.
The glide plugin computes the ring and the list with that wind and sets
`0x80` WIND HELD. It uses a bad wind only when `WINDSPD` and `WINDDIR` are
bad but not old or failed, and `WINDHELD` is fresh and true. Any other bad
wind is NO WIND, including the computed (phantom) wind WIND2 sends in a turn
with nothing held, from power-on or after a failure (`WINDHELD` false). The
plugin does not track the turn itself: `WINDHELD` is WIND2's state on the
bus.

There is no age cap on the held wind (Bill, 2026-12-22): in an orbit or a
spiral the ring stays on the wind from before the turn for as long as the
turn lasts, and `0x80` tells the pilot so. Wind changes more with altitude
than with time, so if a limit is ever needed it is on the height lost since
the wind was held, and it comes back to Bill as its own ruling
(fix-gateway#638).

A compute config from before GLIDE-WIND (an edited `compute.yaml` that
keeps `output: ["WINDSPD", "WINDDIR"]`) never writes `WINDHELD`, so in a
turn the plugin reads NO WIND, as it did before.

## The computation

Brief section 1.1, step by step (`plugins/glide/reach.py`):

1. **Height.** The glide starts at `TALT`, the GNSS MSL height, never `ALT`.
2. **Air mass.** True airspeed at best glide is `Vg / sqrt(sigma)`. Sigma is
   the ISA density ratio at the density altitude, which is `DALT` moved with
   the height along the descent.
3. **Wind.** `WINDDIR` is magnetic, from, so it is turned to true with
   `MAGVAR` (MAG = TRUE + VAR). Ground speed along a bearing is the
   along-track wind plus `sqrt(TAS^2 - crosswind^2)`. A crosswind of TAS or
   more, or a ground speed of 0 or less, is no reach on that bearing.
4. **Glide over the ground.** `L/D * GS / TAS` feet for each foot of height.
5. **The turn.** First the aircraft turns from `TRACK` to the bearing, at
   `turn_bank_deg`, at its TAS. The turn lasts the angle over the turn rate
   `g tan(bank) / TAS`. Its sink rate is the straight one, `TAS / (L/D)`,
   times `(1 + n^2) / 2` at load factor `n`. The march then starts from the
   present position with that height lost. The turn's displacement and the
   drift during it are left out.
6. **Terrain.** The path is integrated along the great circle in `step_nm`
   steps, with Heun's method, since TAS changes with height. Terrain is sampled
   at every step in one batch. The radial ends where the height above the
   terrain falls to `arrival_height_ft`, interpolated between the two steps
   either side. A ridge therefore ends a radial at its face, within one step,
   and the ground beyond it does not count. Unknown terrain before a radial's
   end is NO TERRAIN for the whole ring.
7. **Airports.** Every airport within the ring's longest radial is tested
   along its own great circle, after its own turn. It is listed when the path
   stays at least the arrival height above the terrain on the way, and reaches
   the field at least the arrival height above `elev_ft`. An airport with no
   elevation in the pack is never listed. `GLDAPTARR<j>` is that height above
   the field. The list is nearest first and is never filtered on runway length
   (frozen decision (e)).

What the model leaves out is the brief's list (section 1.1): wind changing
with height, weight, sideslip, configuration, and sinking air. FHA row GLD-2
carries it.

**Cost.** In the brief's worst case, 12,500 ft above the ground at 12:1, about
25 nm, a tick takes about 50 ms on the sandbox host. The first tick, before
the page cache holds the tiles, took 166 ms.

## The readers

`fixgw/pack_readers.py`, shared with the terrain alert engine since TERR3
(`plugins/glide/packs.py` is the same module under its old name). Neither
reader raises when it is built or queried.

- **Airports** are the ones pyEfis's `WaypointIndex.nearest()` lists, read by
  the same rules, so each `GLDAPT<j>` resolves as a Direct-To target on the
  panel:
  - The pack is the NASR `navdata` pack.
  - The ident is `icao_id`, else the FAA ident. On a pack built before
    `icao_id`, it is the K form of an all-letter three-character FAA ident.
  - The longest runway is of any surface.
  
  `WaypointIndex` on pyEfis `dev` reads no provider airport pack, so neither
  does this plugin. When it does, both change together. A golden file holds
  the two readers to one answer. `tests/plugins/glide/fixtures/golden.json` is
  pyEfis's answer on two fixture packs, generated by `gen_golden.py` beside
  it. pyEfis's `tests/flightplan/test_glide_golden.py` asserts the same file
  from its side. Both repos pin the fixtures' hash.
- **Terrain** is the installed GLO-30 tree. Each tile is mapped read-only as
  a big-endian `>i2` memmap and never decoded, so it shares the page cache
  pyEfis's SVS fills. The plugin's samples are bilinear between the four
  posts round the point, as the SVS samples. (The alert engine reads the
  highest of the four instead, `TerrainSampler.cell_max`, and over a swept
  area, `swept_max`.) A void post (-32768) is unknown.
  
  A tile the tree lacks is open ocean, height 0, only when GLIDE-OCEAN's
  record (`terrain/tiles/.region_ocean.json`) lists it for an installed
  region. Any other missing tile is unknown, so a coastal flight keeps its
  ring over the sea, and a flight off the installed region loses it.

## Two or more gateways

Every node may run the plugin. It writes only on the quorum leader, with the
rule `compute`'s `require_leader` and `fuel` use. It does not write before
the quorum plugin has voted once. There is no switch to write from every node,
because two writers of every `GLD*` key is what leader-only prevents
(Architecture, item 9). Each node needs the packs installed.
