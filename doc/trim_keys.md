# Trim keys

`TRIMP`, `TRIMR` and `TRIMY` (`database/trims.yaml`) say where the trim is:
pitch, roll and yaw. Each one is a **measured position**, the value a trim
indicator shows. None of them is a request (TRIMSRC1, fix-gateway#722).

## Meaning, sign and range

| Key | Axis | Positive | Range |
|---|---|---|---|
| `TRIMP` | pitch (elevator trim) | nose up | -100 to 100 |
| `TRIMR` | roll (aileron trim) | right wing down | -100 to 100 |
| `TRIMY` | yaw (rudder trim) | nose right | -100 to 100 |

The unit is percent of the travel from neutral to the stop on that side.
0 is neutral, and -100 and 100 are the two stops. With uneven stops (more
nose-up travel than nose-down, say), 100 is still the stop, never a fixed
angle. This is CAN-FIX's *Trim Control Position* (786, 787 and 788): percent,
-100 to 100. CAN-FIX also has a *Trim Position* (898 to 900), the surface
angle in degrees. That is a different quantity, and these keys do not carry
it.

A writer holds the keys old while it has no fresh measurement, and writes
them failed when the measurement is not a number. A display shows old or
failed trim as such, never as a frozen pointer.

Each key names its sources in `database/trims.yaml`: `xplane`, `mavlink`,
`canfix` and `rpi_mcp3008` (AER-9166). Until one of them writes a key, it
reads old, so a gateway with no trim writer gives a trim indicator nothing
to show, not a valid pointer at neutral. A write from anything else, the
panel's trim buttons included, is stored but leaves the key old if it was,
and cannot clear an old, bad or fail flag a source set. A writer that stops
without setting old is still not caught: the keys have no `tol`, because the
mavlink plugin's TRIM mode writes them only on change.

## The takeoff range

Each key carries two aux, `takeoffLow` and `takeoffHigh`: the takeoff trim
range, on the key's own scale (TRIMIND1, pyEfis#1019). They are aircraft
data, set from the aircraft profile (the configurator writes
`TRIMP.takeoffLow` and `TRIMP.takeoffHigh` into `aircraft.ini`), as the
V-speeds are on `IAS`. Nothing ships a value. Unset, pyEfis's trim indicator
draws no takeoff band. No engine reads them.

## Writers

- **`xplane` (the sim bench).** X-Plane is the trim system, and the adapter
  `fixgw.plugins.xplane.trim` is the keys' writer. It reads
  `sim/cockpit2/controls/elevator_trim`, `aileron_trim` and `rudder_trim`.
  Each is a ratio, -1 to 1, written times 100. The signs were checked by
  running each trim stop to stop on the sim bench (fix-gateway#722's PR). The keys are old until X-Plane first answers,
  and old again after a second of silence. The adapter is on unless
  `trim: enabled: false` is set in `connections/xplane.yaml`.
- **`mavlink` without `inner_loop` (legacy).** The plugin writes ArduPlane's
  servo outputs into the keys, and in ArduPlane's MANUAL mode (which it calls
  TRIM) it keeps the trim buttons' setting there and sends it to ArduPlane as
  stick input. While it is loaded, the xplane adapter writes nothing and says
  so once, so each key keeps one writer.
- **`mavlink` with `inner_loop` (the guidance computer's inner loop, FGC1).**
  It writes none of the keys and sends none of them to ArduPlane. Its servo
  outputs are the autopilot's surface commands, not the trim. The effort the
  autopilot is holding is APTRIM1's business (fix-gateway#718).

## The trim buttons are a request

pyEfis's stock trim buttons (`databindings/stock.yaml`, the slider controls
in `includes/trim/`) write `TRIMP`, `TRIMR` and `TRIMY` directly: up and
down by 0.1, and a centre button. A key cannot be both what the pilot asks
for and what the trim measures. The position keeps these names, because
pyEfis's trim gauges read them, and CAN-FIX puts the position and the request
on separate parameters.

The request is a different key. CAN-FIX names it *Trim Switches* (258, FIX id
`TRIMSW`): up, down and centre bits per axis, which is what the stock buttons
mean. fix-gateway has no `TRIMSW` key yet. Until the buttons move to it (a
follow-up for pyEfis, the xplane adapter and the mavlink plugin), this is what
they do:

- **Beside X-Plane:** a press changes the key for at most one reply interval
  (0.1 s at the shipped `dataref_hz`). Then the sim's next reply writes the
  sim's trim back. Nothing reaches the sim. Trim with the sim's own trim
  controls. While the sim is silent the adapter holds the key old, and a
  press does not clear that: the value changes, the key stays old.
- **With no trim writer at all:** a press stores the value, and the key
  stays old.
- **Beside the legacy mavlink plugin:** as before. The setting is the stick
  input it sends in TRIM mode. The key reads old until the plugin itself
  first writes it.

## A real trim position sensor

A sensor on the aircraft feeds the same keys in the same units. It is
calibrated so that 0 is neutral and each stop is 100 on its own side.

- **On CAN-FIX:** a trim node (a servo with a position potentiometer, for
  example) sends parameters 786 to 788. A `config/canfix/map.yaml` input then
  maps each onto its key. That makes `canfix` a live writer in
  `src/fixgw/database/writers.yaml`, and the sim's writer stays in the `sim`
  column, standing in for it on the bench.
- **On an analog input** (the `rpi_mcp3008` plugin, for example): the input
  plugin scales the voltage between the measured stops onto -100 to 100.

A writer on any other plugin must be added to the keys' `sources`, or
the keys stay old. Either way the writer holds the key old when the sensor
goes quiet. A sensor
that cannot see its stops cannot give percent of travel, and must not write
these keys.
