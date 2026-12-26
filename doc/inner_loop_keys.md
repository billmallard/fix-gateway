# The inner-loop keys (FGC1)

The guidance computer flies the GA modes; an inner loop flies the targets it is
given (`doc/flight_guidance.md` section 3). These keys are everything that passes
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
| `ILCMD` | str | 0 | the guidance computer (`guidance`, SITLAP1) | One request per write, `"<seq> VERB args"`: `ENG`, `DISENG`, `HDG 241.0 25`, `TRK 180.0 15`, `ALT 8500`, `VS -700 6000`, `IAS 110`. Rewritten at 2 Hz with a new seq while engaged. To an inner loop that offers it, `ATT -2.50 12.00` every 0.1 s (ATTX1, below) |
| `ILENG` | bool | 1000 | the inner loop | Engaged and flying our targets, and only ours |
| `ILLAT` | str | 1000 | the inner loop | The lateral target it is flying, in `ILCMD`'s form, or `""` |
| `ILVERT` | str | 1000 | the inner loop | The vertical target it is flying, in `ILCMD`'s form, or `""` |
| `ILROLL`, `ILPITCH` | float | 1000 | the inner loop | Its commanded bank and pitch, deg, in the sense of `ROLL` and `PITCH` |
| `ILCAPS` | str | 2000 | the inner loop | What it can fly, comma-separated from `HDG,TRK,ALT,VS,IAS,ATT` |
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

## The attitude request (ATTX1)

Bill ruled on 2026-12-26 that the seam moves to commanded pitch and bank (`doc/flight_guidance.md`
section 3.6, decision D9). The first slice adds one request and no key:

- **`ATT <pitch> <bank>`**: the pitch and bank to fly, deg, nose up and right wing down positive
  as `PITCH` and `ROLL`; pitch within 30 deg and bank within 60 deg either way. It is the
  guidance computer's own flight director command.
- **Only to an inner loop that says `ATT` in `ILCAPS`**, every 0.1 s while engaged or engaging.
  The targets still go, and such an inner loop holds and echoes them on `ILLAT` and `ILVERT`
  without flying them. `ILROLL` and `ILPITCH` are the command it is flying.
- **Command loss.** An inner loop flying `ATT` that hears none for `ATT_LOSS_S` (1 s) lets go,
  with "Commands stopped" on `ILMSG`. `COMMAND_LOSS_S` still covers `ILCMD` as a whole.
- **`ATT` is never echoed as a target** and is not in the echo check of section 7.1.

The X-Plane inner loop (`xplane_inner`, `src/fixgw/plugins/xplane/inner.py`) is the first to
offer it: `ILCAPS` `HDG,TRK,ALT,VS,ATT`, `ILDATUM` 0 (it holds no altitude), and `ILAROLL` and
`ILAPITCH` from X-Plane's own attitude. The MAVLink role and the stand-in do not offer it, and
are sent none.

## One writer each

- **The inner loop.** One per process: the first implementation to open takes the
  `IL*` state keys, and a second stays off with `inner loop off: <holder> already
  writes the inner-loop keys`. The live writer is the MAVLink plugin with
  `inner_loop: true` (`src/fixgw/plugins/mavlink/inner_loop.py`). On a simulator
  it may be X-Plane instead (`xplane_inner`, the register's `sim` writer). The stand-in
  (`tests/standin_inner_loop.py`) is the tests' second implementation. It lives
  under `tests/`, outside the writer register's scan and outside `fixgw.sim`, the
  synthetic navigation tier, which imports nothing from the rest of fixgw.
- **`ILCMD`.** The guidance computer only: the `guidance` plugin (SITLAP1,
  fix-gateway#594, `doc/plugins/guidance.md`).
- **The autopilot keys.** The same claim holds `AP*` and `FD*` to one source:
  with the guidance computer on, it is that source, and the MAVLink plugin in
  `inner_loop: true` writes no `AP*` key (`doc/flight_guidance.md` section 8).

## Nothing ArduPilot-specific crosses

`tools/check_guidance_imports.py` (in CI) fails if anything under
`src/fixgw/plugins/guidance/`, the interface module or the stand-in imports
pymavlink or the MAVLink plugin, or names a MAVLink command, an ArduPlane mode or an
ArduPilot parameter (`doc/flight_guidance.md` section 3.5).

## Proposed roadmap 9.1 design-record block

For MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 9.1. The keys do not merge
before it lands.

> **Inner-loop interface (`ILCMD`, `ILENG`, `ILLAT`, `ILVERT`, `ILROLL`, `ILPITCH`,
> `ILCAPS`, `ILMSG`)** -- ratified 2026-12-18 (Bill: decision D1, "D1 yes", recorded
> on fix-gateway#619; the design is fix-gateway `doc/flight_guidance.md` section 3,
> BRF33, fix-gateway#450; FGC1, AER-8479). Mints eight keys, internal to the
> autopilot: the boundary between the guidance computer's mode logic and the inner
> loop that holds attitude and drives the servos.
>
> | Key | Meaning | Writer / derivation |
> |---|---|---|
> | `ILCMD` | `str`, one request per write, `"<seq> VERB args"` (the AFC9 form): `ENG`, `DISENG`, `HDG <deg true> <bank>`, `TRK <deg true> <bank>`, `ALT <ft>`, `VS <fpm> <ft>`, `IAS <kt>`; tol 0 | the guidance computer only (`guidance`, SITLAP1) |
> | `ILENG` | `bool`, engaged and flying the guidance computer's targets, and only those; tol 1000 | the inner loop only: `mavlink` with `inner_loop: true` live, the stand-in (`tests/standin_inner_loop.py`) in tests |
> | `ILLAT`, `ILVERT` | `str`, the lateral and vertical target the inner loop is flying, in `ILCMD`'s form, or `""`; tol 1000 | the inner loop only |
> | `ILROLL`, `ILPITCH` | `float` deg, the bank and pitch the inner loop asks its own controller for, in the sense of `ROLL` and `PITCH`; tol 1000 | the inner loop only |
> | `ILCAPS` | `str`, what the inner loop can fly, comma-separated from `HDG,TRK,ALT,VS,IAS`; tol 2000 | the inner loop only |
> | `ILMSG` | `str`, why the inner loop is not flying the guidance computer's targets, or `""`; tol 2000 | the inner loop only |
>
> **Frozen decisions:** (a) The boundary is bus keys, not an in-process interface,
> so a later inner loop of our own can be a separate box (Bill, D1, fix-gateway#619,
> 2026-12-18). (b) Nothing ArduPilot-specific crosses: no mode name, MAVLink command
> or ArduPilot parameter, and a CI check fails if the guidance computer's code names
> one (BRF33 3.2, 3.5). (c) Headings are true and altitudes are indicated on `BARO`
> at the boundary; an inner loop with a datum of its own converts with a filtered
> offset that steps only on a `BARO` change, never a per-send difference (BRF33 3.1;
> Safety and Compliance review F10). (d) One writer per key, enforced at start: the
> first inner loop to open takes the `IL*` state keys and a second stays off; the
> same claim gives the `AP*` and `FD*` keys to one autopilot source, and the MAVLink
> plugin in its inner-loop role writes no `AP*` key (BRF33 section 8). (e) No display
> reads these keys. (f) The ArduPlane implementation refuses to run while the
> controller has a throttle output: the pilot owns the throttle (BRF33 3.4, 4.7).
> FGC1 counts motor, ignition and starter outputs as throttle outputs too.

## Proposed roadmap 9.1 amendment: `ILPEFF` (APTRIM1)

For the same block. Architecture lands it (ORG-019); the key does not merge before.

> **Amendment, APTRIM1 (fix-gateway#718, AER-8979).** Mints `ILPEFF`, internal to the
> autopilot: the pitch effort the inner loop is holding.
>
> | Key | Meaning | Writer / derivation |
> |---|---|---|
> | `ILPEFF` | `float` %, the pitch effort the inner loop is holding: percent of its pitch servo's travel from the servo's trim position, nose up positive, -100 to 100; tol 1000; never written by an inner loop that cannot sense it | the inner loop only: `mavlink` with `inner_loop: true` (ArduPlane's elevator output, `SERVO_OUTPUT_RAW`, scaled by the output's `MIN`, `TRIM`, `MAX` and `REVERSED`); on an aircraft, the servo's current or link strain on the same scale (FGCDISC) |
>
> **Frozen decisions:** (g) Out-of-trim is sensed, not trimmed away: Bill's decision
> D8, 2026-12-25 (fix-gateway#718), BRF33 section 9.9. The guidance computer reads
> `ILPEFF` and writes the verdict `APTRIM`; the inner loop reports a value, never a
> verdict (as `ILAROLL`, `ILAPITCH`, `ILDATUM`). (h) The sign is the controller's own
> scaled output, nose up positive, so the guidance computer never learns a servo's
> direction or travel.
