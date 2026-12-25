# ArduPlane SITL under the MAVLink plugin (AFC7, AER-5822)

These scripts fly ArduPlane's software-in-the-loop simulator under the real
`mavlink` plugin in the real fixgw server. A netfix client plays the control
head (`APCMD` as `"<seq> VERB"`, and one `MAVREQ*` button write), and a second
MAVLink link plays the pilot's transmitter (mode switch changes the head did
not ask for). They produced the test fixture
`tests/plugins/mavlink/data/arduplane_4.7.2_modes.tlog` and the two logs here.
No X-Plane and no hardware are involved.

`session.py`, `reengage.py` and `disarm.py` drive the AFC7 adapter, which
FGCSRC retired (decision D6, `doc/autopilot_keys.md`): on this tree the
plugin writes no `AP*` key and reads no `APCMD`, so their waits never pass.
They and their logs are the record of AFC7, AFC7a and AFC7b; run them from a
checkout of `dc4f52d` or earlier. `bridge.py`, `trace.py` and the probes do
not depend on the adapter, and the guidance computer's SITL sessions
(`tests/sitl/`) use the bridge.

| File | What it is |
|---|---|
| `bridge.py` | A pty for the plugin's serial port, relayed to SITL's TCP port. Records every message the autopilot sends as a tlog, and with a fifth argument every message the plugin sends. Touching `<out>/ctl/pause` cuts the link both ways. |
| `session.py` | The session: start SITL, the bridge and a private fixgw (`fixgw.server:main`, MAVLINK on, netfix on a free port), then run the sequence below and log every key with its old flag. |
| `cut_fixture.py` | Cuts the recorded `fc.tlog` to the autopilot's own fixed-wing heartbeats, keeping each record's exact wire bytes, optionally between two times. |
| `disarm_probe.py` | A separate SITL instance with no plugin: does a disarmed ArduPlane still drive its control surfaces? |
| `reengage.py` | The session cut short, then three times: the plugin engages GUIDED, the transmitter takes MANUAL, and the flight plan moves on (A), moves at the same instant (B) or is cleared (C). ArduPlane must stay MANUAL. Then D (a new waypoint still moves the plugin's own GUIDED) and E (in MANUAL, ArduPlane refuses a reposition without the mode-change flag). It produced `tests/plugins/mavlink/data/arduplane_4.7.2_reengage.tlog` (AFC7a, AER-5897). |
| `session_4.7.2.log` | The session that made the fixture. |
| `trace.py` | Merges a run's `gcs.tlog` and `fc.tlog`: each mode command the plugin sent, ArduPlane's ack, and each mode change. |
| `reengage_4.7.2.log` | `reengage.py` on the fixed plugin, then `trace.py`: A, B and C stay MANUAL and the plugin sends nothing after each switch; D's new waypoint goes without the mode-change flag; E is refused (`MAV_RESULT_FAILED`). |
| `reengage_4.7.2_dev.log` | The same on the plugin before AFC7a: A and B went back to GUIDED, C to CRUISE. |
| `disarm_probe_4.7.2.txt` | The probe's output. |
| `baro_session.py` | MAVALT1 (AER-6351): turns `BARO` over netfix at four settings on the ground and three in cruise and logs `ALT`, `TALT`, `PALT`, `AIRPRESS`, then engages GUIDED and reads the `DO_REPOSITION` altitude back from the plugin's tlog. Environment hooks point a display at it and grab the screen; the runs are in `doc/evidence/aer-6351-mavlink-alt`. |
| `hacc_probe.py` | ACC2 (AER-6593): no plugin. Reads ArduPlane's GPS and SIM_GPS parameters, logs every `GPS_RAW_INT` for 40 s on the ground, then sets `SIM_GPS1_ACC` to 2.0 m and logs 20 s more, to see where `h_acc` comes from. |
| `hacc_probe_4.7.2.txt` | Its output: `h_acc` is a constant 300 mm, `SIM_GPS1_ACC` (0.3 m) in mm, and follows the parameter to 2000 mm. |
| `disarm.py` | The gateway never arms ArduPlane (AFC7b, AER-5898). P: the pre-arm checks pass with the plugin up, and ArduPlane must stay disarmed until the transmitter arms it. F: in flight in FBWA the transmitter forces a disarm, and ArduPlane must stay disarmed. |
| `disarm_4.7.2.log` | `disarm.py` on the fixed plugin: P and F stay disarmed. `MAVSTATE` reads `DISARMED` in P and `ERROR` in F (FBWA is a mode the plugin has no name for). |
| `disarm_4.7.2_dev.log` | The same on the plugin before AFC7b: the plugin armed ArduPlane 1 s after the pre-arm checks passed in P, and re-armed it 1 s after the disarm in F. |

## Regenerate

```sh
cd tools/mavlink_sitl
B=https://firmware.ardupilot.org/Plane/stable/SITL_x86_64_linux_gnu
curl -sO $B/arduplane && curl -sO $B/firmware-version.txt && chmod +x arduplane
curl -s -o plane.parm https://raw.githubusercontent.com/ArduPilot/ardupilot/fb773567896014da007bca58358704d4a0d8516f/Tools/autotest/models/plane.parm
python3 -m pip install --target deps pymavlink==2.4.42 pyserial==3.5
PYTHONPATH=deps python3 session.py ../.. out
PYTHONPATH=deps python3 cut_fixture.py out/fc.tlog ../../tests/plugins/mavlink/data/arduplane_4.7.2_modes.tlog
PYTHONPATH=deps python3 disarm_probe.py probe
PYTHONPATH=deps python3 reengage.py ../.. re
PYTHONPATH=deps python3 trace.py re
PYTHONPATH=deps python3 baro_session.py ../.. baro
PYTHONPATH=deps python3 hacc_probe.py hacc > hacc_probe_4.7.2.txt
PYTHONPATH=deps python3 disarm.py ../.. da
# <from>: 1 s before "A start" in re/session.log; <to>: the "case A:" line
PYTHONPATH=deps python3 cut_fixture.py re/fc.tlog ../../tests/plugins/mavlink/data/arduplane_4.7.2_reengage.tlog <from> <to>
```

The recording used `firmware-version.txt` `4.7.2-FIRMWARE_VERSION_TYPE_OFFICIAL`
(ArduPilot commit fb773567). The binary, the params, `deps/` and `out/` are not
committed. SITL instances 7 (TCP 5830/5832), 8 (5840), 9 (5850, `hacc_probe.py`) and
10 (5860/5862, `disarm.py`) are used, so two sessions can run on one host. A run takes about two minutes, most of it the
takeoff climb.

## The sequence

1. Wait for the plugin's link, then arm ArduPlane from the transmitter. The
   plugin never arms it (AFC7b, AER-5898). `session_4.7.2.log` was recorded
   before that, when the plugin armed by itself once the pre-arm checks passed.
2. Head: `HDG` (not available), `NAV` (refused, autopilot not engaged).
3. Transmitter: TAKEOFF, climb to 250 m. Head: `AP` (refused: the plugin's
   status is ERROR in a mode it has no name for).
4. Transmitter: CRUISE. Head: `NAV` (GUIDED to `WPLAT`/`WPLON`), `NAV`
   (back to CRUISE), `VS` (not available).
5. Button path: `MAVREQAUTOTUNE` written directly, as
   `buttons/auto-pilot-*.yaml` do. AUTOTUNE.
6. Head: `AP` (MANUAL; `APDISC` latched), `DISC` (acknowledged), `AP`
   (CRUISE).
7. Transmitter: FBWA. Head: `DISC` (refused, status ERROR). Transmitter:
   CRUISE, then MANUAL (`APDISC` latched by a disconnect the head did not
   make). Head: `DISC`, `AP` (CRUISE again, although the plugin last set
   CRUISE itself).
8. Cut the link for 8 s, press `AP` during the cut (refused), restore it.

A second netfix connection rewrites `WPLAT`/`WPLON` every 5 s, as the
flight-plan engine does; without it they go old (50 s tol) and `NAV` is
refused for want of a waypoint.
