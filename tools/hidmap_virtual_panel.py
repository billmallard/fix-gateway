#!/usr/bin/env python3
"""A virtual USB HID panel made with Linux uhid, to drive the hidmap plugin
with no hardware.

The panel is 1209:0001 (the pid.codes test ID), named "fixgw hidmap virtual
panel": a relative dial, two buttons and a three-position selector wired as
three one-hot buttons. Its 2-byte input report (no report ID) is

    byte 0        dial, signed 8-bit steps since the last report
    byte 1 bit 0  button 1
    byte 1 bit 1  button 2
    byte 1 bits 2-4  selector, one bit per position (1, 2, 4)

which is what src/fixgw/config/hidmap/virtual_panel.yaml describes.

It needs write access to /dev/uhid (root, as a rule), and reads commands, one
per line, from stdin:

    turn N        N dial steps (negative counter-clockwise), one report each
    press B       button B (1 or 2) down
    release B     button B up
    select P      selector to position P (1 to 3)
    raw HEX       send these bytes as one report, as given (a malformed
                  report when it is not 2 bytes; the kernel itself drops one
                  that is shorter)
    unplug        destroy the device, as a USB unplug does
    plug          create it again
    sleep S       wait S seconds
    quit

    printf 'turn 3\\nsleep 1\\npress 1\\nrelease 1\\n' | sudo python3 hidmap_virtual_panel.py

Each line it acts on is echoed with a monotonic time stamp, for a bench log.
"""

import os
import struct
import sys
import time

UHID_DESTROY = 1
UHID_CREATE2 = 11
UHID_INPUT2 = 12
BUS_USB = 0x03
EVENT_SIZE = 4 + 4372  # struct uhid_event, packed; create2 is the largest member

VENDOR, PRODUCT = 0x1209, 0x0001
NAME = b"fixgw hidmap virtual panel"

DESCRIPTOR = bytes.fromhex(
    "05 01 09 04 a1 01"  # Generic Desktop, Joystick, Application collection
    " 09 37 15 81 25 7f 75 08 95 01 81 06"  # Dial, -127..127, 8 bits, relative
    " 05 09 19 01 29 05 15 00 25 01 75 01 95 05 81 02"  # Buttons 1-5, 1 bit each
    " 75 03 95 01 81 01"  # 3 bits of padding
    " c0"
)


def event(kind, payload=b""):
    return struct.pack("<I", kind) + payload.ljust(EVENT_SIZE - 4, b"\0")


def create_event():
    payload = struct.pack(
        "<128s64s64sHHIIII4096s",
        NAME, b"fixgw-hidmap/input0", b"", len(DESCRIPTOR), BUS_USB,
        VENDOR, PRODUCT, 1, 0, DESCRIPTOR,
    )
    return event(UHID_CREATE2, payload)


def input_event(report):
    return event(UHID_INPUT2, struct.pack("<H", len(report)) + report)


class Panel:
    def __init__(self, path="/dev/uhid"):
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        self.buttons = 0
        self.position = 1
        self.live = False

    def send(self, data):
        os.write(self.fd, data)

    def plug(self):
        if not self.live:
            self.send(create_event())
            self.live = True
            # The kernel needs a moment to add the hidraw node before input.
            time.sleep(0.5)
            self.report(0)

    def unplug(self):
        if self.live:
            self.send(event(UHID_DESTROY))
            self.live = False

    def report(self, dial):
        # While unplugged a press or select only changes the panel's state;
        # plug sends it.
        if not self.live:
            return
        byte1 = self.buttons | (1 << (self.position - 1)) << 2
        self.send(input_event(struct.pack("<bB", dial, byte1)))

    def turn(self, steps):
        for _ in range(abs(steps)):
            self.report(1 if steps > 0 else -1)
            time.sleep(0.05)
            self.report(0)
            time.sleep(0.05)

    def button(self, which, down):
        bit = 1 << (which - 1)
        self.buttons = self.buttons | bit if down else self.buttons & ~bit
        self.report(0)

    def select(self, position):
        self.position = position
        self.report(0)


def main():
    panel = Panel()
    t0 = time.monotonic()
    panel.plug()
    print("{0:8.3f} plugged".format(time.monotonic() - t0), flush=True)
    for line in sys.stdin:
        words = line.split()
        if not words or words[0].startswith("#"):
            continue
        cmd, arg = words[0], words[1] if len(words) > 1 else None
        if cmd == "turn":
            panel.turn(int(arg))
        elif cmd in ("press", "release"):
            if arg not in ("1", "2"):
                raise SystemExit("press/release take button 1 or 2")
            panel.button(int(arg), cmd == "press")
        elif cmd == "select":
            if arg not in ("1", "2", "3"):
                raise SystemExit("select takes position 1, 2 or 3")
            panel.select(int(arg))
        elif cmd == "raw":
            panel.send(input_event(bytes.fromhex("".join(words[1:]))))
        elif cmd == "unplug":
            panel.unplug()
        elif cmd == "plug":
            panel.plug()
        elif cmd == "sleep":
            time.sleep(float(arg))
        elif cmd == "quit":
            break
        else:
            raise SystemExit("unknown command: " + line.strip())
        print("{0:8.3f} {1}".format(time.monotonic() - t0, line.strip()), flush=True)
    panel.unplug()
    print("{0:8.3f} unplugged at exit".format(time.monotonic() - t0), flush=True)


if __name__ == "__main__":
    main()
