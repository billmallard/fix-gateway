"""AIRLAG1: the stand-in phases of tests/plugins/guidance/airlag.py through
monitor.AirData, a check started at each point of a grid and judged 30 s.

    PYTHONPATH=src:. python3 doc/evidence/airlag1/sweep_phases.py [--along]

--along gives the check ALONG (this branch only; dev's check has no such
input). Prints the trips per phase, VSI lag and reference."""

import sys

from fixgw.plugins.guidance.monitor import AirData
from tests.plugins.guidance import airlag

along = "--along" in sys.argv
engages = {"pushover": airlag.manoeuvre(airlag.pushover), "pull": airlag.manoeuvre(airlag.pull)}
phases = {
    "takeoff 5.5 kt/s": airlag.takeoff(),
    "takeoff 6 kt/s, 2 deg": airlag.takeoff(accel_kts=6.0, ground_pitch=2.0),
    "takeoff 5 kt/s, 10 deg climb": airlag.takeoff(accel_kts=5.0, climb_deg=10.0),
    "go-around 1.5 m/s/s": airlag.go_around(),
    "go-around 2 m/s/s, -4 to +7 deg": airlag.go_around(path0=-4.0, climb_deg=7.0, accel=2.0),
}
for lag in (1.0, 2.0, 3.0):
    for name, prof in engages.items():
        rows = airlag.sensors(prof, lag)
        grid = [8.0 + i * 0.1 for i in range(60)]       # from 2 s before the manoeuvre
        for ref in ("path", "ANORM"):
            n = sum(1 for s in grid if airlag.judge(AirData, rows, s, ref, use_along=along))
            print("engage in a %s, VSI %.0f s, %s: %d of %d starts trip" % (name, lag, ref, n, len(grid)))
    for name, prof in phases.items():
        rows = airlag.sensors(prof, lag)
        grid = [i * 0.5 for i in range(80)]
        n = sum(1 for s in grid if airlag.judge(AirData, rows, s, "ANORM", use_along=along))
        print("%s, VSI %.0f s, ANORM%s: %d of %d starts trip"
              % (name, lag, " and ALONG" if along else " alone", n, len(grid)))
