# Guidance plugin (the guidance computer, stage 1)

`fixgw.plugins.guidance` flies the GA autopilot modes over a swappable inner
loop. The pilot asks on `APCMD` and sets `HEADBUG`, `ALTSEL` and `VSSEL`, from
the Tessera AUTOPILOT page or the pyEfis autopilot controls. The plugin
decides the modes and sends the inner loop a heading or track at a bank
limit, and an altitude or a vertical speed, on `ILCMD`
(`doc/inner_loop_keys.md`). It writes the autopilot state, flight director and
health keys of `doc/autopilot_keys.md` from what the inner loop reports it is
flying. The design is the BRF33 brief, `doc/flight_guidance.md`. This is
SITLAP1 (fix-gateway#594, AER-8434), its first build row after FGC1.

**Simulators and SITL only.** No servo may be driven through it until the
bench gate of `doc/flight_guidance.md` section 9.10 (row FGCDISC) is passed.
There is no hardware disconnect layer, no clutch-power sense and no envelope
monitor yet.

It ships off (`GUIDANCE: false` in `preferences.yaml`). To fly it:

1. Turn on the MAVLink plugin with `inner_loop: true` and `autopilot: false`
   in `connections/mavlink.yaml`, and `ahrs`, `gps`, `airspeed` and
   `pressure` off: the plugin's monitor must read the EFIS's own sensors,
   not the inner loop's ("Monitor not independent", below).
2. Make the controller's throttle output not a throttle (FGC1 refuses one):
   on SITL, `SERVO3_FUNCTION 1`, a pass-through of the pilot's lever.
3. Set `GUIDANCE: true` in `preferences.yaml.custom`, and turn off any other
   autopilot source: the first to open holds the autopilot keys.

## Configuration

`connections/guidance.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `capture_lag_s` | 5.8 | The inner loop's lag behind a moving altitude target, s, measured per airframe. The capture's tau is twice it. 5.8 is AFC8b's SR22 under ArduPlane SITL |
| `bank_max_deg` | 25 | HDG banks at the lesser of this and a standard-rate turn at `TAS` |
| `standard_rate_dps` | 3 | The standard rate |
| `take_s` | 2.0 | A request the inner loop has not taken in this long is refused |
| `lvl_engages` | true | LVL engages the autopilot when it is off |
| `pilot_disc_s` | 5 | A pilot disconnect's alert clears itself after this |

The bank limit, the capture's lag and overshoot budget, and LVL engaging the
autopilot are safety cues for Bill (decision D5); the defaults are the
brief's proposals.

## The modes

| Request | Shown (`APLAT` / `APVERT`) | Sent to the inner loop | Refused when |
|---|---|---|---|
| `AP`, off | `ROL` / `VS`, `ALT` armed when `ALTSEL` is ahead | `ENG`; `TRK` re-taken until the bank is under 3 deg, then held; `VS` at the current rate to 100 fpm, never past `ALTSEL`; `VSSEL` set to that rate (D2) | the inner loop is not ready; an input of the monitor is invalid or not independent; bank over 45 deg or pitch over 20 deg ("Out of limits: use LVL") |
| `AP`, on | disengaged, `APDISC` `PILOT`; the flight director stays on in the same modes | `DISENG` | never |
| `AP`, off, FD on | the flight director's modes and targets, the capture included (para 27a(6)); `VSSEL` is not touched | `ENG`; the targets of those modes | as `AP`, off |
| `FD`, off (autopilot off) | `FDENG`; `ROL` / `VS` at the current rate to 100 fpm, `VSSEL` set to it, as `AP` engages | nothing | an input of the monitor is invalid ("No attitude: FD not available") |
| `FD`, on (autopilot off) | `FDENG` false, no modes; the bars go old | nothing | never, even with the inner loop silent |
| `FD`, autopilot engaged | unchanged | nothing | always: "FD stays on while AP is engaged" |
| `HDG` | `HDG` | `HDG <bug made true with MAGVAR> <bank limit>`; a bug turned past 180 deg is flown 150 deg ahead the way it moved | neither AP nor FD on; no `HEADBUG` written; no `MAGVAR` |
| `VS` | `VS`, `ALT` armed when `ALTSEL` is ahead | `VS <VSSEL> <ALTSEL, or the end of the range>`; the rate follows `VSSEL` | neither AP nor FD on; `VSSEL` 0 or never written; during a capture |
| capture | `APALTCAP` true, then `ALT`, `APALTREF` = `ALTSEL` | `VS <min(VSSEL, h / tau)> <ALTSEL>`, starting at h < VSSEL * tau, ending within 50 ft at under 200 fpm | |
| `ALT` | `ALT`, `APALTREF` the current altitude to 10 ft | `ALT <that>` | neither AP nor FD on |
| `LVL` | `LVL` / `LVL` | engages if off; `TRK` re-taken until level, then held; `VS 0 <ALT at the press>`, then `ALT` where the vertical speed passes under 100 fpm | (never out of limits) an input of the monitor is invalid or not independent |
| `DISC` | disengaged, `APDISC` `PILOT`; with the alert latched, acknowledges it | `DISENG` | never |

A press of the active mode cancels it: lateral to `ROL`, vertical to the
engage default (`VS` at the current rate). A new `ALTSEL` during a capture
cancels it. `APCAPS` is `AP,FD,LVL,HDG,VS,ALT,DISC` against an inner loop
that offers `HDG,TRK,ALT,VS` (D3, and FGCFD's `FD`), less what the inner loop
does not offer, and `DISC` alone while it is silent.

## The flight director (FGCFD)

`FDENG` is the flight director's own state, not `APENG`'s. With the
autopilot off the guidance computer runs every mode above on its own laws,
asks the inner loop for nothing, and shows a requested mode at once: there
is no inner loop to take it. The bars are those laws' commands toward the
same targets the inner loop would be sent (brief section 5):

- `FDROLL`: the heading or track error times 1 deg per deg, to the bank
  limit. `ROL` commands wings level, then the track held.
- `FDPITCH`: `PITCH` plus the vertical speed error over `TAS`, as a flight
  path angle, to +/-15 deg. The vertical speed wanted is `VSSEL` in `VS`,
  the capture's falling rate, and in `ALT` the height to go over the
  capture's tau, to at most 1,000 fpm.

Without valid attitude, air data or `TAS` the bars are not written, go old
after their 1 s tol, and `APMSG` says "FD: no command". An engage turns the
flight director on. It stays on while the autopilot is engaged, with the
inner loop's commands as its bars, and after any disconnect it stays on in
the modes the autopilot had, its bars from our laws again. `FD` turns it off.
A change of quorum leader turns it off with the autopilot.

## Verification

- **Taken** (brief 7.1). A new mode is shown only once the inner loop echoes
  its target on `ILLAT` or `ILVERT`, and `AP` only once `ILENG` is true too.
  Not taken within `take_s`: refused on `APMSG` ("HDG not taken by the inner
  loop"), the mode before it restored; an engage not taken is disengaged.
  ArduPlane echoes the altitude target but not the heading (below).
- **Flown** (brief 7.2), measured and said, never a disengage: a turn with no
  bank toward the target in 5 s, or the wrong way for 2 s; a heading more
  than 10 deg off for 10 s, once the target has been steady for 10 s (while it
  moves, as NAV's intercept does, a bank toward it is enough: none for 5 s, or
  the wrong way for 2 s, is the mistrack; `monitor.Lateral`); a vertical speed outside 30% or 200 fpm for 10 s
  after 15 s, or the wrong sign for 5 s; an altitude more than 200 ft off for
  5 s; a target that stops echoing for `take_s`; the inner loop's commanded
  roll or pitch (`ILROLL`, `ILPITCH`) more than 10 deg from the flight
  director law's for 3 s (FGCFD). Each is said once on `APMSG`,
  "HDG mistrack: no bank toward the target", and logged. All but the last are
  raised as `AP MISTRACK` (below) while they hold; FGCFD's command comparison
  is said and logged only, and is not yet a CAS line.
- **The monitor's inputs**: `ROLL`, `PITCH`, `TRACK`, `ALT` and `VS`. `AP`,
  `LVL` and every mode change are refused while one is old, bad, failed, or
  seen written only once since it was last invalid (the first-message rule),
  and while the inner loop's plugin (the writer of `ILENG`) also writes one
  ("Monitor not independent: ROLL from the inner loop"). Engaged, a lost
  input is said ("Monitor lost: ROLL"), raises `AP MISTRACK`, and the
  autopilot stays on (brief 7.3). The inner loop's own attitude and datum
  (`ILAROLL`, `ILAPITCH`, `ILDATUM`) lost is "Monitor lost" too.
- **Measured for the record**: each capture's overshoot past `ALTSEL` over
  30 s, and LVL's recovery from when the inner loop took it (the bank and
  pitch then, the worst bank, the slowest roll toward level, the time until
  level held 2 s). They are logged and in the plugin's status.

## The monitors as alerts (FGCMON)

Brief sections 3.1, 4.6, 7.2, 7.3, 9.5 and 9.6. The guidance computer writes
three verdicts and a heartbeat (`database/guidance.yaml`); the CAS plugin
raises its lines from the verdicts (`doc/plugins/cas.md`). The numbers are
the brief's proposals, for decision D5 (`monitor.py`).

| Key | CAS line | Level | Holds while engaged and | Then |
|---|---|---|---|---|
| `APMISTRK` | `AP MISTRACK` | caution, held 5 s | a mistrack above holds, a target is not echoed, or the monitor lost an input | nothing: the pilot decides |
| `APMISCMP` | `AP MISCOMPARE`, `HANDS ON THE CONTROLS` | warning, held 5 s | `ILAROLL` or `ILAPITCH` more than 5 deg from `ROLL` or `PITCH`, or `ILDATUM` over 100 ft, for 2 s | nothing: one of two attitude sources is wrong |
| `APLIMIT` | `AP LIMIT`, `HANDS ON THE CONTROLS` | warning, latched | bank past `bank_max_deg` + 10 deg, or pitch past 20 deg, for 2 s | `AUTO` disengage, and `APHBEAT` stops until the disconnect is acknowledged |

**Recovering** (brief 4.6). LVL, or `AP` engaged outside the envelope (it
engages to 45 deg of bank), starts outside it, and the limit would disengage
the recovery 2 s in. So until the attitude is first inside the envelope, the
envelope monitor tests the trend: bank or pitch 3 deg further from level than
the best reached, for 2 s, or still outside 10 s after the inner loop took
it, is `AP LIMIT`. Then the limit.

**The heartbeat** (brief 9.5). `APHBEAT` is bumped at the end of each 10 Hz
cycle, after the monitors ran; a hung cycle, a lost quorum lead or a stopped
plugin stops it. `AP LIMIT` stops it too, so the clutch driver (row FGCDISC)
drops power even if the inner loop ignores the disengage. A lost input does
not stop it: the monitors ran and raised "Monitor lost" (brief 7.3). It
starts above the count on the bus, so a restarted plugin never repeats one.

## Disengage

`DISC`, and `AP` while engaged, are the pilot's: `APDISC` with `APDISCSRC`
`PILOT`, cleared after `pilot_disc_s`. Everything else is `AUTO` and waits for
`DISC`: the inner loop dropping out (`ILENG` false; `APMSG` is its `ILMSG`,
for example "ArduPlane mode FBWA" or "Commands stopped"), its keys going old
("Inner loop lost"), a change of quorum leader ("Lane change"), an inner
loop found engaged that this computer did not engage, and `AP LIMIT`. The stick's disconnect
switch reaches this plugin only as `ILENG` going false, so it shows as `AUTO`
until FGCDISC carries the switch across the interface.

`ILCMD` carries the targets again every 0.5 s while engaged. An inner loop
that hears nothing for 2 s disengages itself (`COMMAND_LOSS_S`): the
bench's stand-in for the clutch driver's release (brief 9.5).

## ArduPlane as the inner loop, as read in SITLAP1

From ArduPlane 4.7.2 SITL, on its own plane model and through the AFC8b
X-Plane kit (`doc/evidence/aer-8434-sitlap1/`):

- The altitude target ArduPlane flies is `GLOBAL_POSITION_INT.alt` plus
  `NAV_CONTROLLER_OUTPUT.alt_error`; `ILVERT` is that, read back. A
  `GUIDED_CHANGE_ALTITUDE` to 114.93 m read back as 115.05 m, then 114.94 m.
- Nothing echoes the heading: `target_bearing` is the bearing to GUIDED's
  location, and `POSITION_TARGET_GLOBAL_INT` stays at the altitude GUIDED was
  entered at. `ILLAT` is the target sent, so a heading taken and not flown is
  caught by the response check alone.
- With the pilot's throttle (`SERVO3_FUNCTION 1`) ArduPlane holds height on
  pitch alone; `TECS_SPDWEIGHT 0` is the setting that makes TECS do so.

## Two or more gateways

Only the quorum leader reads requests, commands and writes. A follower is
silent. A new leader that finds the inner loop engaged disengages it, `AUTO`
"Lane change" (brief section 2), at least until a hand-over test exists.
