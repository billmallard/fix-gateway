# Architecture — how it works

FIX-Gateway is deliberately simple: **one in-memory database in the middle, and
plugins around the edge.** Everything else follows from that.

```
        ┌──────────────── plugins load from the config file ────────────────┐
        │                                                                    │
   source plugins                     THE DATABASE                     consumer plugins
   (write keys) ───────────▶   key → value + quality + aux   ───────────▶  (read / subscribe)
                                    │      ▲                                  │
                                    │      └── compute plugin derives         │
                                    └────────  new keys from existing ones ───┘
```

There is no message routing to configure, no wiring between plugins. A plugin
only ever talks to **the database**; the database notifies whoever is
interested.

## 1. The database in the middle

The heart of FIX-Gateway is a single process-wide database of **items**, one per
aircraft data point (`IAS`, `ALT`, `OILP1`, `NAV1CRS`, …). Each item carries far
more than a number — see **[[The FIX Database]]** for the full model — but the
essentials are:

- a **typed, bounded value** (float / int / bool / str, clamped to min/max);
- **quality flags** — `old` (stale), `bad` (suspect), `fail` (do not use),
  `secfail` (redundant source failed);
- a **tolerance (`tol`) timer** — if nobody writes the item within its window,
  it is automatically marked **`old`**. This is how a display knows a sensor
  went quiet without any explicit "sensor lost" message;
- **aux values** — named side-parameters (e.g. `IAS` carries `Vs`, `Vno`, `Vne`;
  a gauge carries `lowWarn`/`highAlarm`) that drive instrument arcs and bands.

Writing a value updates the timestamp (clearing `old`) and **notifies every
registered callback synchronously**. That callback mechanism is the entire
event system: consumers subscribe, `compute` functions recompute, the network
plugin pushes updates to clients.

## 2. Plugins around the edge

A **plugin** is a Python class (`Plugin`, extending `plugin.PluginBase`) that the
server loads at startup based on the config. It gets a clean API to the
database and does one job:

| Role | Examples | What it does |
|---|---|---|
| **Source** | `xplane`, `gpsd`, `stratux`, `canfix`, `rpi_bno055`, `mavlink` | reads an external protocol/sensor, **writes** keys |
| **Consumer** | `netfix` (to pyEfis/clients), `canfix` (to bus nodes) | **reads/subscribes** and forwards data out |
| **Compute** | `compute` | **derives** keys from other keys (TAS, density altitude, nav-source routing…) |
| **Infrastructure** | `quorum`, `annunciate`, `data_recorder`, `state_persist` | leader election, alerting, logging, persistence |

The lifecycle is minimal: the server calls each plugin's `run()` (which returns
immediately, spawning a thread if it needs one) and later `stop()`. See
**[[Writing a Plugin]]**. Which plugins load, and their settings, is entirely a
config decision — **[[Configuration]]**.

## 3. One key, one writer (the most important rule)

The database is a shared namespace and, by default, **has no source
arbitration**: a write simply overwrites the value and notifies. So if **two
plugins write the same key, they fight** — last-writer-wins, producing a
flickering mix.

> **Enable exactly one source per key.** Running both `xplane` and `stratux`
> attitude, for example, means they overwrite each other. This is the single
> most common integration mistake.

When you genuinely need more than one source for a value, give each source its
own key and choose between them with a `compute` **`select`**, driven by a
selector key — the way `NAVSRC` picks NAV1, NAV2 or GPS (section 4). The chosen
value lands in one canonical key with its source's quality flags.
Deliberate selection, not accidental collision. Position and traffic are
wired this way in the shipped config: each source writes its own numbered
slot, and a select copies one slot into the canonical keys (section 4).

The pilot settings (`ALTSEL`, `VSSEL`, `IASSEL`, `HEADBUG`, `NAV1CRS`,
`NAV2CRS`, `BARO`) are the one exception: the panel and an external device may
both write one, if the device writes only when its own dial moves and holds a
value it was sent until the device shows it. X-Plane's autopilot adapter works
this way ([[X-Plane]]). `src/fixgw/database/writers.yaml` marks these keys
`kind: setting`; a device that simply overwrites the panel's value counts as a
second writer.

For redundant *gateways*, the **`quorum`** plugin elects one leader (`LEADER`)
from the `QVOTE<n>` keys the gateways exchange. Plugins that command
equipment, such as `mavlink` and `canfix` outputs, act only on the leader.

**Two lanes.** `config/two_lane_1.yaml` and `two_lane_2.yaml` are two display
units, each with its own gateway and its own attitude and air-data source, on
one CAN-FIX bus. They use `canfix/two_lane_map.yaml`, which takes no primary
flight value (`PITCH`, `ROLL`, `IAS`, `ALT`, `TAS`, `VS`, `ALAT`, `ROT`,
`AOA`) from the bus. The CAN-FIX input map has no filter on the sending node,
so with the default map a lane that put its own attitude on the bus would
become a second writer of the other lane's `PITCH`. No lane transmits those
values under their parameter ids either. `tests/integration/test_two_lanes.py`
runs both lanes. Known limits, pinned there: if the bus is cut, both lanes see
no peer and both lead; the vote is the node id, not the lane's health; and
nothing tells the pilot that a lane is lost.

## 4. The compute plugin — first-class derived data

`compute` is worth calling out because a lot of avionics "logic" lives there
rather than in a source. It runs small **functions** wired in the config, each
taking input keys and writing an output key, re-running whenever an input
changes. Examples in use:

- `altp` / `altd` — pressure altitude `PALT` from `BARO` and `ALT`, then
  density altitude `DALT` from `PALT` and `OAT`;
- `wrap360` for magnetic ground track (`TRACKM = TRACK + MAGVAR`);
- `magvar` — `MAGVAR`, positive west, from the World Magnetic Model at
  `LAT`/`LONG`, with `MAGMODEL` naming the model in use. It stands aside when
  a simulator supplies the position or another plugin writes `MAGVAR`. A newer
  model from a makerplane-data `magmodel` pack replaces the built-in one;
- `select` — an **EFIS nav-source selector**: `COURSE`/`CDI`/`GSI` = the source
  chosen by `NAVSRC` (0 = NAV1, 1 = NAV2, 2 = GPS), so the display and autopilot
  read one canonical key regardless of which radio is active. A second `select`
  on `GPSSRC` picks the GPS source itself — see **[[Flight Plan Engine]]**.
  A `select` may list a `valid:` key per source: while that source is
  selected and its key reads 0 or is failed, the output fails;
- `select` with a `group:` — copies one whole source slot, values and flags,
  into a block of canonical keys. The **position select** copies slot 1, 2
  or 3 (`GPS1LAT`…, each position source writing the slot its
  `position_slot` names) into `LAT`, `LONG`, `TALT`, `GS`, `TRACK` and the
  `GPS_*` quality keys, so a fix always comes from one receiver. `POSSRC`
  1-3 pins a slot; 0, the default, is automatic: the first healthy slot in
  `priority` order (1, 2, 3), healthy while its `LAT` and `LONG` are good and
  any fix type it writes is 2-D or better, moving off an unhealthy slot at
  once and back to a better one only after it has stayed healthy for
  `settle` (10 s). `POSUSED` is the slot in use; CAS raises GPS SOURCE
  CHANGED, an advisory, on each change, and `state_persist` keeps `POSSRC`.
  The **traffic select** does the same for the `TFC` block, from slot
  `TFS1` (a receiver: `stratux` or `demo`) and `TFS2` (`tfcnet`), on
  `TFCSEL` and `TFCUSED`; a slot is live while its `COUNT` is good, and the
  two sources are never merged. Reference:
  [`doc/position_source.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/position_source.md);
- `wind_triangle` — `WINDSPD`/`WINDDIR` from `GS` along `TRACKM` less `TAS`
  along `HEAD`, then `wind_components` resolves `HWIND`/`XWIND` against
  `HEAD`. A `gate:` sets limits on other keys; the shipped one closes on
  `ROLL` over 10 deg, `ALAT` over 0.05 g (smoothed 2 s), `TAS` under 40 kt or
  `GS` under 10 kt. While it is closed the wind holds its last good value,
  flagged `bad`, and stays `bad` for `settle` (5 s) after it opens;
  `WINDHELD` is true while the held wind is the one published;
- `xpdr_special` — `XPDRSPECIAL` from `XPDRCODE`: 0 none, 1 7500, 2
  7600-7677, 3 7700-7776, 4 7777, with the code's flags.

Because compute functions consume and produce ordinary keys, they compose freely
and can be added without touching any source or consumer. See the compute plugin
doc: [`doc/plugins/compute.rst`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/compute.rst).

## 5. Talking to the outside — NetFIX

Consumers that live in another process (pyEfis, a moving map, a control-head, a
debug client) connect over the **NetFIX ASCII protocol** — a line-based TCP
protocol on port **3490**. A client can read a key, write a key, subscribe to
updates, and query metadata, all over one socket. The server abstracts away
whether a value came from a simulator, a real sensor, or a manual test. Full
details: **[[NetFIX Protocol]]**.

## 6. Two contracts, kept separate

FIX-Gateway is the **runtime flight-data bus** — the values that change *in
flight*. It deliberately does **not** manage *reference* data (terrain, charts,
panel layouts, aircraft-parameter profiles) — that changes on a *cycle*, at the
hangar, and is handled by the separate
[makerplane-data](https://github.com/billmallard/makerplane-data) system. Keeping
the two apart means the thing that updates over WiFi is never in the path of the
thing that runs in the air.

## Where to go next

- **[[The FIX Database]]** — the parameter model in depth
- **[[Configuration]]** — enable plugins, customize for your aircraft
- **[[Plugins]]** — the full ecosystem
- **[[NetFIX Protocol]]** — the network interface
- **[[Writing a Plugin]]** — add your own source or feature
