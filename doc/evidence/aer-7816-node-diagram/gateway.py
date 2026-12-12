"""The gateway for the WEB1b screenshots (AER-7816), with CAN-FIX nodes.

Runs the real gateway from the config directory given, whose canfix
connection is on python-can's virtual interface, and in the same process
three CAN-FIX nodes sending frames on that bus: 0x31 (engine 1's tach and
CHTs), 0x32 (engine 2's) and 0x40 (the three tanks; tank 3 with the quality
bit set).  The frames go through the canfix plugin, so the writers are the
real `canfix:0xNN`.  Usage: python3 gateway.py <config dir>
"""

import sys
import threading
import time

import can
import canfix

import fixgw.server as server


def frame(node, canid, index, value, quality=False):
    p = canfix.Parameter()
    p.identifier = canid
    p.index = index
    p.node = node
    p.value = value
    p.quality = quality
    return p.msg


def nodes():
    bus = can.Bus("vcan0", interface="virtual")
    n = 0
    while True:
        n += 1
        wobble = (n % 5) - 2
        for engine, node, rpm in ((1, 0x31, 2410), (2, 0x32, 2380)):
            bus.send(frame(node, 0x200 + engine - 1, 0, rpm + 10 * wobble))
            for cyl in range(4):
                bus.send(frame(node, 0x500 + engine - 1, cyl, 340 + 7 * cyl + engine * 3 + wobble))
        for tank, gal in ((1, 18.4), (2, 17.9), (3, 6.0)):
            bus.send(frame(0x40, 0x226 + tank - 1, 0, gal, quality=(tank == 3)))
        time.sleep(0.5)


threading.Thread(target=nodes, daemon=True).start()
sys.argv = ["fixGw.py", "--config-file", sys.argv[1] + "/default.yaml"]
server.run(server.main_setup())
