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
| `inner_loop_sequence.py` | The sequence and its checks. It writes only `ILCMD` and reads only the `IL*` keys and the EFIS's own keys. `tools/check_guidance_imports.py` fails if it names ArduPilot |
| `standin_bus.py` | The stand-in (`tests/standin_inner_loop.py`) on the real database, on a clock of its own: the whole sequence takes about a second |
| `sitl_bus.py` | ArduPlane SITL behind the real MAVLink plugin (`inner_loop: true`), with a pilot link that takes off and then holds the throttle |
| `pins.json` | The official SITL build (ArduPlane 4.7.2, the build AFC7, AFC8 and SITLAP1 measured) and SITL's `plane.parm`, each with its URL and sha256. Fetched and checked, never committed (section 10) |
| `inner_loop.parm` | Loaded after `plane.parm`: TECS holds height on pitch alone, because the pilot owns the throttle |
| `run.py` | The entry point, for the CI job and by hand |
| `test_inner_loop_sequence.py` | The sequence on the stand-in in the ordinary test run, with planted faults that must fail it |
| `monitor_sequence.py` | FGCMON: the guidance computer's monitors, each tripped by a fault planted on the EFIS's side (below) |
| `test_monitor_sequence.py` | The monitor sequence on the stand-in, and each monitor removed failing its step |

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
4. `DISENG`: `ILENG` false within 3 s, no target held, and `ILMSG` empty.

While engaged, the held targets are sent again at 2 Hz with a new seq, as the
guidance computer does. If the setup fails (no `ILCAPS` offer of HDG, ALT and
VS, the EFIS keys not valid, ArduPlane would not arm or take off), the run is
VOID, never a pass or a fail.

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
```

Exit status 0 is a pass, 1 a failed check, 2 VOID, 3 a timeout (20 min by
default). The checks and their measured times are printed and kept in
`sitl-out/<inner loop>/summary.json`. The SITL run also keeps `session.log`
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

## Adding a sequence (FGCCI2)

A second sequence is a module `tests/sitl/<name>_sequence.py` with the same
`run(bus)`, `verdict(results)`, `PASS`, `FAIL` and `VOID`, and its name added
to `SEQUENCES` in `run.py`. The guidance computer's `APCMD` sequence starts the
`guidance` plugin on the same buses (in `SitlBus._gateway`, and beside the
stand-in) and writes `APCMD` and the pilot's settings instead of `ILCMD`. The
import check covers every `*_sequence.py` here.
