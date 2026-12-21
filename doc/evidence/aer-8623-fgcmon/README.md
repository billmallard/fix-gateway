# FGCMON evidence: the autopilot monitors as alerts

Two runs of the monitor sequence (`tests/sitl/monitor_sequence.py`) on ArduPlane 4.7.2
SITL, its own plane model, behind the real MAVLink plugin (`inner_loop: true`), on the
agents' sandbox, 2026-12-21.

| Directory | What | Verdict |
|---|---|---|
| `sitl-pass/` | The guidance computer as built | PASS, 15 of 15 checks |
| `sitl-removed/` | The same, with every FGCMON monitor removed (`run_removed.py`) | FAIL: the 6 planted-fault checks fail, the other 9 pass |

Each directory holds `summary.json` (every check, its measured time and values) and
`sequence.log`; `sitl-pass/keys.csv` has the interface, EFIS and autopilot keys at 5 Hz.

What `sitl-pass` measured: 20 s on a healthy airplane with no verdict and the heartbeat
bumped 194 times of 200; `AP MISCOMPARE` 2.2 s after an 8 deg bank plant, the autopilot
on; `AP MISTRACK` 10.2 s after a 900 fpm VS plant ("VS mistrack: +1083 fpm, not +200";
the wrong-sign rule, since AP had engaged at +200 fpm), the autopilot on; `AP LIMIT` 2.3 s
after a 45 deg bank plant, an `AUTO` disengage, `ILENG` false at once, `APHBEAT` held at
434 for 2 s, and running again after `DISC`.

`mutants.py` removes each monitor from the source in turn and runs
`tests/plugins/guidance/test_monitors.py`; every one of its 12 mutants fails at least one
test (the PR body lists which).

## Commands

From the repository root, with `src` on `PYTHONPATH` (the sandbox also needs
`$AGENT_HOME/tess1-deps` for pymavlink):

```sh
python -m tests.sitl.run --sequence monitor --inner-loop standin --out sitl-monitor
python -m tests.sitl.run --sequence monitor --inner-loop sitl --out sitl-monitor
PYTHONPATH=.:src python doc/evidence/aer-8623-fgcmon/run_removed.py --sequence monitor --inner-loop sitl --out sitl-removed
python doc/evidence/aer-8623-fgcmon/mutants.py      # edit its paths to your tree first
```

The runs here used `--cache` pointing at a copy of the pinned build (sha256 checked by
the harness) and `--instance 13`.
