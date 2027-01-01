# Sim mode and flight mode (SIMLOCK1)

**Status: design record (Architecture, 2026-12-25, AER-8970,
billmallard/fix-gateway#698). Safety and Compliance reviewed it (AER-8987); C1 to C3 applied. Not built.**
It turns AVI-HIL-1 to 4 (MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 8,
written as intent) into one rule at the gateway's plugin load. The build is
SIMLOCK2 (gateway) and SIMLOCK3 (the panel's annunciation).

Bill, 2026-12-25, promoting it: "Yes, design the interlock now, design only. Don't go
overboard on it though." His ruling the same day: "I think it's okay to have physical
flight control movement in the simulation mode. I think that overlap should be expected
and tolerated." Engine controls stay out of sim mode, "but we don't have those at the
moment".

Read on fix-gateway `dev` at `da7b71a`.

## 1. The two cases it is for

Bill judges a running sim connected in real flight "almost impossible"; the nearest
case is a laptop left running X-Plane in the cockpit, on wifi. This record takes that
as given and adds no defence in depth against it. It is sized for two duller cases:

1. **On the ground, the sim commands a real engine.** A sim send has reached a real
   engine port once already (roadmap section 8, AVI-HIL-3, the PR #203 account). The
   warning at `src/fixgw/config/connections/xplane.yaml:389-400` is a different case:
   `send:` rows of 0 close the simulator's own throttle and mixture.
2. **Sim mode is left on after practice,** and the panel comes up next time without
   its real sensors.

## 2. The rule

The gateway runs in one of two modes, **flight** or **sim**, fixed for the life of the
process. Every plugin module has one role, from a table in the gateway:

| Role | Today's modules | Flight mode | Sim mode |
|---|---|---|---|
| `sim_source` | `xplane`, `fgfs`, `demo`, `data_playback`, `test` | not loaded | loaded |
| `engine_output` | none | loaded | not loaded |
| `real_io` | hardware sensors and buses: `canfix`, `mavlink`, `gpsd`, `stratux`, the `rpi_*` and serial instrument plugins, ... | loaded | loaded |
| `internal` | `netfix`, `compute`, `annunciate`, `cas`, `guidance`, `flightplan`, ... | loaded | loaded |

- **Not loaded, not checked at run time.** The test is one line in the load loop
  (`src/fixgw/server.py:390-403`), before `importlib.import_module`. A connection the
  mode refuses is recorded in `load_failures` (`server.py:63`) as
  `not loaded: sim source, flight mode`, so the status page and `status.initialize`
  (`server.py:406`) show it, and it is logged at `CRITICAL` like a failed import. The
  gateway still starts.
- **Flight controls load in both modes** (Bill's ruling). The sim's autopilot may move
  the real stick. `mavlink` and `guidance` load in both modes and the mode does not touch
  them, so **the pilot's disconnect is the same code in both modes** (the APCMD `DISC`
  path and the FGCDISC bench gate, `doc/flight_guidance.md` section 9.10). The mode
  adds nothing to it and removes nothing from it.
- **Engine outputs.** No gateway plugin drives an engine today. The one place that
  could, an ArduPilot controller, already refuses to fly while any servo output is a
  throttle, a motor, the ignition or the starter
  (`src/fixgw/plugins/mavlink/inner_loop.py:36`, `:107-109`). That refusal is a run-time
  check inside a mixed plugin, and it stays. The `engine_output` role exists so that the
  first engine-control plugin has to take a side; its detail waits for that plugin.
- **The transponder: the one other run-time hold.** The CAN-FIX transponder bridge is
  built inside `canfix` (`src/fixgw/plugins/canfix/__init__.py:28`, `:170`), which is
  `real_io` and loads in sim mode, so "not loaded" cannot express it. With
  `transponder: on_can` it sends every valid `XPDRCMD` line to the real transponder
  (`canfix/xpdr.py:165-167`), so a pilot practising 7700 on the ramp would transmit
  it. In sim mode `on_can` does not listen on `XPDRCMD`, and logs once
  ("transponder commands not sent: sim mode"), as the bridge already falls back when
  keys are missing (`xpdr.py:160-164`). It still receives the reported keys, so they
  stay real. `not_on_can` is unchanged: it transmits nothing off the aircraft.
- **Every module has a role.** An architecture test lists every module under
  `src/fixgw/plugins/` and fails when one is missing from the table, so a new sim
  source cannot load in flight mode by being forgotten. Every module is written
  out; `real_io` and `internal` differ only in section 3's default.
- **Real sources load in both modes.** In sim mode the iron bird mixes real and sim
  keys; which source writes a key is the existing one-writer rule
  (`src/fixgw/database/writers.yaml`) and the source selection of roadmap section 9, as
  AVI-HIL-4 asks. The mode adds no per-key choice.

## 3. What sets the mode, and the next power-up

The mode is decided once, before the load loop, from two inputs:

1. `--sim` on the command line: sim mode. Playback (`--playback-start-time`,
   `server.py:338`) implies it.
2. Otherwise, **a configuration that loads at least one `real_io` connection is
   flight mode, and one that loads none is sim mode.** A machine with no real sensors
   or actuators has nothing to protect, so it never fights the interlock. The stock
   configuration is such a machine: it loads `demo` and no hardware
   (`DEMO: true` at `src/fixgw/config/preferences.yaml:95`), and keeps working as a
   sim station, annunciated.

- **No setting persists sim mode on an aircraft.** There is no `mode:` line in
  `default.yaml` or `preferences.yaml.custom`. The shipped unit
  (`extras/extras/fixgateway.service:36`) has no `--sim`, so on a configuration with
  real hardware the next power-up, or any restart by systemd, is flight mode, and any
  sim source still enabled is refused and named on the status page. This is case 2:
  practice ends when the power does.
- **Entering sim mode is a gateway restart**, which the builder does on the ground:
  `systemctl stop` the unit, then start the gateway by hand with `--sim`. No sim unit
  is shipped or documented for an aircraft. An enabled one (`WantedBy=`, as the
  shipped unit has at `extras/extras/fixgateway.service:38-39`) would bring sim mode
  back at every power-up, which is case 2 again. That restart is this record's answer to AVI-HIL-1's
  "enterable only on the ground". No weight-on-wheels switch and no maintenance key:
  nothing in case 1 or 2 needs one, and Bill's judgement rules out the in-flight case.
  This relaxes AVI-HIL-1 (section 6).
- **Leaving sim mode is the same restart without `--sim`.**

## 4. How the display shows sim mode (a proposal for Bill)

One new key, **`SIMMODE`** (bool, 1 = sim mode), written once at startup by the
gateway, beside `GATEWAY_VERSION` (`publish_identity`, `server.py:169-178`). The gateway
is its only writer.

- **With `--sim`, a database file without `SIMMODE` stops the gateway** with a log
  line saying why, so a chosen sim mode never runs unannunciated. In sim mode by the
  no-`real_io` default it is logged instead: a panel whose sensors all arrive over
  netfix must not go dark on an older database. In flight mode a missing key is
  logged and ignored, as `GATEWAY_BUILD` is today (`server.py:175-178`).
- **Version skew.** It is a new key, so no reader sees a new meaning. A pyEfis from
  before SIMLOCK3 shows no annunciation; a gateway from before SIMLOCK2 publishes no
  `SIMMODE`, and the new pyEfis reads a missing key as flight mode. Release order:
  gateway first, then pyEfis; either order is safe in flight mode.
- **Proposed look:** a `SIM` banner on every screen, top centre, white on magenta,
  never dismissable, and no other change to any instrument. Because real and sim keys
  mix in sim mode, the banner marks the whole panel as not for flight rather than
  marking keys one by one (AVI-HIL-2). **The colour, size and place are Bill's call.**

## 5. Today's benches

- **Beelink** (X-Plane, ArduPlane SITL as the inner loop, `doc/sitl_bench.md`): no
  real sensors and no actuators, but its `mavlink` connection to SITL is `real_io` by
  module, so it would come up in flight mode and refuse `xplane`. Its gateway launch
  line gains `--sim` once, and nothing else changes.
- **Pi 5** (real sensors, no sim): flight mode, as it is in effect today. Nothing
  changes. A session that needs X-Plane there starts that gateway with `--sim`.
- **The shared bench to come** (sensor rig, servos and X-Plane together): `--sim`.
- **`--sim` in a unit file is for bench machines only.** On an aircraft only the
  banner would show the mistake.
- **Tests.** Several tests run `main_setup`. The one that flies `demo` through it
  (`tests/test_one_writer.py:19`) loads no `real_io`, so it runs in sim mode by the
  default above and does not change. SIMLOCK2 adds tests for both modes and each
  refusal.

## 6. What this changes in roadmap section 8

Proposed text for section 8, for Elon to apply (the roadmap is outside Architecture's
9.1 write grant):

- **AVI-HIL-1** amended: the mode is chosen at gateway start. With real hardware
  configured it is flight unless started with `--sim`, and sim mode never persists
  across a restart; entering it is a deliberate restart on the ground. A configuration
  with no real hardware is always sim mode. No weight-on-wheels or key interlock (Bill, 2026-12-25).
- **AVI-HIL-2** met by: sim sources are not loaded in flight mode; in sim mode the
  whole panel carries the `SIM` annunciation.
- **AVI-HIL-3** amended: in sim mode flight-control actuators stay live and the sim's
  autopilot may move them (Bill, 2026-12-25); engine outputs are not loaded in sim
  mode. "Every real actuator physically safed during HIL" now applies to engine
  controls only.
- **AVI-HIL-4** met by: the mode is the gateway's, decided at plugin load.

## 7. Out of scope, and the residuals

- Building it (SIMLOCK2, SIMLOCK3); a key switch or squat switch; control-position
  sensors.
- **An external netfix writer** (a bench driver, a laptop script) can write sim values
  in flight mode; netfix is also how displays connect, so the mode cannot refuse it.
  Accepted under Bill's judgement on the in-flight case.
- **`gdl90_out` stays loaded in sim mode.** It sends GDL-90 over UDP to tablets on the
  aircraft's own wifi (`src/fixgw/plugins/gdl90_out/__init__.py:1-5`), not to ATC or
  other aircraft. A tablet on the ramp shows sim ownship without the banner, until the
  next restart. Accepted; SIMLOCK2 may send `DEVICE_NAME` as `MkrPlane SIM` in sim mode.
- **The transponder** is held by section 2's run-time rule (Safety and Compliance,
  AER-8987). SIMLOCK2 tests it: `XPDRCMD CODE 7700` in sim mode sends no 308 frame.
