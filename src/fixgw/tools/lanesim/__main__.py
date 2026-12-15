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

"""Play one lane of a scenario: print the port to point the lane's plugin
at, then send until the scenario's duration (or Ctrl-C).

    python -m fixgw.tools.lanesim SCENARIO --lane 2 [--port /dev/ttyUSB1]
"""

import argparse
import time

from fixgw.tools.lanesim import scenario as scn
from fixgw.tools.lanesim import truth as truths
from fixgw.tools.lanesim.lane import LaneEmulator, SerialPort


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scenario")
    ap.add_argument("--lane", type=int, default=1)
    ap.add_argument("--port", help="serial device to write instead of a pty")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args(argv)
    sc = scn.load(args.scenario)
    lane = sc.lanes[args.lane]
    truth = truths.from_spec(sc.truth)
    port = SerialPort(args.port, args.baud) if args.port else None
    em = LaneEmulator(lane["protocol"], truth, sc.fault_set(args.lane), sc.rate, port)
    name, conn = scn.lane_connection(lane["protocol"], em.port_path, lane.get("options"))
    print("lane {} ({}) on {}".format(args.lane, lane["protocol"], em.port_path), flush=True)
    print("gateway connection {}: {}".format(name, conn), flush=True)
    truth.start()
    em.start()
    try:
        time.sleep(sc.duration)
    except KeyboardInterrupt:
        pass
    finally:
        em.close()
        truth.stop()


if __name__ == "__main__":
    main()
