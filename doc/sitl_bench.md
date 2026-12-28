# The X-Plane bench on our autopilot (SITLBENCH1)

SITLBENCH1 (AER-8757, fix-gateway#662). On the Beelink sim bench, the Tessera's
AP, HDG, NAV, ALT and VS keys drive our guidance computer
(`doc/plugins/guidance.md`), not X-Plane's autopilot. ArduPlane SITL is the inner
loop, flying X-Plane's SR22 through its X-Plane backend, as in SITLAP1 and
SITLNAV1. The difference is that SITL runs as a standing service beside the
bench's own gateway, so no session script is needed.

The pieces live in `tools/sitl_bench/`:

| File | What it is |
|---|---|
| `sitlbench.py` | The service: SITL, the MAVLink bridge to the gateway, the relay, the yield to xplane-bench sessions, and the switch |
| `clutch.py` | The UDP relay between X-Plane, the gateway and SITL, with the servo clutch |
| `xplane_plane.json` | SITL's X-Plane map: the yoke's three ratios and the joystick override, nothing else |
| `sitlbench.parm` | Set over SITL's link after every boot: AFC8b's SR22 rate gains, SITLAP1's pitch-only TECS, `SERVO3_FUNCTION` 1 |
| `sr22.parm` | AFC8b's SR22 file. It is one of SITL's two `--defaults`, with ArduPilot's `plane.parm` |
| `sitlbench.service` | The systemd unit |

## How it fits together

```
X-Plane (10.110.10.167)
  data output (slot 42) -> Beelink udp 49001 = clutch.py
      clutch.py -> DATA -> the bench gateway (udp_in 49011): AOA, row 18
      clutch.py -> DATA -> SITL (udp 49005, the AFC8b binary)
  SITL -> DREF, DSEL, RREF -> 127.0.0.1:49000 = clutch.py
      clutch.py -> the yoke ratios and override_joystick, clutch in only -> X-Plane 49000
  the gateway's RREF subscriptions and writes -> X-Plane 49000, as before
SITL SERIAL0 (tcp 6160) <- sitlbench.py's bridge pty (~/sitlbench/ttyFC) -> the gateway's mavlink plugin (inner_loop)
SITL SERIAL1 (tcp 6162) <- sitlbench.py: parameters, arming
```

**The X-Plane data link.** X-Plane has one network data output target: slot 42 in
`X-Plane.prf`, the "IP of data receiver". The bench points it at the gateway's
udp 49001, and since XPDUP1 the gateway reads only AOA from it (DATA row 18).
Everything else comes over RREF. SITL needs the same DATA stream. The target stays
where it is, and `clutch.py` takes port 49001 while SITL is up. It copies each DATA
packet to the gateway, which the switch moves to `udp_in: 49011`, and to SITL.

**SITL's clock.** SITL keeps its clock by the mission time in DATA row 1. X-Plane
stops that time while paused, and every xplane-bench session starts paused, but
DATA keeps coming. SITL's clock then ran at a quarter of wall time. ArduPlane's
1 Hz heartbeat came 2.6 to 5.2 s apart, older than the inner loop's 1.5 s
(`HOLD_S`), so AP was not offered, and the offer flickered around the release
(ILCAPS2, `doc/evidence/aer-8907-ilcaps2/`). A flight controller's clock never
stops. So the relay sends SITL X-Plane's own time while it moves, and adds wall
time once it has stood for 0.1 s (`clutch.SitlClock`). The gateway's copy is
X-Plane's packet, unchanged.

Nothing on the X-Plane machine changes. An external-controller session still
points slot 42 at its own `data_out` for its launch, and the service has yielded
by then (below). SITL learns X-Plane's address from the first DATA packet's
source, so it sends everything to `127.0.0.1:49000`, which the relay also holds.
`DSEL` and `RREF` go on to X-Plane. `USEL` never does: SITL de-selects every row
it does not use, row 18 among them, and X-Plane would stop sending the gateway
its AOA. The first rehearsal found this.

**The clutch.** The relay passes SITL's yoke writes to X-Plane only while the
clutch is in. The clutch is in while three things hold, each within the last
0.5 s:

- the bus shows the inner loop engaged: `ILENG` true with clean flags;
- the guidance computer's heartbeat moves: `APHBEAT`, bumped at 10 Hz and
  stopped on AP LIMIT;
- SITL is writing the yoke.

The relay reads `ILENG` and `APHBEAT` over netfix at 20 Hz. When the clutch
comes out, the relay writes `override_joystick` 0, so X-Plane reads the pilot's
yoke again at once. The relay also writes 0 when it starts, when it stops, and
from the unit's `ExecStopPost` after any stop, a kill included. Every DREF other
than the yoke's three ratios and the override is dropped, whatever the clutch:
the throttle, the flaps and the rudder pedals stay the pilot's.

This is the bench's stand-in for the clutch driver of `doc/flight_guidance.md`
9.5, and it drops the clutch on the same streams. The guidance heartbeat stopping
is level 1, and SITL's writes stopping is level 2. It also drops on a quiet
gateway, which stops both netfix reads. It is not that design: the heartbeat
comes over netfix, not to a clutch driver directly, and the clutch-power sense of
9.8 has nothing to measure.

## Flying it

**On the ground, and whenever the autopilot is off,** the clutch is out. X-Plane
flies on the pilot's yoke, pedals, throttle and flaps exactly as it does without
SITL. Take off and land by hand as usual.

- **Arming.** The service force-arms ArduPlane once X-Plane's data flows, on the
  ground too, and re-arms it if it disarms. The gateway's inner loop never arms
  (AFC7b) and refuses to engage while ArduPlane is disarmed. Armed is harmless
  here: SITL has no throttle and no surface while the clutch is out. The bridge
  opens to the gateway only once ArduPlane is armed, so AP is never offered
  before it can engage (the second rehearsal, below). It writes every byte it
  passes in full: a short write to the pty keeps the rest for the next one, so
  no MAVLink frame is cut. It drops a backlog only past 64 kB, about 20 s of
  SITL's output with nobody reading.
- **The throttle is the pilot's, always.** The inner loop is pitch-only
  (`doc/flight_guidance.md` 4.7, SITLAP1). ALT holds with pitch alone, and a VS
  climb needs climb power from the pilot, as with a GA autopilot that has no
  autothrottle. **With too little power, ALT holds the height until the speed
  is down to the minimum, then descends at that speed, and says so** (ILALT1,
  Bill's ruling of 2026-12-25). The guidance computer's minimum speed (FGCSPD,
  `doc/flight_guidance.md` 9.7) is 1.3 x the profile's `IAS.Vs`, 84.5 KIAS on
  the bench. There `APSPD` reads 1 (the `AP MIN SPEED` caution) and `APMSG`
  "Min speed: holding 85 kt", under the unchanged `ALT` FMA. ArduPlane's own
  floor sits under it as the backstop (`sr22.parm`): with FGCSPD off, TECS
  holds the height to about 79 KIAS at 8,000 ft and then descends at about
  88, with nothing annunciated. That is what xp3 flew, at the old
  `AIRSPEED_MIN` 49: the height held from 136 to 94 KIAS, and then the
  airplane came down 7,300 ft at 104 KIAS under `ALT 7820`, with only the
  glass's altitude alerter (ALT ALERT) saying so. Set the power.
- **ArduPlane reads its airspeed 11% low at 8,000 ft.** SITL's X-Plane backend
  hands it X-Plane's indicated speed, and SITL's sensor divides that by EAS2TAS
  as if it were true. ArduPlane's airspeed is IAS x sqrt(sigma): 0.888 of
  X-Plane's at 7,790 ft and 0.996 at 810 ft (xp3). The gateway's `IAS` is
  X-Plane's own and is right; only ArduPlane's thresholds move with height.
- **A pause does not stop ArduPlane.** Its clock runs on through an X-Plane
  pause (above), so AP stays offered through the pause and the release. Paused
  with AP engaged, ArduPlane goes on flying an airplane that does not move.
  Nothing has tested that case, so disconnect before you pause.

**In flight:** set HDG SEL and ALT SEL, press AP, then HDG, ALT, VS or NAV on the
Tessera. AP sends ArduPlane to GUIDED, and the clutch goes in about 0.2 s after
`ILENG` reads true. From then on X-Plane takes the yoke from SITL. The yoke cannot
be overpowered: X-Plane ignores the hardware joystick while the override is on.

**Disconnect** with AP on the Tessera (AP while engaged disconnects, and the
panel has no DISC key: brief section 5.7), or DISC on pyEfis's autopilot panel.
A pilot disconnect, a guidance monitor or a lost link all go back to MANUAL.
`ILENG` then reads false, or `APHBEAT` stops, and the clutch comes out within
0.5 s. X-Plane's own autopilot disconnect, on the yoke, does nothing to ours.

**X-Plane's own autopilot stays off while ours is engaged** (XPAPOFF1,
fix-gateway#715). With X-Plane not the autopilot source, the `xplane` plugin
presses X-Plane's `servos_fdir_off` whenever `APENG` reads engaged and X-Plane's
servos or flight director read on: at the engage, and again if either comes back
on, from the sim's cockpit or by itself. A comeback is said on `APMSG`, "X-Plane's
own FD came on: turned off", through the guidance computer
(`fixgw.autopilot.say`). With ours disengaged, X-Plane's autopilot is left alone.
In the `xplane` position none of this runs.

**NAV flies our engine's plan** while `GPSSRC` is 0 (the engine, as the bench's
`state_persist` restores it). With `GPSSRC` 1, NAV flies X-Plane's navigator
(`EXTCRS`). Crossfill is unchanged and only feeds X-Plane's own panel. An edit
made in flight stays held there (`XFMSG` "XP HELD IN FLIGHT", fix-gateway#526).

**With X-Plane not running,** no DATA reaches SITL, the inner loop's keys go old,
and AP is not offered (`APCAPS` "DISC"). When X-Plane comes back, AP is offered
again within a second (the rehearsal, below).

## The switch

Four positions. The gateway's site overlays carry them in lines tagged
`# sitlbench`, which `sitlbench.py install` adds (`sitlbench.py upgrade` adds
the `XPLANE_INNER` line to a bench installed before ATTX1):

| | `ours` | `xplane` | `attitude` | `core` |
|---|---|---|---|---|
| `preferences.yaml.custom` | `GUIDANCE: true`, `MAVLINK: true`, `XPLANE_INNER: false` | all three `false` | `GUIDANCE: true`, `MAVLINK: false`, `XPLANE_INNER: true` | `GUIDANCE: true`, `MAVLINK: false`, `XPLANE_INNER: false` |
| `connections/xplane.yaml.custom` | `udp_in: 49011`, `autopilot: enabled: true`, `commands: false` | `udp_in: 49001`, `autopilot: enabled: true`, `commands: true` | `udp_in: 49001`, `autopilot: enabled: true`, `commands: false` | as in `attitude` |
| the service | the relay, SITL and the bridge running | nothing running | nothing running | the box (`python -m fixgw.ilbox`) running |
| the Tessera's AP keys | our guidance computer | X-Plane's autopilot (the `xplane` plugin's adapter) | our guidance computer | our guidance computer |
| what moves the controls | ArduPlane SITL, through the clutch | X-Plane's autopilot | X-Plane's servos, flying our pitch and bank | our own core, through X-Plane's servo entry, adding to the pilot's yoke |
| the panel's settings in X-Plane | kept in step; VS and speed from the panel only | kept in step both ways | as in `ours` (XPSYNC2) | as in `attitude` |

**The panel's settings reach X-Plane in every position** (XPSYNC1,
fix-gateway#713; XPSYNC2, fix-gateway#776, for `attitude`). `ALTSEL`, `VSSEL`, `IASSEL`, `HEADBUG`, `NAV1CRS`, `NAV2CRS`
and `BARO` are kept in step with X-Plane's dials by the `xplane` plugin's
autopilot adapter. In `ours` and `attitude` it runs with `commands: false`: it reads no
`APCMD`, presses no autopilot command and writes no `AP*` or `FD*` key, so
the guidance computer keeps them. `VSSEL` and `IASSEL` go from the panel to
X-Plane only, and X-Plane's dial is set back to the panel's value if it moves
by itself: on the first live run X-Plane set its own VS dial to -2800 at the
unpause, which a VS press would then have flown (Bill, 2026-12-26). Its only
commands are the heading knob's
steps, which move X-Plane's bug and nothing else. In `ours` X-Plane's
autopilot servos stay off. In `attitude` they are on, flying the flight
director override, and X-Plane flies the written pitch and bank whatever its
own mode (XPB-034), so its dials do not steer the airplane. Until XPSYNC1, `ours` turned the adapter off, and the radios flew
X-Plane's own courses. On 2026-12-25 NAV1 sat at 241 while the glass showed
088.

Switch lines installed before XPSYNC1 have no `commands:` line, and the
service refuses to switch them (`KeyError`). `sitlbench.py upgrade` adds the
line, as does `install` in `xplane`. A gateway from before XPSYNC1 ignores `commands:` and
would run the whole adapter beside the guidance computer, so on such a
gateway `ours` and `attitude` turn the adapter off, as they did before.

**`attitude` (ATTX1; Bill, 2026-12-26).** Our guidance computer with X-Plane's
own servos as its inner loop, at attitude level
(`doc/plugins/guidance.md`, "X-Plane as the inner loop"). There is no SITL, no
relay and no second clock: the gateway talks to X-Plane as in `xplane`. The
pilot's throttle and X-Plane's own trim are live. Bill ruled the same day that
the SITL path is parked, not deleted: `ours` stays for comparison flights.

**`core` (ILOOP2, fix-gateway#721).** Our guidance computer with our own inner loop: the box,
`fixgw.ilbox`, a process the service runs beside the gateway, over its netfix (`doc/own_inner_loop.md`,
"As built"). It turns X-Plane's servos off, sets `override_autopilot` and writes its core's elevator
and aileron to X-Plane's servo ratios, which add to the pilot's yoke (XPB-036): the pilot can always
overpower it, and a yoke held off centre freezes its integrators. X-Plane's trim stays where the
pilot left it; the core flies against that force and `AP TRIM` reads it (`ILPEFF`). The box builds
its core with the Beelink's `cc` into `~/sitlbench/ilcore` and logs to `~/sitlbench/run/box.log`,
with X-Plane's frame gaps every minute. It lets go before the service applies any other position,
and the service starts it again if it stops by itself. Across netfix the guidance computer reads no
attribute off the box, so it flies its default capture lag (5.8 s) in `core`.

`xplane` is the bench exactly as it was before SITLBENCH1. The MAVLink overlay
(`connections/mavlink.yaml.custom`, the inner loop on `~/sitlbench/ttyFC`) is
loaded only while `MAVLINK` is on.

To flip it:

```sh
~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch xplane   # X-Plane's autopilot
~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch ours     # ours, on ArduPlane SITL
~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch attitude # ours, on X-Plane's servos
~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch core     # ours, on our own core
~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py status
```

The service applies the choice within a second. Each change rewrites the tagged
lines and checks them through the gateway's own config loader. A file that would
not load as the position wants is put back as it was. Then fixgw restarts under
the bench lock. pyEfis reconnects by itself: after a bare fixgw restart on
2026-12-23, both of its netfix sockets were on the new gateway within 25 s. With the service stopped,
`switch` applies the `xplane` lines itself (for `ours` and `core`, which need the service) or the
position's own. Stopping the service
(`sudo systemctl stop sitlbench`) also puts the bench on `xplane`.

The switch back to X-Plane's autopilot is kept for comparison flights until Bill
rules it can go. Retiring the `xplane` plugin's autopilot adapter is a later item.

## Night sessions: the yield and the return

The service polls xplane-bench's `/health` every 5 s. While a session flies
(`flying` set), the bench runs in `xplane` whatever the mode says. The clutch
comes out and SITL stops, which frees 49001 and 49005, and the gateway goes back
to 49001. This happens at the session's launch, minutes before an
external-controller kit checks UDP 49005 at its hold. So a SITLAP1-style kit finds
the port free, and an X-Plane-autopilot session finds the bench as it was. The
service returns to `ours` once no session has flown for 120 s.

- **A dry run on the Beelink** that needs UDP 49000, 49001 or 49005, such as a
  stand-in X-Plane: `touch ~/sitlbench/hold` first. The service yields until the
  file is gone. Remove it when you are done.
- **A session flown on the standing service** (SITLBENCH1's own evidence) is
  listed in `~/sitlbench/flythrough`, one id per line, before it launches. Its
  `controller.data_out` is `10.110.10.241:49001`, the relay.

## Install and start

From a fix-gateway tree on the Beelink, with the AFC8b kit at
`~/bench-scratch/AER-8093`:

```sh
~/pyefis-venv/bin/python tools/sitl_bench/sitlbench.py install   # mode: xplane
sudo systemctl enable --now sitlbench
~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py switch ours
journalctl -u sitlbench -f
```

`install` copies `tools/sitl_bench` to `~/sitlbench/bin`, so a checkout change
never moves the running service. Re-run it after a change there. It also
installs the AFC8b binary and `plane.parm` and checks their md5s, and adds the
tagged lines in the `xplane` position, so the gateway loads exactly what it
loaded before. It writes the MAVLink overlay and the unit as well.

The binary is ArduPlane 4.7.2's official SITL with one byte changed, so that it
binds UDP 49005, not 49001. The AFC8b kit's README in `~/bench-scratch/AER-8093`
has the details:

```sh
curl -O https://firmware.ardupilot.org/Plane/stable/SITL_x86_64_linux_gnu/arduplane   # fb773567
python3 -c "d=bytearray(open('arduplane','rb').read()); assert d[0x22aa42:0x22aa46]==b'\x68\xbf\x69\xbf'; d[0x22aa44]=0x6d; open('arduplane','wb').write(d)"
md5sum arduplane            # d57c81e3b743e83770d6b1743900766c
curl -O https://raw.githubusercontent.com/ArduPilot/ardupilot/fb773567/Tools/autotest/models/plane.parm
md5sum plane.parm           # d21b9a1770cdff915b735a590e03f9ca
```

SITL runs as instance 40 (TCP 6160 and 6162), apart from the session kits'
instances 23 and 24, with its working directory at `~/sitlbench/run`.
`~/sitlbench/status.json` and `~/sitlbench/clutch.json` hold the service's and
the clutch's state, updated each second. `clutch.json` holds the counts of what
passed and what was held or dropped, and the last 20 clutch events.

## Evidence

`doc/evidence/aer-8757-sitlbench1/README.md`.
