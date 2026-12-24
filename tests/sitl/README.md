# The SITL harness: an inner loop flown headless, at any hour (FGCCI)

The X-Plane bench flies only at night. This harness flies the autopilot's inner
loop on ArduPlane SITL's own plane model instead: headless, in about five
minutes, in CI on every run and by hand on any Linux x86_64 host. It also flies
the same sequence on the stand-in inner loop. That is the swappability test of
`doc/flight_guidance.md` section 3.5: a check that passes on one inner loop and
fails on the other has found something ArduPilot-specific that leaked across
the interface, or a limit tuned to one airframe.

| File | What it is |
|---|---|
| `guidance_sequence.py` | FGCCI2: the guidance computer's `APCMD` sequence and its checks. It writes only `APCMD` and the pilot's settings, and banks the airplane by hand with the autopilot off |
| `inner_loop_sequence.py` | The sequence and its checks. It writes only `ILCMD` and reads only the `IL*` keys and the EFIS's own keys. `tools/check_guidance_imports.py` fails if it names ArduPilot |
| `standin_bus.py` | The stand-in (`tests/standin_inner_loop.py`) on the real database, on a clock of its own: the whole sequence takes about a second. With `guidance=True`, the guidance computer ticks on the same clock |
| `sitl_bus.py` | ArduPlane SITL behind the real MAVLink plugin (`inner_loop: true`), with a pilot link that takes off and then holds the throttle. With `guidance=True`, the `guidance` plugin runs beside it |
| `pins.json` | The official SITL build (ArduPlane 4.7.2, the build AFC7, AFC8 and SITLAP1 measured) and SITL's `plane.parm`, each with its URL and sha256. Fetched and checked, never committed (section 10) |
| `inner_loop.parm` | Loaded after `plane.parm`: TECS holds height on pitch alone, because the pilot owns the throttle |
| `run.py` | The entry point, for the CI job and by hand |
| `test_inner_loop_sequence.py` | The sequence on the stand-in in the ordinary test run, with planted faults that must fail it |
| `test_guidance_sequence.py` | The same for the guidance sequence, with planted capture-law faults |
| `monitor_sequence.py` | FGCMON: the guidance computer's monitors, each tripped by a fault planted on the EFIS's side (below) |
| `test_monitor_sequence.py` | The monitor sequence on the stand-in, and each monitor removed failing its step |
| `speed_sequence.py` | FGCSPD: two under-speed recoveries through the guidance computer, at the pilot's power, each with a strip (below) |
| `test_speed_sequence.py` | The speed sequence on the stand-in's speed model, and the protection removed failing it |

## The sequence (`inner_loop`)

1. `ENG` with `HDG` and `ALT` at the present heading and altitude: `ILENG` within
   3 s, and `ILLAT` and `ILVERT` echo the targets within 2 s.
2. Roll to a bank and back: `HDG` 90 deg right at a 20 deg limit, then back
   left. For each turn: `ILLAT` echoes it; `ILROLL` goes past 5 deg the right way
   within 3 s; the airplane's `ROLL` goes past 10 deg the right way within 10 s
   and agrees with `ILROLL` in sign; on heading within 5 deg in 60 s; wings level
   within 5 deg in 20 s more; the bank never past 30 deg.
3. A climb rate and back: `VS +500` to 300 ft up, then `VS -500` to the first
   altitude. For each: `ILVERT` echoes it; `VS` past 250 fpm the right way
   within 15 s; at the limit within 50 ft in 120 s; holds it 10 s with `VS`
   under 200 fpm; never past it by more than 100 ft.
4. A descent after a level hold (THR0a): `ALT` at the first altitude for 60 s,
   `ILVERT` echoing it and the airplane within 100 ft of the altitude
   commanded; then `VS -500` to 300 ft below it, with the checks of 3.
5. `DISENG`: `ILENG` false within 3 s, no target held, and `ILMSG` empty.

While engaged, the held targets are sent again at 2 Hz with a new seq, as the
guidance computer does. If the setup fails (no `ILCAPS` offer of HDG, ALT and
VS, the EFIS keys not valid, ArduPlane would not arm or take off), the run is
VOID, never a pass or a fail.

### Known failures

ArduPlane SITL fails step 4's descent: the airplane's `VS` never passes
-250 fpm and it never reaches the lower altitude. That is ArduPlane's limit
as a pitch-only inner loop, not a harness fault. TECS's throttle integrator
winds up while its throttle drives nothing, and a clipped throttle demand
freezes its height demand (THR0, AER-8617; `doc/flight_guidance.md` 4.7).
The descent in step 3 flies only because it follows the climb within seconds.

Bill's ruling (2026-12-22, AER-8680): the check stays in the ArduPlane job as
a known failure, so the gate states the limit and a future inner loop has to
pass it. `KNOWN_FAILURES` in `run.py` lists it by sequence, inner loop and
check. Those checks are reported `known`, with the reason, in the summary and
the step summary, and do not fail the run. If none of an entry's checks fails
(ArduPlane flies the descent after a pin bump, say), the run fails until the
entry is removed. Any other failure in the same segment still fails the run.

## The guidance sequence (`guidance`, FGCCI2)

The pilot's side of SITLAP1's bench session, with the `guidance` plugin on the
bus: the sequence presses on `APCMD` and sets `HEADBUG`, `ALTSEL` and `VSSEL`,
as the Tessera AUTOPILOT page and the pyEfis controls do. It never writes
`ILCMD`.

1. `AP`: `APENG` within 3 s, in `ROL` and `VS`, `VSSEL` the rate to 100 fpm,
   `APVERTARM` `ALT` only when `ALTSEL` lies ahead, `FDENG` with it (4.2, D2).
2. `HDG`, the bug 90 deg right and then 120 deg left: `APLAT` `HDG` within
   3 s; `ILLAT` the bug, true; a bank toward it of half the limit within 5 s;
   on heading within 5 deg, wings level, in 90 s; the bank never past the
   limit by 5 deg; the heading held within 5 deg for 10 s (4.3, 7.2).
3. `ALT` pressed 20 s into a `VS` -500 descent from cruise power: `VS` within
   200 fpm of -500 in 15 s; `APALTREF` the altitude at the press to 10 ft,
   not `ALTSEL`; nothing armed; levelled under 200 fpm in 30 s; held within
   100 ft for 20 s (4.4, 7.2).
4. `VS` +500 to an `ALTSEL` 500 ft up, on the pilot's climb power (75%):
   `ALT` armed; `VS` within 200 fpm of 500 in 15 s; the capture (`APALTCAP`) starting 0.75 to 1.25 times
   |r| tau below `ALTSEL`, tau 11.6 s (`capture_lag_s` 5.8); `APVERT` `VS`
   through it; then `ALT` with `APALTREF` = `ALTSEL` in 120 s; the rate
   commanded on `ILVERT` falling below 400 fpm; the inner loop's target never
   past `ALTSEL` by more than 20 ft; the overshoot within 50 ft, watched for
   30 s more (4.4). The pilot sets cruise power again at the capture.
5. `LVL` from a bank: `DISC`, the pilot banks right past 30 deg by hand,
   `LVL`: engaged in `LVL` on both axes within 3 s; level (bank under 3 deg,
   `VS` under 200 fpm) in 30 s; the bank never 10 deg past where it was
   when `LVL` was taken; `LVL` still shown 10 s on; the altitude held
   within 100 ft of `APALTREF` (4.6).
6. `DISC`: `APENG` false within 3 s; `APDISC` with `APDISCSRC` `PILOT`; the
   inner loop released with no target held; the flight director still on in
   `LVL` / `LVL` (FGCFD); `FD` then turns it off with no mode shown; the alert
   clears itself in 8 s.

Each segment fails if the guidance computer said a mistrack on `APMSG`
(7.2). Across the whole run, `APENG` true with `ILENG` not true for more than
0.5 s, or a mode shown over an inner-loop target of another kind for more than
2.5 s, fails it (7.1, the mode shown is the mode taken). The pilot's hands on
SITL are FBWA with the roll stick held right, released the moment `LVL` is
shown; on the stand-in they set its bank. If the pilot cannot bank the
airplane, that segment is VOID.

The pilot's lever moves because the inner loop is pitch-only (4.7). On SITL's
plane at the harness's 50%, a +500 fpm climb held about 250 fpm and the
guidance computer said "VS mistrack", rightly; so the pilot sets climb power
for the climb, as a pilot would. The descent comes first, from steady cruise
power: right after climb power, ArduPlane's own throttle model sat at idle and
a -500 fpm descent never started. THR0 measured both: the inner-loop sequence
flies the descent after a hold, as a known failure on SITL.

## The monitor sequence (`monitor`, FGCMON)

The guidance computer (`fixgw.plugins.guidance.computer`) runs in the
harness's process on the bus's database and clock, ticked at 10 Hz, and flies
the inner loop through the `IL*` keys; the sequence asks only on `APCMD`. Each
fault is planted on the EFIS's side, the side both buses share, as a bias added
to a sensor before it is written (`bus.bias`), so the same plant trips the same
monitor on the stand-in and on ArduPlane.

1. `AP`: engaged within 3 s.
2. Quiet: 20 s with no `APMISTRK`, `APMISCMP` or `APLIMIT`, and `APHBEAT`
   bumped at least 160 times.
3. `ROLL` +8 deg: `APMISCMP` within 4 s, the autopilot on; cleared within 3 s
   of the plant's end.
4. `VS` +900 fpm: `APMISTRK` within 30 s, the autopilot on; cleared within 3 s.
5. `ROLL` +45 deg: `APLIMIT` within 4 s, an `AUTO` disengage, `ILENG` false
   within 3 s, `APHBEAT` unchanged for 2 s; after `DISC`, `APLIMIT` cleared and
   `APHBEAT` running.

```sh
python -m tests.sitl.run --sequence monitor --inner-loop standin --out sitl-monitor
python -m tests.sitl.run --sequence monitor --inner-loop sitl --out sitl-monitor
```

## Run it by hand

From the repository root, with fix-gateway's dependencies installed
(`pip install -e .`, which brings pymavlink and pyserial):

```sh
python -m tests.sitl.run --inner-loop standin --out sitl-out    # about a second
python -m tests.sitl.run --inner-loop sitl --out sitl-out       # about five minutes
python -m tests.sitl.run --sequence guidance --inner-loop standin --out sitl-out
python -m tests.sitl.run --sequence guidance --inner-loop sitl --out sitl-out
```

Exit status 0 is a pass (known failures included), 1 a failed check, 2 VOID, 3 a timeout (20 min by
default). The checks and their measured times are printed and kept in
`sitl-out/<inner loop>/summary.json` (`sitl-out/guidance/<inner loop>/` for
the guidance sequence, whose `keys.csv` adds the `AP*` keys and the pilot's
settings). The SITL run also keeps `session.log`
(events, with ArduPlane's own messages), `sequence.log`, `keys.csv` (the
interface and EFIS keys at 5 Hz), `gateway.log`, `fc.tlog` and `gcs.tlog`
(both sides of the plugin's link, for `tools/mavlink_sitl/trace.py`), and
`sitl/sitl.log`.

The SITL build is fetched once into `~/.cache/fixgw-sitl` (or `--cache DIR`,
or `FIXGW_SITL_CACHE`) and checked against `pins.json` on every run. Without
network access, put the two files there by hand; a file whose hash does not
match is fetched again.

`--instance N` moves SITL's TCP ports to 5760+10N and 5762+10N (default 12:
5880 and 5882), so two runs, or a run beside a SITLAP1 session (instance 11),
can share a host. `--throttle PCT` is the pilot's lever (default 50; `inner_loop.parm` says why).

On the agents' sandbox, pytest needs the qtlibs path; `run.py` does not
import Qt:

```sh
PYTHONPATH=src:$AGENT_HOME/tess1-deps python3 -m tests.sitl.run --inner-loop sitl --out ../runs/r1
```

## Adding a sequence

A sequence is a module `tests/sitl/<name>_sequence.py` with `run(bus)`,
`verdict(results)`, `PASS`, `FAIL`, `VOID` and `NOTE`, and its name added to
`SEQUENCES` in `run.py`. `GUIDANCE = True` in the module starts the guidance
plugin on the bus. The CI job is a matrix over the sequences: add a leg to
`sitl-inner-loop` in `.github/workflows/ci.yml`. The import check covers every
`*_sequence.py` here.

## The speed sequence (`speed`, FGCSPD)

The guidance computer runs in the harness's process, as in the monitor
sequence, and the pilot sets only `APCMD`, `VSSEL`, `ALTSEL` and the lever.
The limits come from the airplane: the sequence measures the cruise IAS level
at the harness's lever for 20 s and states a stall speed that puts the minimum
speed 6.5 kt under it, so one sequence fits SITL's small plane and the stand-in.
The EFIS's `GS` and the wind triangle's `WINDSPD`/`WINDDIR` are written from
the pilot link (on the stand-in, from its speed model), so the protection has
its ground cross-check.

1. `AP`, level: engaged, `APSPD` 0.
2. VS +800 with the lever at 25%: `AP MIN SPEED` and the protection holding
   within 120 s; for 90 s, IAS never more than 5 kt under the minimum and
   within 3 kt of it at the end; the FMA still `VS`; no `AP MISTRACK`.
3. `ALT`, then the lever to 0 (the engine out): the same checks in `ALT` over
   45 s (SITL's plane sinks about 1,850 fpm at idle at the minimum speed; the
   harness takes off to 1,500 m for this sequence), and
   at least 100 ft given up with `APALTREF` unchanged.
4. The lever back, `DISC`.

Each of steps 2 and 3 writes a strip, `<out>/speed/<inner loop>/speed_vs.csv`
and `speed_alt.csv`: time, IAS, the minimum speed, VS, ALT, `APSPD`, `APVERT`,
`ILVERT` and the bound flown.

