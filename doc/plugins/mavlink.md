# MAVLink plugin

`fixgw.plugins.mavlink` talks to an ArduPilot (Pixhawk) flight controller over
a serial MAVLink link. It is mainly a GPS, AHRS and air-data source. It also
sends mode commands, and with `autopilot` on it is the autopilot source for
the keys in [`doc/autopilot_keys.md`](../autopilot_keys.md).

## Configuration (`connections/mavlink.yaml`)

| Option | Shipped | What it turns on |
|---|---|---|
| `airspeed` | `true` | `IAS`, from `VFR_HUD` |
| `groundspeed` | `true` | `GS`, from `VFR_HUD` |
| `gps` | `true` | `LAT`, `LONG`, `TALT` and the `GPS_*` quality keys |
| `ahrs` | `true` | attitude, `HEAD`, `TRACK`, `TAS`, `VS`, `AGL`, and `ALT` when `pressure` is on too |
| `accel` | `true` | `ALAT`, `ALONG`, `ANORM`, from `SCALED_IMU`; `ANORM` is the load factor, +1 g level, so the plugin negates ArduPilot's `zacc` (its z axis points down, about -1000 mG level) |
| `pressure` | `true` | `AIRPRESS` and `DIFFAIRPRESS`, from `SCALED_PRESSURE` |
| `pascal_offset` | `2800` | Pa added to the static pressure, a calibration for a sensor that reads the change well but the absolute value poorly |
| `autopilot` | `true` | the autopilot state keys, and `APCMD` requests |

`TAS` is `VFR_HUD`'s airspeed, which ArduPilot reports as indicated, at the
ISA density of the pressure altitude: from `SCALED_PRESSURE` when `pressure`
is on, else the GPS height above MSL. It assumes standard temperature, and
each 10 degC off standard moves the true value about 1.7%. It is not written
until one of those altitudes has arrived. `ROT` is computed from the same
TAS.

With `ahrs` off the plugin owns no attitude or altitude key, so another source
can (AER-6068).

## Altitude

| Key | From | Meaning |
|---|---|---|
| `ALT` | `SCALED_PRESSURE.press_abs` plus `pascal_offset`, and `BARO` | indicated altitude, what the altimeter tape draws |
| `TALT` | `GPS_RAW_INT.alt` | true altitude: the GPS receiver's height above MSL; bad below a 3-D fix |
| `AGL` | `GLOBAL_POSITION_INT.relative_alt` | height above the autopilot's home |
| `AIRPRESS` | `SCALED_PRESSURE.press_abs` plus `pascal_offset` | static pressure, Pa |

`ALT` is the ISA pressure altitude of the static pressure, read against the
altimeter setting the way an altimeter's setting window shifts its scale:

    ALT = pressure_altitude_ft(AIRPRESS) - baro_offset_ft(BARO)

Both functions are in `fixgw/airdata.py`, and `baro_offset_ft` is the one
compute's `PALT` uses, so `PALT` comes back as the pressure altitude. It
reads 0 ft when `BARO` equals the static pressure. Turning the baro knob moves
`ALT` on the next `SCALED_PRESSURE` (the plugin asks for 5 a second), and
does not move `TALT`.

- **`TALT` is the receiver's height, not the autopilot's.**
  `GLOBAL_POSITION_INT.alt` is ArduPilot's height estimate, and its default
  source is the barometer (`EK3_SRC1_POSZ` = 1, BARO). Cold air or a pressure
  change would read high there and draw the SVS terrain lower than it is, so
  `TALT` comes from `GPS_RAW_INT.alt` whatever `EK3_SRC1_POSZ` is
  (TALTSRC2, fix-gateway#538). It is `bad` in a 2-D fix, as from gpsd. With no
  fix (`fix_type` 0 or 1) the plugin writes no height and marks the last one
  `bad` at once, and pyEfis shows SVS UNAVAIL. A GUIDED reposition still holds
  ArduPlane's own altitude, `GLOBAL_POSITION_INT.alt` (APREPOS1).

- `ALT` is published `bad` while `BARO` is bad, failed or outside 25 to
  33 inHg, or when the value is outside `ALT`'s range. Without the flag the
  database would clamp it to a plausible-looking limit.
- **No pressure, no `ALT`.** With `pressure` off, or before the first
  `SCALED_PRESSURE`, the plugin does not write `ALT`. It never writes the GPS
  height there. Unwritten, `ALT` goes old on its own tol, and the tape shows
  that.
- **`HEAD` is magnetic.** `GLOBAL_POSITION_INT.hdg` is ArduPilot's EKF yaw,
  from true north, so the plugin adds `MAGVAR` (positive west, MAG = TRUE +
  VAR), as every other heading source's key is magnetic (ATTSRC2,
  fix-gateway#724). Until `MAGVAR` is first written, by compute's `magvar` from
  the position or by a simulator, `HEAD` is not written. While `MAGVAR` is bad
  or failed, `HEAD` is bad. An old `MAGVAR` is the last position's variation,
  and is used. Before ATTSRC2 the true heading went on `HEAD` unchanged, off by
  the variation.
- **A connect writes no data key.** `ROLL`, `PITCH`, `HEAD`, `AGL` and `VS`
  are written only from the messages that carry them (`ATTITUDE`,
  `GLOBAL_POSITION_INT`, `VFR_HUD`). Until the first one arrives after a
  reconnect, the values from before it age old on their tol. Before SRC3
  (AER-6542) a connect wrote 0 to each: a wings-level, 0 ft attitude that read
  valid until the first real message.

Before AER-6351 the plugin wrote `GLOBAL_POSITION_INT.alt` into both `ALT` and
`TALT`, so the tape showed GPS height and ignored the baro knob.

## GUIDED and the reposition altitude

A `GUIDED` request (the `NAV` button, or `MAVREQGUIDED`) sends
`MAV_CMD_DO_REPOSITION` to `WPLAT`/`WPLON` in `MAV_FRAME_GLOBAL`, whose
altitude is MSL as ArduPlane estimates it. The plugin sends ArduPlane's own
altitude, the `alt` of the last `GLOBAL_POSITION_INT`, so the autopilot holds
the altitude it is at in its own datum (`doc/flight_guidance.md` 3.1). It does
not send `ALT`, which differs by the baro correction and the temperature
error, and it does not send `TALT`, which may be another receiver's GPS height
(APREPOS1). A GPS height there would order a climb or descent of the
GPS-minus-baro difference.

`GLOBAL_POSITION_INT` is asked for with every option, including the autopilot
source only, since the reposition needs it. If none has arrived in the last
2 s (`OWN_ALT_TIMEOUT`), the plugin sends nothing and writes `No Altitude` to
`MAVMSG`.

Before APREPOS1 the reposition sent `TALT` and wrote `No MSL Altitude` when it
was unusable. The two agreed only while `TALT` was ArduPlane's own
`GLOBAL_POSITION_INT.alt`.
