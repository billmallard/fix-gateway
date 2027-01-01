# The inner-loop keys (FGC1)

The guidance computer flies the GA modes; an inner loop flies the targets it is
given (`doc/flight_guidance.md` section 3), or, at the attitude level of decision
D9, the pitch and bank it is given (section 3.6). These keys are everything that passes
between them. Bill ruled that the boundary is carried on the bus (decision D1,
fix-gateway#619, 2026-12-18), because the inner loop is a box: today ArduPlane on a
serial link, later perhaps a microcontroller of our own on CAN-FIX.

The keys are in `database/inner_loop.yaml`, which the default `database.yaml`
includes. The grammar, the echo check and the datum offset are in
`src/fixgw/inner_loop.py`. No display reads these keys: they are internal to the
autopilot.

## The keys

| Key | Type | tol (ms) | Writer | Meaning |
|---|---|---|---|---|
| `ILCMD` | str | 0 | the guidance computer (`guidance`, SITLAP1) | One request per write, `"<seq> VERB args"`: `ENG`, `DISENG`, `HDG 241.0 25`, `TRK 180.0 15`, `ALT 8500`, `VS -700 6000`, `IAS 110`. Rewritten at 2 Hz with a new seq while engaged |
| `ILPCMD` | float | 300 | the guidance computer (`guidance`, ATTKEYS1) | The pitch to fly, deg, -30 to +30, nose up positive as `PITCH`, to an inner loop that offers `PATT`. Every 10 Hz cycle while engaged or engaging, before `ILRCMD` (below) |
| `ILRCMD` | float | 300 | the guidance computer (`guidance`, ATTKEYS1) | The bank to fly, deg, -60 to +60, right wing down positive as `ROLL`, to an inner loop that offers `RATT`. Written after `ILPCMD` in the same cycle: the inner loop takes the pair on this write |
| `ILENG` | bool | 1000 | the inner loop | Pitch and roll engaged, each at the level the guidance computer picked, on our commands or targets only |
| `ILLAT` | str | 1000 | the inner loop | The lateral target it is flying, in `ILCMD`'s form, or `""` |
| `ILVERT` | str | 1000 | the inner loop | The vertical target it is flying, in `ILCMD`'s form, or `""` |
| `ILROLL`, `ILPITCH` | float | 1000 | the inner loop | The bank and pitch as flown, deg, after its own limits, so a clip shows, in the sense of `ROLL` and `PITCH`. At attitude level, every cycle it flies, at 10 Hz or faster |
| `ILCAPS` | str | 2000 | the inner loop | What it can fly, comma-separated from `HDG,TRK,ALT,VS,IAS,PATT,RATT` |
| `ILMSG` | str | 2000 | the inner loop | Why it is not flying our targets, or `""`; 64 characters at most |
| `ILAROLL`, `ILAPITCH` | float | 1000 | the inner loop | Its own estimate of the bank and pitch, deg, in the sense of `ROLL` and `PITCH`; never written before its first reading (FGCMON) |
| `ILDATUM` | float | 1000 | the inner loop | How far its datum offset (section 3.1) has drifted since it last stepped, or the last reading is from it, ft; 0 on the pilot's own datum (FGCMON) |
| `ILPEFF` | float | 1000 | the inner loop | The pitch effort it is holding, percent of its pitch servo's travel from the servo's trim position, nose up positive, -100 to 100; never written by an inner loop that cannot sense it (APTRIM1) |

Units at the boundary: headings are **true** (the guidance computer converts the
pilot's magnetic bug with `MAGVAR`); altitudes are the pilot's **indicated**
altitude on `BARO`; a bank limit is more than 0 and at most 60 deg, because a 0 is a
turn ArduPlane flies at 0.3 deg (AFC8, item 1). An inner loop with its own altitude
datum converts with `fixgw.inner_loop.DatumOffset`, a filtered bias that steps only
on a `BARO` change (section 3.1). Its first offset is taken only from readings that
agree within 20 ft over 2 s (SITLAP1: a link's backlog, read in one burst, gave a
first offset hundreds of feet off, and the VS ramp stopped about 320 ft short of
`ALTSEL`); until then the MAVLink role offers no vertical target, so
`ILCAPS` is `HDG,TRK` and `ILMSG` says "No altitude datum yet".

**Command loss** (SITLAP1). The guidance computer rewrites the targets on `ILCMD`
every 0.5 s while engaged. An inner loop that is engaged, or asked to engage, and
hears no `ILCMD` for `COMMAND_LOSS_S` (2 s) disengages itself, with "Commands
stopped" on `ILMSG`: the bench's stand-in for the clutch driver's release when
commands stop (`doc/flight_guidance.md` 9.5).

**The pitch effort** (APTRIM1, section 9.9). `ILPEFF` is what a release would let
go: the guidance computer raises `AP TRIM` from it. The MAVLink role writes
ArduPlane's elevator output (`SERVOn_FUNCTION` 19, the lowest such output, from
`SERVO_OUTPUT_RAW` at 5 Hz) as a percent of its travel from `SERVOn_TRIM` toward
`SERVOn_MAX` or `SERVOn_MIN`, the sign flipped by `SERVOn_REVERSED`, so its sign is
ArduPlane's own, nose up positive. A controller with no output 19 (elevons, a
V-tail) writes none and logs that there is no `AP TRIM`. On an aircraft the same
key carries the pitch servo's current or the strain on its link, scaled to the same
range by whatever senses it (FGCDISC).

**The echo** (section 7.1). `ILVERT` from the MAVLink role is ArduPlane's own
altitude target read back (`GLOBAL_POSITION_INT.alt` + `NAV_CONTROLLER_OUTPUT.alt_error`):
the request when it is within 20 ft of the target sent, else `ALT <ft>`, what it
flies. Nothing in ArduPlane 4.7.2 echoes the heading, so `ILLAT` is the target sent
(`doc/plugins/guidance.md`).

## The attitude keys (ATTKEYS1)

Bill ruled on 2026-12-26 that the seam moves to commanded pitch and bank (`doc/flight_guidance.md`
section 3.6, decision D9), and that the command is a float per axis (D10, card 64651fa7 on
AER-9084: "Two keys: ILPCMD and ILRCMD are minted, (g) is frozen"). ATTX1 flew a first slice on an
`ATT <pitch> <bank>` line on `ILCMD`; ATTKEYS1 retired it for the two keys above.

- **The levels, per axis** (3.6.3). `PATT` and `RATT` in `ILCAPS` are the attitude level on pitch and
  roll; the target words keep their meaning, the whole autopilot's level. `fixgw.inner_loop.levels`
  reads them. The guidance computer picks each axis's level at engage, attitude where offered, and
  holds it: a change of the level offered on an engaged axis, or another inner loop taking the keys,
  is an `AUTO` disconnect, "Inner loop changed", never a hand-over in flight. `TATT` and `YATT` are no
  words until `ILTCMD` and `ILYCMD` exist.
- **The command.** At attitude level the guidance computer writes its own laws' pitch and bank (the
  flight director's) on `ILPCMD`, then `ILRCMD`, every 10 Hz cycle while engaged or engaging. It
  writes them only from a cycle in which each feedback state of those laws (`ROLL`, `PITCH`, `ALT`,
  `VS`; `HEAD` in HDG and `VPATH` while the law reads them; `IAS` while a speed bound is flown, in
  IAS, or while NAV's bank floor is open) was written no more than `LAW_AGE_S` (0.2 s) before, and `TRACK` and
  `TAS` within `ATT_LOSS_S` (1.0 s), measured from the value's own write, not its key's tol. `TRACK`
  is GPS track, which may come at 1 Hz, and `TAS` is a gain (AERO, on fix-gateway#792). The targets
  still go on `ILCMD`, and are still echoed on `ILLAT` and `ILVERT`, so the mode shown is still the
  mode taken; at attitude level the inner loop holds them as its bounds (9.11) and does not fly them.
- **The pair, the age and the release, once** (`fixgw.inner_loop.InnerLoop`, for every
  gateway-hosted provider). It takes the pair on the `ILRCMD` write, with the last good `ILPCMD`
  heard since `ENG`: one that sees only the `ILPCMD` half flies the previous pair. Either key not
  written for `ATT_OLD_S` (0.3 s, the tol) is old: the pair is flown as the last one, "Commands
  old" on `ILMSG`. Either key not written for `ATT_LOSS_S` (1.0 s) lets go of both axes, since `ENG`
  engages them together: "Commands stopped". So the oldest command flown is 1.0 s, the clutch
  driver's timeout (9.5). A write flagged bad or failed is not heard, so it counts as old; the
  database refuses a non-finite one (NANKEY1). `ENG` and `DISENG` drop the pair, so a command from
  before an engage is never flown. Engaged with no command yet, the provider holds the attitude it
  had, for `ATT_LOSS_S` at most: "No attitude command". `COMMAND_LOSS_S` still covers `ILCMD`.
- **The bounds and limits, once** (`fixgw.inner_loop.Bounds`, through `InnerLoop._bounded`;
  `doc/flight_guidance.md` 9.11, ATTBOUND1). Every pair goes through them, on the provider's own
  altitude, vertical speed, heading, track, attitude and TAS: pitch -10 to +15 deg, the bank to
  the lateral target's limit plus 3 deg, and the load-factor bands as a pitch rate on the command.
  A command outside a limit is clipped and said on `ILMSG` ("Command clipped: bank"). The
  altitude, rate, lateral and air-data bounds let go of both axes, with the reason on `ILMSG`:
  "Past selected altitude", "Rate far from target", "Turning away from target", "Air data lost".
- **What it reports.** `ILROLL` and `ILPITCH` are the pair as flown, after its limits, every cycle,
  at 10 Hz or faster: the guidance computer's anti-windup reads them (3.6.4, ATTLAW2).

The providers: the X-Plane inner loop (`xplane_inner`, `src/fixgw/plugins/xplane/inner.py`) offers
`HDG,TRK,ALT,VS,PATT,RATT`, `ILDATUM` 0 (it holds no altitude), and `ILAROLL` and `ILAPITCH` from
X-Plane's own attitude, at `rate_hz` of 10 to 50. The stand-in (`tests/standin_inner_loop.py`) flies
either level, and every mode test in `tests/plugins/guidance/` runs at both. The MAVLink role
offers the target level only until ATTAP1.

**The meanings of three keys changed with ATTKEYS1**, all of whose readers and writers are in
fix-gateway, so they released as one: `ILENG` from "engaged and flying our targets, and only ours";
`ILROLL` and `ILPITCH` from "the bank and pitch the inner loop asks its own controller for". The
meanings are fixed before an ILOOP6 box ships, because a box is a second release unit.

## One writer each

- **The inner loop.** One per process: the first implementation to open takes the
  `IL*` state keys, and a second stays off with `inner loop off: <holder> already
  writes the inner-loop keys`. The live writer is the MAVLink plugin with
  `inner_loop: true` (`src/fixgw/plugins/mavlink/inner_loop.py`). On a simulator
  it may be X-Plane instead (`xplane_inner`, the register's `sim` writer). The stand-in
  (`tests/standin_inner_loop.py`) is the tests' second implementation, with the
  fitted SR22 at the attitude level (`tests/sr22_model.py`). They live
  under `tests/`, outside the writer register's scan and outside `fixgw.sim`, the
  synthetic navigation tier, which imports nothing from the rest of fixgw.
- **`ILCMD`.** The guidance computer only: the `guidance` plugin (SITLAP1,
  fix-gateway#594, `doc/plugins/guidance.md`).
- **`ILPCMD`, `ILRCMD`.** The guidance computer only, `writers: [guidance]`, with no `sim`
  writer: it writes them in the simulator too. Their reader is `xplane` (sim); `mavlink` joins with
  ATTAP1.
- **The autopilot keys.** The same claim holds `AP*` and `FD*` to one source:
  with the guidance computer on, it is that source, and the MAVLink plugin in
  `inner_loop: true` writes no `AP*` key (`doc/flight_guidance.md` section 8).

## Nothing ArduPilot-specific crosses

`tools/check_guidance_imports.py` (in CI) fails if anything under
`src/fixgw/plugins/guidance/`, the interface module or the stand-in imports
pymavlink or the MAVLink plugin, or names a MAVLink command, an ArduPlane mode or an
ArduPilot parameter (`doc/flight_guidance.md` section 3.5).

## The roadmap 9.1 design record

The ratified block is MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 9.1, "Inner-loop
interface" (Bill, D1, fix-gateway#619, 2026-12-18). It is the one home of the contract text; read
it there. ATTSEAM1's amendment for the attitude keys (D10) is MAOS-DESIGN#73. `ILPEFF` and the verdict `APTRIM`
(APTRIM1, D8) have a block of their own, MAOS-DESIGN#70, which merges with fix-gateway#740.
