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

## The attitude keys (ATTSEAM1; proposed, not built)

ATTSEAM1 (fix-gateway#757, `doc/flight_guidance.md` 3.6 and 9.11) moves the command off the `ATT`
line into a float key per axis. **Bill ruled D10 yes on 2026-12-26**; neither key exists until ATTKEYS1 builds them
and retires `ATT`.

| Key | Type | tol (ms) | Writer | Meaning |
|---|---|---|---|---|
| `ILPCMD` | float, deg, -30 to +30 | 300 | the guidance computer | The pitch to fly, nose up positive, as `PITCH`. Written every 10 Hz cycle while engaged or engaging, only from a cycle in which every input the law reads was sampled no more than 0.2 s before (3.6.1), before `ILRCMD` |
| `ILRCMD` | float, deg, -60 to +60 | 300 | the guidance computer | The bank to fly, right wing down positive, as `ROLL`. Written after `ILPCMD`, in the same cycle; a provider takes the pair on this write |

`ILTCMD` (throttle) and `ILYCMD` (yaw) are reserved in prose only, with `ENG T` and `DISENG T`
(`doc/flight_guidance.md` 3.6.2). A per-axis engaged key is minted with `ILTCMD`, not before: with
pitch and roll engaged together it would repeat `ILENG`.

On the existing keys: `ILCMD` keeps `ENG`, `DISENG` and the targets, which at attitude level are
the provider's bounds (`doc/flight_guidance.md` 9.11); `ATT` goes. `ILCAPS` gains `PATT` and `RATT`
(attitude); the target words keep their meaning, the whole-autopilot level. No servo word and no
reserved word is offered (3.6.3). A command older than its tol is flown as the last one,
"Commands old" on `ILMSG`; at `ATT_LOSS_S` (1.0 s) on either key the provider lets go of both
axes, "Commands stopped": the worst-case age flown is 1.0 s.

**Three existing keys change meaning:**

- `ILENG`: from "engaged and flying our targets, and only ours" to "pitch and roll engaged, each at
  the level the guidance computer picked, on our commands or targets only".
- `ILROLL`, `ILPITCH`: from "the bank and pitch the inner loop asks its own controller for" to
  "the bank and pitch as flown, after the provider's limits", so a clip shows. At attitude level
  the provider writes them every cycle it flies, at 10 Hz or faster: the guidance computer's
  anti-windup reads them (`doc/flight_guidance.md` 3.6.4).

Every reader and writer of these keys is in fix-gateway (pyEfis has one doc mention,
`docs/safety/fha_avionics_stack.md`; makerplane-data has none), so the change releases as one and
needs no order. ATTKEYS1 carries the meanings into `src/fixgw/database/writers.yaml` (`ILENG`'s
reader note still says "flying our targets") and `src/fixgw/inner_loop.py`. The meanings are fixed
before an ILOOP6 box ships, because a box is a second release unit.

**Proposed amendment to roadmap 9.1**, for Architecture to land under ORG-019 after D10. The
ratified text is MAOS-DESIGN `main` `docs/AVIONICS_STACK_ROADMAP.md`, the "Inner-loop interface"
block (lines 656-700 at 9b44734); this document keeps no copy of it. The edits:

- the `ILCMD` row: unchanged in its verbs (the ratified row never listed `ATT`); a note that the
  attitude command is not on it;
- the `ILCAPS` row: `PATT,RATT` join `HDG,TRK,ALT,VS,IAS`;
- the `ILENG`, `ILROLL` and `ILPITCH` rows: the meanings above;
- two new rows, `ILPCMD` and `ILRCMD`, each `writers: guidance` only;
- the "Recorded here and not decided" note (1) on command loss, in the guidance-computer block
  (lines 742-751 at 9b44734): it gains the 0.3 s tol and `ATT_LOSS_S` 1.0 s on the two keys;
- a frozen decision (g), in the words of the D10 card, accepted 2026-12-26: "The command is a float per axis
  with a tol, so its age is the database's; an axis is added as a key, never as a field in a line.
  `ILTCMD` and `ILYCMD` are reserved for throttle and yaw (D9, D10)".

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
- **`ILPCMD`, `ILRCMD` (proposed).** The guidance computer only, `writers: [guidance]`, with no
  `sim` writer: it writes them in the simulator too. Their readers are `xplane` (sim) and `mavlink`
  (ATTAP1). ATTKEYS1's register rows say so.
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
it there. ATTSEAM1's proposed amendment is in "The attitude keys" above. `ILPEFF` and the verdict `APTRIM`
(APTRIM1, D8) have a block of their own, MAOS-DESIGN#70, which merges with fix-gateway#740.
