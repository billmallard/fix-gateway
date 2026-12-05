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

"""One lane's sensor emulator: truth, through the lane's faults, onto the
lane's wire.

The emulator owns the far end of the lane's link.  With no port named it
opens a pty and the gateway reads the slave (``port_path``), the way
tests/integration/test_two_lanes.py joins lanes without hardware.  A real
serial device works the same way for the serial protocols.
"""

import os
import threading
import time
import tty

from fixgw.tools.lanesim.faults import FaultSet
from fixgw.tools.lanesim.truth import CHANNELS
from fixgw.tools.lanesim.wire import ENCODERS


class Pty:
    """A pty pair.  The gateway opens ``path``; the emulator writes the
    master.  The slave is held open so the gateway's open and close never
    hang it up.  Writes that do not fit (the gateway is not reading) are
    dropped, as bytes on a serial line nobody listens to are."""

    def __init__(self):
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        os.set_blocking(self.master, False)
        self.path = os.ttyname(self.slave)
        self.dropped = 0
        self.received = 0

    def write(self, data):
        if not data:
            return
        try:
            n = os.write(self.master, data)
        except (BlockingIOError, OSError):
            n = 0
        self.dropped += len(data) - n

    def drain(self):
        """Read and discard what the gateway sent (MAVLink requests)."""
        try:
            while True:
                chunk = os.read(self.master, 4096)
                if not chunk:
                    return
                self.received += len(chunk)
        except (BlockingIOError, OSError):
            return

    def close(self):
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass


class SerialPort:
    """A real serial device (pyserial), for a lane on hardware."""

    def __init__(self, path, baud):
        import serial

        self.path = path
        self.port = serial.Serial(path, baudrate=baud, timeout=0, write_timeout=0)
        self.dropped = 0
        self.received = 0

    def write(self, data):
        if data:
            try:
                self.port.write(data)
            except Exception:
                self.dropped += len(data)

    def drain(self):
        self.received += len(self.port.read(self.port.in_waiting or 0))

    def close(self):
        self.port.close()


class LaneEmulator:
    """Sends truth, faulted, as ``protocol`` at ``rate`` Hz.

    ``clock`` is the run's start (time.monotonic()), shared by every lane so
    one fault time means the same instant on each.  ``log`` is called once
    per cycle with (t, truth, values, health_failed) for the run record.
    """

    def __init__(self, protocol, truth, faults=(), rate=10.0, port=None, log=None):
        if protocol not in ENCODERS:
            raise ValueError("unknown protocol '{}'".format(protocol))
        self.protocol = protocol
        self.truth = truth
        self.faults = faults if isinstance(faults, FaultSet) else FaultSet(faults)
        if protocol == "onspeed" and "health" in self.faults.types():
            raise ValueError("the ONSPEED sentence has no health flag to set")
        self.encoder = ENCODERS[protocol]()
        self.rate = float(rate)
        self.port = port if port is not None else Pty()
        self.log = log
        self.cycles = 0
        self.clock = None
        self._stop = threading.Event()
        self._thread = None

    @property
    def port_path(self):
        return self.port.path

    def cycle(self, t):
        """One cycle at run time t: returns (values, health_failed, bytes)."""
        truth = {c: v for c, v in self.truth.sample(t).items() if c in CHANNELS}
        values, failed = self.faults.apply(t, truth)
        data = self.encoder.encode(t, values, failed)
        if self.log:
            self.log(t, truth, values, failed)
        return values, failed, data

    def start(self, clock=None):
        self.clock = time.monotonic() if clock is None else clock
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        period = 1.0 / self.rate
        paced_from = time.monotonic()
        n = 0
        while not self._stop.is_set():
            self.port.drain()
            t = time.monotonic() - self.clock
            _values, _failed, data = self.cycle(t)
            self.port.write(data)
            self.cycles += 1
            n += 1
            # Pace against the start, not per sleep, so the rate holds.
            self._stop.wait(max(0.0, paced_from + n * period - time.monotonic()))

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)

    def close(self):
        self.stop()
        self.port.close()
