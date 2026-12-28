# Navigator Adapter

The `navigator_adapter` plugin reads an external GPS navigator's RS-232 output
and writes its position and guidance into the database. The panel can then fly
the navigator's course instead of the [[Flight Plan Engine]]: set `GPSSRC` to
`1`.

Plugin reference:
[`doc/plugins/navigator_adapter.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/navigator_adapter.md).

## Turning it on

The plugin ships off. In `preferences.yaml.custom`:

```yaml
enabled:
  NAVIGATOR: true
```

See [[Configuration]].

## Settings

`connections/navigator_adapter.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `port` | none, required (`/dev/ttyUSB0` in the shipped file) | serial device |
| `baud` | `4800` | serial speed |
| `adapter` | none, required (`garmin_nmea` in the shipped file) | which parser to use; an unknown name fails with the list of known ones |
| `cdi_full_scale_nm` | `5.0` | cross-track that gives full CDI deflection; the shipped file suggests `0.3` for a GPS approach |
| `position_slot` | `1` | the position slot written, 1 to 3 (`GPS<n>LAT` and the rest); anything else is a config error |

The one built-in adapter, `garmin_nmea`, reads Garmin Aviation Output 1 and
standard NMEA 0183: `RMC`, `GGA`, `GSA`, `RMB` and `APB`. It needs the
`pynmea2` Python package; without it every line is ignored.

## Keys written

Position goes to the plugin's position slot, `n` = `position_slot`, and
compute's position select copies one slot into `LAT`, `LONG`, `TALT`, `GS`,
`TRACK` and `GPS_FIX_TYPE` (see [[Architecture]] → *The compute plugin*).

| Key | From |
|---|---|
| `GPSnLAT`, `GPSnLONG` | `RMC` (valid fixes) and `GGA` (when there is a fix) |
| `GPSnGS`, `GPSnTRACK` | `RMC`, ground speed and true track |
| `GPSnTALT` | `GGA` altitude (MSL), converted to feet |
| `GPSnFIX_TYPE` | `GGA`, with the 2D/3D mode from the preceding `GSA` |
| `EXTXTK` | `RMB` cross-track, nm, positive right of track (steer left) |
| `EXTCDI` | `-EXTXTK / cdi_full_scale_nm`, clamped to -1..+1 |
| `EXTCRS` | `APB` desired track, degrees magnetic; a true bearing is converted with the `RMC` variation, or dropped if there is none |
| `EXTTF` | `APB` TO/FROM |

The plugin reads no keys and never writes `COURSE`, `CDI` or `XTRACK`; the
`compute` `select` on `GPSSRC` does (see [[Flight Plan Engine]] → *Internal
plan or external navigator*).

## When the navigator goes quiet

A record that says the navigator is `degraded` or `invalid` writes its
position, ground speed, track and `EXT*` keys `bad`, and a `valid` one clears
the flag; the height is also bad below a 3-D fix. The built-in `garmin_nmea` adapter
always says `valid` today. When sentences stop, the keys go
`old` through their `tol`: 2 s for the slot's `LAT`, `LONG`, `GS`, `TRACK`
and `FIX_TYPE`, 5 s for the `EXT*` keys. If the serial port cannot be opened,
or a read fails, the plugin logs the error and stops reading; it does not
reconnect until the gateway restarts.

## Things to know

- **One source per slot.** `gpsd`, `mavlink`, `avionicsduino`, `demo` and
  `xplane` write position slot 1 as shipped too. The first source to start
  takes a slot; another on the same slot logs an error naming the holder and
  writes no position, and this plugin keeps writing its `EXT*` keys. Give
  each receiver its own `position_slot`.
- **The `garmin_gnx375` plugin is this plugin.** It is a config alias with the
  `garmin_nmea` adapter and a 9600 default baud, kept so existing installs work.
  A new install enables `navigator_adapter`; never enable both.
- **The GPS bearing pointer** (`GPSBRG`) is computed from the internal plan's
  `WPLAT`/`WPLON`, not from the navigator.
