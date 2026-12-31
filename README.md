# FIX-Gateway

**Status:** Open Source — Experimental Amateur-Built Category  
**License:** GPL v2  
**Language:** Python 3  
**Snap:** `fixgateway` on snapcraft.io

[![Coverage](https://raw.githubusercontent.com/billmallard/fix-gateway/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/billmallard/fix-gateway/blob/python-coverage-comment-action-data/htmlcov/index.html)
[![snapcraft.io](https://snapcraft.io/fixgateway/badge.svg)](https://snapcraft.io/fixgateway)
[![Snapcraft Version](https://img.shields.io/snapcraft/v/fixgateway/latest/candidate?label=candidate&color=d5d90d)](https://snapcraft.io/fixgateway)
[![Snapcraft Version](https://img.shields.io/snapcraft/v/fixgateway/latest/beta?label=beta&color=d9870d)](https://snapcraft.io/fixgateway)
[![Snapcraft Version](https://img.shields.io/snapcraft/v/fixgateway/latest/edge?label=edge&color=d90d0d)](https://snapcraft.io/fixgateway)


---

## What This Is

FIX-Gateway is the **central avionics data broker** for the MakerPlane and MAOS avionics ecosystem. It is a Python daemon that maintains a real-time database of named flight parameters and routes data between heterogeneous sources and consumers via a plugin architecture.

Think of it as an avionics middleware bus: any sensor, protocol, or simulator can publish data to one standard parameter namespace, and any display or system can subscribe without knowing where the data came from.

## Test evidence

[testing.aerocommons.org](https://testing.aerocommons.org/) publishes the results of the automated tests CI runs on FIX-Gateway and pyEfis: each requirement, the tests that cite it, their last result, and the hazard assessment the requirements trace to. It is generated from the CI test records of the `dev` branch.

FIX-Gateway's requirement IDs (`FIXGW-<AREA>-<NNN>`, defined in [doc/pfd_path_requirements.md](doc/pfd_path_requirements.md)) cover only the primary flight data path: the FIX database, the Net-FIX server pyEfis reads it through, and the source plugins that write attitude, heading, air data and slip. The rest of the gateway has tests but no requirement IDs yet.

It is evidence, not a certification: no authority has reviewed or approved this software or these tests.

## Architecture

```
[CAN-FIX bus] ─────────────────────────────────┐
[GPS / gpsd] ───────────────────────────────────┤
[Stratux ADS-B] ────────────────────────────────┤
[MAVLink autopilot / MAOS-FCS] ─────────────────┤
[X-Plane / FlightGear simulator] ───────────────┤→ [FIX-Gateway database] ─→ [pyEfis EFIS display]
[RPi IMU (BNO055)] ─────────────────────────────┤                          ─→ [pyAvMap moving map]
[RPi barometer (BMP085)] ───────────────────────┤                          ─→ [NetFIX network clients]
[MGL / Dynon / GrandRapids EGS serial] ─────────┤                          ─→ [CAN-FIX output nodes]
[Compute plugin (derived values)] ──────────────┘
```

## Parameter Database

The central database maps named keys to typed, bounded, toleranced values. Key domains include:

| Domain | Example Keys |
|---|---|
| Navigation | `LAT`, `LONG`, `ALT`, `IAS`, `TAS`, `GS`, `HEAD`, `TRACK`, `CDI` |
| AHRS | `PITCH`, `ROLL`, `YAW`, `ALAT`, `ALONG`, `ANORM` |
| Engine | `TACH1`, `MAP1`, `EGT11`–`EGT16`, `CHT11`–`CHT16`, `OILP1`, `OILT1`, `FUELF1` |
| Control surfaces | `CTLPTCH`, `CTLROLL`, `CTLYAW`, `CTLFLAP`, `CTLATP`, `CTLCOLL` |
| Electrical | `VOLT`, `CURRNT` |
| COM/NAV radios | `COMACTFREQ1`, `COMSTDFREQ1`, `NAV1FREQ`, `NAV1STDFREQ` |
| Trims | `TRIMP`, `TRIMR`, `TRIMY` |
| Autopilot | `APENG`, `APLAT`, `APVERT`, `ALTSEL`, `HEADBUG`, `IASSEL`, `VSSEL` |

Each key has defined type, min/max bounds, units, and a **tolerance (stale data) timer** — if a key is not updated within its tol window it is marked stale, which pyEfis can display as a failure flag.

## Plugin Ecosystem

Input/output plugins currently available:

| Plugin | Description |
|---|---|
| `canfix` | CAN-FIX bus via SocketCAN or MCP2515 |
| `gpsd` | GPS position and ground track from gpsd |
| `stratux` | ADS-B traffic and GPS from Stratux receiver |
| `mavlink` | MAVLink autopilot/FCS data (compatible with MAOS-FCS) |
| `netfix` | TCP/IP network interface for distributed avionics |
| `xplane` | X-Plane 11/12 flight simulator |
| `fgfs` | FlightGear flight simulator |
| `dynon` | Dynon serial protocol |
| `mgl` / `mgl_serial` | MGL Avionics serial protocol |
| `grand_rapids_eis` | Grand Rapids Technologies EIS serial |
| `megasquirt` | MegaSquirt ECU data |
| `rpi_bno055` | Raspberry Pi IMU (attitude) |
| `rpi_bmp085` | Raspberry Pi barometric sensor |
| `rpi_mcp3008` | Raspberry Pi 8-channel SPI ADC |
| `rpi_rotary_encoder` | Rotary encoder inputs (altimeter, heading bugs) |
| `rpi_button` | GPIO button inputs |
| `compute` | Derived value computation (e.g., density altitude, TAS from IAS/OAT/ALT) |
| `data_recorder` | Log all parameters to file |
| `data_playback` | Replay recorded flight data |
| `quorum` | Multi-source data arbitration / voting |
| `annunciate` | Generate warning/caution/advisory annunciations from parameter limits |
| `demo` | A simulated flight, looped, for display testing (needs the `sim` extra) |

## Installation

```bash
git clone https://github.com/makerplane/FIX-Gateway.git fixgw
cd fixgw
make venv
source venv/bin/activate
make init
```

The `demo` plugin, on in the shipped config, flies a simulated flight and
needs the synthetic flight tier, which is an optional extra. Without it the
demo logs that it is not starting and the rest of the gateway runs as normal:
```bash
pip install -e .[sim]
```

Run the server:
```bash
./fixGw.py
```

Run the debug client:
```bash
./fixGwClient.py        # console
./fixGwClient.py --gui  # GUI client
```
Run tests:
```bash
make test
```

Cleanup to remove the virtual environment and test output:
```bash
make clean
```


## Configuration

Configuration files live in `src/fixgw/config/`:

- `default.yaml` — main server config; selects which plugins load
- `database.yaml` — parameter namespace definition
- `database/custom.yaml` — add or override parameters without touching upstream files
- `init_data/custom.ini` — set initial parameter values for your specific aircraft
- `<file>.custom` beside any YAML config file — your changes to that file, laid over it key by key, so updates keep reaching the shipped file ([Configuration](docs/wiki/Configuration.md#site-overlays-custom))

### One writer per key

Every FIX key has exactly one writer. Two writers on one key overwrite each other's values and each other's quality flags. Some keys are written by `compute` in the shipped `compute.yaml` and also by a source plugin, so the owner depends on what is fitted:

| Key | Written by compute (`compute.yaml`) | Also written by | When that box is fitted |
|---|---|---|---|
| `PALT` | derived from the altimeter setting | `dynon` | delete the compute function whose output is `PALT` |
| `FUELQT` | sum of `FUELQ1`..`FUELQ<t>`, the tanks written | `shadin`; `mgl_serial` (a fuel-level channel) | delete the compute function whose output is `FUELQT` |

The gateway checks this at runtime. The first time a second plugin writes a key, it logs `FIX key <KEY> has a second writer: <plugin> now writes it, <plugin> already did` at WARNING, and `database.writers()` lists every key's writers. If that warning names `PALT` or `FUELQT`, the compute function in the table above is still in place.

Navigation keys are different: `COURSE`, `CDI` and `GSI` belong to compute's `NAVSRC` select in every configuration. A navigator or receiver writes the source inputs (`NAV1CRS`, `EXTCRS` and so on), never the canonical key.

## Wiki

The [GitHub wiki](https://github.com/billmallard/fix-gateway/wiki) is generated from `docs/wiki/` by `.github/workflows/wiki-sync.yml` on every merge to `dev`. Edit the pages here, not in the wiki; direct wiki edits are overwritten.

## Important Disclaimer

> FIX-Gateway is developed for Experimental Amateur-Built aircraft use only.  
> It is not FAA-approved avionics software. Aircraft builders are responsible for all integration and safety decisions.
