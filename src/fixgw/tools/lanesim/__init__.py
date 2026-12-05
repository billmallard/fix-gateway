#  Copyright (c) 2026 MakerPlane contributors
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

"""The lane rig (LRIG0): test two lanes against each other with one lane lying.

    truth.py     what the aircraft is doing: X-Plane over RREF, or a
                 synthetic profile
    faults.py    what a lane's sensor does wrong: drift, bias, freeze,
                 latency, noise, turbulence, dropout, a health flag
    wire.py      that lane's sensor on its aircraft protocol: MAVLink,
                 the ONSPEED sentence, DroneCAN air data
    lane.py      the emulator that ties the three together onto a pty or a
                 serial port
    scenario.py  scenario files (truth, faults, timing, pass criteria) and
                 the judge

The bench runner is doc/evidence/aer-7293-lane-rig/bench/run_scenario.py.
One lane by hand, for a gateway you started yourself:

    python -m fixgw.tools.lanesim SCENARIO --lane 2
"""
