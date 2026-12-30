# ILMON2: the conformance report for each shipped provider

Backlog `ILMON2` (fix-gateway#821). The suite is `tests/inner_loop_conformance.py`; the page
for an author outside the project is `doc/inner_loop_conformance.md`; the contract it tests is
`doc/flight_guidance.md` 3.6.1, 9.11 and 9.13. No simulator session was flown: every rig here
flies a model.

| Report | Provider | How it is reached | Declares | Verdict |
|---|---|---|---|---|
| `xplane_inner.md` | X-Plane's provider | in the gateway's process; X-Plane replaced by a model of its flight director | `BOUNDS,LIMITS,INERTIALV,SIM` | pass |
| `standin_attitude.md` | the stand-in at attitude level | in the gateway's process | `BOUNDS,LIMITS,OWNATT,INERTIALV,SIM` | pass |
| `standin_target.md` | the stand-in at target level | in the gateway's process | `SIM` | pass |
| `ilbox.md` | the box (`ilbox`) with its C core, on ATTSIM1's SR22 from its surfaces | behind its netfix parent, every key through the Net-FIX wire format both ways (no socket) | `SIM` | pass |
| `mavlink_sitl.md` | ArduPlane through the MAVLink role | behind MAVLink on ArduPlane SITL's own plane model | `OWNATT,OWNADC` | see the file |

The first four are made by:

```
CC=cc PYTHONPATH=.:src python3 doc/evidence/ilmon2/report.py
```

from the repository root (the box's core is built with `CC`, as in `tests/ilbox`). The last is
the CI job's (`sitl-inner-loop`, leg "Provider conformance"), by hand:

```
PYTHONPATH=src python -m tests.sitl.run --sequence conformance --inner-loop sitl --out reports/sitl
```

which writes `reports/sitl/conformance/sitl/report.md`.

How to read them:

- A section is required when its word is declared, and always for the declaration and command
  loss. "no, measured" is a section run where it can be and not counted: it shows what declaring
  the word would take. The box's measured bounds and vertical-speed limit are what 9.11 says it
  owes (ILBOUND1, VSLIM1). Its bank row (40 deg flown on a 20 deg limit) is a finding of this
  suite: the core clamps the bank at a fixed 60 deg, not at the target's limit plus 3 deg, and
  ILBOUND1 now owes that clip too.
- "n/a" is a section that cannot run on that rig and is not owed there (the bounds on a provider
  that flies only targets; `OWNSTATIC` everywhere, since no rig can block every transducer on the
  airplane's static line).
- A measured pass on an own-sensor word (`OWNATT`, `OWNADC`) for X-Plane's provider or the box
  says only that the provider does not fly on the display's keys: the rig fails the sensor on the
  display's copy alone. Their attitude and air data are X-Plane's, the same program's as the
  display's, which is why neither declares the words.
- What any pass on an own-sensor word means, for every provider here: the provider does not fly on
  the display's keys while its own sensor is healthy. It does not show that its sensor is
  independent of the display's on an aircraft, which is the installation's, nor what it flies on
  once its own sensor fails, since the rig cannot fail it. A provider that falls back to the
  display's keys then passes. Certifying hardware is out of scope (`doc/flight_guidance.md` 9.13).
