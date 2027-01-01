# Requirements: the gateway's primary flight data path

These are numbered requirements for the part of fix-gateway that carries a primary
flight value to the display: the FIX database (time-to-live, the quality flags, bounds,
non-finite values, writers), the Net-FIX server pyEfis reads it through, and the source
plugins that write attitude, heading, air data and slip into it. They cover the keys
`PITCH`, `ROLL`, `HEAD`, `IAS`, `TAS`, `ALT`, `BARO`, `VS`, `ALAT` and `ROT`.

Each requirement states what the code does on `dev` today and is proved by the tests
that cite its ID. No requirement here changes gateway behaviour. Where the behaviour
is a known weakness, it is written down under "Known gaps" at the end, not as a
requirement, and no test that cites a requirement asserts it.

The hazard assessment these trace to is pyEfis `docs/safety/fha_avionics_stack.md`,
rows GW-1 to GW-7 (section 3.3) and the PFD rows they reach. The modules on this path,
and the rows each carries, are listed in `doc/safety/hazard_paths.yaml`. CI reports the
coverage that requirement-tagged tests achieve on those modules
(`tools/hazard_coverage.py`). The report informs and gates nothing.

## Requirement IDs

Format: `FIXGW-<AREA>-<NNN>`. A test cites the IDs it proves at the start of its
docstring: `"""FIXGW-DB-002 | A displayed key reads old after its tol."""`. One test
may cite several. Safety and Compliance reviews these requirements.

| Area | Module |
|---|---|
| `DB` | `src/fixgw/database.py` |
| `PLG` | `src/fixgw/plugin.py` |
| `NET` | `src/fixgw/plugins/netfix/__init__.py`, `src/fixgw/netfix/wire.py` |
| `CANFIX` | `src/fixgw/plugins/canfix/` |
| `MAV` | `src/fixgw/plugins/mavlink/`, `src/fixgw/airdata.py` |
| `ONSPEED` | `src/fixgw/plugins/onspeed/`, `src/fixgw/airdata.py` |
| `STRATUX` | `src/fixgw/plugins/stratux/` (attitude and air data only), `src/fixgw/airdata.py` |
| `DYNON` | `src/fixgw/plugins/dynon/` |
| `AVDUINO` | `src/fixgw/plugins/avionicsduino/`, `src/fixgw/airdata.py` |
| `GRTEIS` | `src/fixgw/plugins/grand_rapids_eis/`, `src/fixgw/airdata.py` |
| `BNO` | `src/fixgw/plugins/rpi_bno055/` |
| `VWIRE` | `src/fixgw/plugins/rpi_virtualwire/` |
| `BMP` | `src/fixgw/plugins/rpi_bmp085/` |

---

### The FIX database

- **FIXGW-DB-001:** Every read of a key returns its value with five flags: annunciate, old, bad, fail and secfail. A writer sets bad, fail and secfail, with the value or on their own, and each flag it sets reaches every reader; a flag write that changes nothing fires no callback.
- **FIXGW-DB-002:** A key with a time-to-live (`tol`, in milliseconds) above 0 reads old to every reader once more than `tol` has passed since its last value write. A key with `tol` 0 never ages.
- **FIXGW-DB-003:** When a key's `tol` runs out, its callbacks fire, once, within about a second (the database's update pass), whether or not a reader saw the expiry first, so every subscriber is told the key is old.
- **FIXGW-DB-004:** A value write ends the expiry. It does not clear an old flag the writer set itself: that flag holds across the writer's writes until the writer clears it.
- **FIXGW-DB-005:** In the shipped database every key the primary flight display shows has a `tol` above 0, and each one reads old after it. Pilot settings and events (`BARO` among them) have `tol` 0.
- **FIXGW-DB-006:** A value written with its flags is one update: the value and every flag given change together, and the callbacks fire once, after. A flag not given keeps its state. A consumer never sees the new value with the previous flags.
- **FIXGW-DB-007:** A finite value outside a key's `min` or `max` is stored as that bound, never past it.
- **FIXGW-DB-008:** A NaN or an infinity written to a float key, through any writer path, is not stored. The key keeps its last finite value and that value's time stamp, so it also goes old on its `tol`, and it reads bad until a finite value is written. Clearing bad by hand does not end it, and a writer's own bad survives the finite write. The callbacks fire with the bad flag, and one log line marks each episode. `int`, `bool` and `str` keys are unchanged by this rule.
- **FIXGW-DB-009:** A NaN or an infinity written to an aux value (a limit) is not stored. The aux keeps its last value and the key reads bad until that aux is written a finite value or `None`.
- **FIXGW-DB-010:** A value write by one writer clears each flag another value writer of the key set, then applies its own. A flag set by a writer that has never written the value (an injected flag) holds across the value writer's writes. A write from outside any plugin neither clears a flag nor takes the key. The database's own non-finite bad is never cleared by a handover.
- **FIXGW-DB-011:** The first value or flag write to a key by a second writer logs a warning that names the key and both writers; a third writer warns again. Two senders inside one plugin (two CAN-FIX nodes, two Net-FIX clients) are two writers. Aux, annunciate and unattributed writes do not count as writes. A compute write made inside another plugin's callback is compute's.
- **FIXGW-DB-012:** In each shipped gateway configuration, every key has at most one writer.
- **FIXGW-DB-013:** A callback that raises is logged; the remaining callbacks still run, and nothing raises into the writer. A subscriber removed while the callbacks run (a Net-FIX client disconnecting) makes no other callback be skipped.

### The plugin base

- **FIXGW-PLG-001:** When a plugin's thread raises, the error is logged with the plugin's name and the exception, the plugin reports not running, and the rest of the gateway runs on. The keys that plugin wrote then go old on their `tol` (FIXGW-DB-002).

### The Net-FIX server

- **FIXGW-NET-001:** A client subscribed to a key is sent the key's value and all five flags each time the value or any flag changes, the expiry of its `tol` included.
- **FIXGW-NET-002:** A read (`@r`) returns the key's value with all five flags. A read of a key the database does not have returns an error, and the connection stays up.
- **FIXGW-NET-003:** A client's data sentence writes the value and its flags as one update. A flag the sentence omits is written clear. A flag character other than `0` or `1` leaves that flag as it is.
- **FIXGW-NET-004:** A sentence the protocol does not define (a wrong field count, an empty line, a bare `@`, an unknown command) writes nothing, and the connection stays up.
- **FIXGW-NET-005:** A client's own write is not echoed back to it, for that key only: an answer a plugin writes to another key inside the same write reaches the client. When the write leaves the key's flags other than the client sent them, the client is sent the key once, as it now is.
- **FIXGW-NET-006:** Each client's send queue is bounded. A client that stops reading is dropped when its queue fills, and no writer ever blocks on a client.
- **FIXGW-NET-007:** The server listens on one socket for its whole run, so a display that reconnects straight after a close is not refused. Stopping the server releases the port.
- **FIXGW-NET-008:** The shipped configuration listens on the loopback interface only, so no other host on the network can write a key through it.
- **FIXGW-NET-009:** The server's sentence carries the value and each flag, and the client's decoding reads back the same value and flags. A sentence split across two reads, even inside one character, is joined and written once. A sentence that is not UTF-8 is dropped alone.

### CAN-FIX (`canfix`)

- **FIXGW-CANFIX-001:** A parameter frame's annunciate, quality and failure bits are written onto the key with the value, as annunciate, bad and fail, in one update. The next frame with a bit clear clears its flag.
- **FIXGW-CANFIX-002:** A parameter frame missing its value or any of its flag fields, or one that fails to parse, writes nothing and is counted invalid.
- **FIXGW-CANFIX-003:** Each frame's write is attributed to the node that sent it, so two nodes sending one parameter raise the second-writer warning (FIXGW-DB-011). No node is filtered out (gap G2).
- **FIXGW-CANFIX-004:** The shipped two-lane map takes no primary flight value from the bus and sends none, so one lane's attitude is never ingested as the other lane's own.
- **FIXGW-CANFIX-005:** Each primary flight parameter is written to its key, decoded correctly at both ends of its range.

### MAVLink (`mavlink`)

- **FIXGW-MAV-001:** A connect writes no data key. Values from before it age old on their `tol`; the first real message writes the keys.
- **FIXGW-MAV-002:** `HEAD` is magnetic: the autopilot's true heading plus `MAGVAR`, averaged across north without turning to the reciprocal, and kept inside the key's range. Nothing is written to `HEAD` before `MAGVAR` has been written. `HEAD` reads bad while `MAGVAR` is bad or failed.
- **FIXGW-MAV-003:** `ALT` is indicated altitude, from the static pressure and `BARO`, never from GPS. It reads bad while `BARO` is failed or outside 25 to 33 inHg, and when it falls outside the key's range.
- **FIXGW-MAV-004:** `TAS` is the airspeed corrected to the ISA density of the pressure altitude, the static pressure preferred to the GPS height. Nothing is written to `TAS` before an altitude is known.
- **FIXGW-MAV-005:** `ROT` is the turn rate for the bank angle at the true airspeed.
- **FIXGW-MAV-006:** `ROLL`, `PITCH`, `IAS`, `VS` and `ALAT` are converted from the autopilot's units to the keys' (radians to degrees, metres per second to knots and feet per minute, milli-g to g).

### OnSpeed (`onspeed`)

- **FIXGW-ONSPEED-001:** A sentence with a wrong length, a bad checksum, a field that overflows or a grammar the decoder does not know is rejected whole and writes nothing. The first line after the port opens, and a line over the length limit, are discarded.
- **FIXGW-ONSPEED-002:** A port that fails to open or to read sets fail on every key the plugin writes, and the first good frame clears it. A port that is open and silent sets nothing, and the keys go old on their `tol`.
- **FIXGW-ONSPEED-003:** A value outside its key's range is written bad (and stored at the bound), and the next good frame clears it.
- **FIXGW-ONSPEED-004:** `ALT` is indicated altitude, the pressure altitude less the `BARO` offset. It reads bad while `BARO` is bad, failed or outside 25 to 33 inHg, and the plugin writes no `ALT` when the database has no `BARO`.
- **FIXGW-ONSPEED-005:** The plugin writes only `AOA` unless an option turns on attitude, airspeed or altitude, and each option turns on only its own keys.

### Stratux (`stratux`, attitude and air data)

- **FIXGW-STRATUX-001:** A GDL 90 frame whose CRC does not match, or that is short, is dropped, and an attitude message shorter than its layout writes nothing.
- **FIXGW-STRATUX-002:** A field the Stratux sends as invalid is not written, so its key goes old on its `tol`; the valid fields of the same message are still written.
- **FIXGW-STRATUX-003:** With `source` set, datagrams from any other sender are dropped; a `source` that is not an IPv4 address drops every datagram and is logged.
- **FIXGW-STRATUX-004:** Pitch, roll, heading, slip, pressure altitude and vertical speed are scaled from the GDL 90 fields to the keys' units.
- **FIXGW-STRATUX-005:** `ALT` is indicated altitude: the AHRS message's pressure altitude less the `BARO` offset, so compute's `PALT` gives the pressure altitude back. It reads bad while `BARO` is missing, bad, failed or outside 25 to 33 inHg, and then carries the pressure altitude uncorrected.

### Dynon (`dynon`)

- **FIXGW-DYNON-001:** A frame that is not 52 bytes is dropped.
- **FIXGW-DYNON-002:** A serial error is logged and the plugin reads on, and a failed read parses nothing again. A port that does not open ends the plugin with no write.
- **FIXGW-DYNON-003:** The frame's fields are scaled to the keys' units, the status bit routes altitude to `ALT` or `PALT` and turn rate or vertical speed accordingly, and heading goes to `HEAD`.
- **FIXGW-DYNON-004:** Vertical speed is the mean of the last 128 samples, and the mean starts again from the next sample once `VS` has gone old, so no sample from before an outage is in it.

### AvionicsDuino (`avionicsduino`)

- **FIXGW-AVDUINO-001:** A NaN or an infinity in a frame is not written, so the key keeps its last value and goes old on its `tol`.
- **FIXGW-AVDUINO-002:** Every mapped key has a `tol` of at least two of its node's frame periods, so a node that goes quiet takes its own keys old, and only its own, and its next frame brings them back.
- **FIXGW-AVDUINO-003:** An unknown, extended, error or remote frame, or one shorter than its layout, writes nothing, and no frame stops the plugin's thread.
- **FIXGW-AVDUINO-004:** Values are converted to the keys' units (roll radians to degrees, accelerations to g, heading wrapped to 0 to 360, airspeeds to knots), and an optional airspeed smoothing restarts after a gap.
- **FIXGW-AVDUINO-005:** The plugin never writes `BARO`, and it writes `ALT` and `VS` only when its options say so.
- **FIXGW-AVDUINO-006:** `ALT` is read at `BARO`: ID 46's altitude, read at the QNH in the same frame, is moved by the difference of the two settings' offsets. It reads bad, uncorrected, while that QNH is 0 or outside 25 to 33 inHg, or the mapfile row names no `datum`, and bad while `BARO` is missing, bad, failed or outside 25 to 33 inHg. A `datum` on any key but `ALT`, or naming a field the frame does not have, is refused at load.

### Grand Rapids EIS (`grand_rapids_eis`, altitude and baro)

- **FIXGW-GRTEIS-001:** A 4000 or 6000 frame whose checksum does not match, and any frame of the wrong length, writes nothing.
- **FIXGW-GRTEIS-002:** `BARO` is read in hundredths of an inHg, and it is written only when the EIS value moves, so a setting made on the panel holds until the EIS knob moves.
- **FIXGW-GRTEIS-003:** `ALT` is read at `BARO`: the frame's altitude, read at the EIS's own setting in the same frame, is moved by the difference of the two settings' offsets, so it follows a setting made on the panel. It reads bad, uncorrected, while the EIS setting is outside 25 to 33 inHg, and bad while `BARO` is missing, bad, failed or outside 25 to 33 inHg.

### Raspberry Pi BNO055 (`rpi_bno055`)

- **FIXGW-BNO-001:** The pitch offset `PITCHSET` is applied to `PITCH` only while it is not old, bad or failed and is a finite number, and never by more than 10 deg either way, whatever the key's own range. A held offset (`tol` 0) does not go old, and the offset is kept across a restart.
- **FIXGW-BNO-002:** A level sensor reads pitch 0 with no offset, and accelerations are written in g.

### Raspberry Pi virtual wire airspeed (`rpi_virtualwire`)

- **FIXGW-VWIRE-001:** A silent radio writes nothing, so `IAS` goes old on its `tol`, and the next message brings it back. A garbled message, or the sender's no-reading value, writes no `IAS` and flags its warning key.
- **FIXGW-VWIRE-002:** `IAS` is smoothed, 0.8 of the last value and 0.2 of the new one, and the first message after a start, or after `IAS` has gone old, writes its own airspeed.

### Raspberry Pi BMP085 (`rpi_bmp085`, altitude)

- **FIXGW-BMP-001:** The sensor's altitude is smoothed, 0.8 of the last value and 0.2 of the new one, and the first sample after a start is written as it is, corrected by `BARO`.

---

## Known gaps

Behaviour on this path that the hazard assessment would call a weakness. None is a
requirement, and no test that cites a requirement asserts one. Where a test does assert
the behaviour today, it cites no ID, its name starts with the gap, and the gap below
names it, so the fix knows which assertion to turn round. Each gap is for its own
backlog item.

- **G1. A clamped value reads valid.** FIXGW-DB-007 stores an out-of-range value at its bound, and the database sets no flag on it. Only `onspeed` flags it (FIXGW-ONSPEED-003). Asserted by `tests/test_nonfinite_values.py::test_finite_clamping_is_unchanged`.
- **G2. No CAN-FIX node filter.** `canfix/map.yaml` takes a parameter from any node (GW-3). The two-lane map is the shipped answer for two lanes; a single-lane panel with a second sender has only the warning (FIXGW-DB-011).
- **G3. Most sources set no flag on loss.** `canfix` (bus error), `rpi_bno055`, `rpi_bmp085`, `grand_rapids_eis` (serial error) and `avionicsduino` (bus error) end their thread; `mavlink`, `stratux` and `dynon` stop writing. Their keys go old on `tol` only (FIXGW-DB-002). Only `onspeed` sets fail on port loss.
- **G4. Sources that write no validity.** `mavlink`, `stratux`, `dynon`, `avionicsduino`, `rpi_bno055` and `grand_rapids_eis` write their primary flight values clean whatever the sensor's state. `rpi_bno055` puts its calibration status in separate keys, never on the values. `mavlink` writes `IAS` and `TAS` 0, clean, below its minimum airspeed (asserted by `tests/plugins/mavlink/test_mavlink.py::test_gap_g4_below_min_airspeed_ias_tas_and_gs_are_written_0_and_clean`). `mavlink` also keeps applying an old `MAGVAR` to `HEAD` with `HEAD` clean; the variation moves slowly with distance, so the error is small (asserted by `::test_gap_g4_an_old_magvar_leaves_head_good`).
- **G6. `rpi_bmp085` ignores `BARO`'s flags.** A `BARO` that is old, bad or failed still corrects `ALT`, and `ALT` is written clean.
- **G8. `dynon` dies on a malformed field.** A non-numeric field raises in the parser and ends the thread, after earlier keys of that frame are written.
- **G9. `grand_rapids_eis` 2004 frames are not checked.** The checksum rule for the 2004 frame is not published and is not checked, and `BARO` has no plausibility check.
- **G10. Stratux takes attitude from any host by default.** The shipped `connections/stratux.yaml` sets `source: ""`, so once the plugin is loaded it writes `PITCH`, `ROLL`, `HEAD` and `ALT`, clean, from any sender on the network (GW-3). The plugin is off by default. FIXGW-STRATUX-003 states the filter, and does not endorse the empty default.
- **G11. The reference of the Stratux `HEAD` is not recorded.** `writers.yaml` gives `stratux` `HEAD` the datum `unrecorded`: whether the AHRS heading is magnetic or true is not stated by its source. (Split from the old G5, whose `ALT` half ALTDATUM1 closed: FIXGW-STRATUX-005, FIXGW-AVDUINO-006, FIXGW-GRTEIS-003.)
