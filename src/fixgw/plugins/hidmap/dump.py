#  Copyright (c) 2026 Bill Mallard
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
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

"""fixgw-hidmap: list HID devices and print a device's input reports as they
arrive, to help write a profile.

    fixgw-hidmap list
    fixgw-hidmap dump 1209:0001            (or a path: /dev/hidraw3)
    fixgw-hidmap dump 1209:0001 --profile my_panel.yaml

``dump`` prints each report in hex with the bits that changed since the last
report with the same ID, as byte and bit numbers a profile uses. With
--profile it also prints the FIX writes the profile would make; nothing is
written anywhere. It runs without the gateway and reads the device while the
gateway may be reading it too.
"""

import argparse
import sys
import time

from . import HidrawTransport, TransportError, hidraw_devices, SYSFS
from . import profile as hidprofile


def changed_bits(old, new):
    out = []
    for byte in range(max(len(old), len(new))):
        a = old[byte] if byte < len(old) else 0
        b = new[byte] if byte < len(new) else 0
        for bit in range(8):
            if (a ^ b) >> bit & 1:
                out.append("byte {0} bit {1} {2}->{3}".format(byte, bit, a >> bit & 1, b >> bit & 1))
    return out


def describe(report, numbered, previous):
    """One line for a report; previous maps report id to the last data."""
    rid, data = (report[0], report[1:]) if numbered and report else (0, report)
    head = "id {0} ".format(rid) if numbered else ""
    last = previous.get(rid)
    previous[rid] = data
    diff = changed_bits(last, data) if last is not None else ["first report"]
    return "{0}{1} bytes: {2}  | {3}".format(
        head, len(data), data.hex(" "), "; ".join(diff) or "no change"
    )


def _select(target, sysfs):
    if target.startswith("/"):
        return target
    try:
        vid, pid = (int(x, 16) for x in target.split(":"))
    except ValueError:
        raise SystemExit("give a device as VID:PID in hex (1209:0001) or a /dev/hidraw path")
    found = [d for d in hidraw_devices(sysfs) if (d["vendor_id"], d["product_id"]) == (vid, pid)]
    if not found:
        raise SystemExit("no hidraw device {0:04x}:{1:04x}; try: fixgw-hidmap list".format(vid, pid))
    if len(found) > 1:
        print("several interfaces match, reading {0}: {1}".format(
            found[0]["path"], ", ".join(d["path"] for d in found)))
    return found[0]["path"]


def main(argv=None, out=sys.stdout, sysfs=SYSFS):
    parser = argparse.ArgumentParser(prog="fixgw-hidmap", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list hidraw devices")
    dump = sub.add_parser("dump", help="print a device's input reports")
    dump.add_argument("device", help="VID:PID in hex, or a /dev/hidraw path")
    dump.add_argument("--profile", help="also print the writes this profile would make")
    dump.add_argument("--numbered", action="store_true",
                      help="the device numbers its reports (first byte is the report id)")
    dump.add_argument("--count", type=int, default=0, help="stop after this many reports")
    args = parser.parse_args(argv)

    if args.cmd == "list":
        for d in hidraw_devices(sysfs):
            print("{path}  {vendor_id:04x}:{product_id:04x}  interface {iface}  "
                  "serial {serial!r}  {name}".format(iface=d["interface"], **d), file=out)
        return 0

    decoder = None
    numbered = args.numbered
    if args.profile:
        prof = hidprofile.load(args.profile)
        numbered = prof.numbered
        decoder = hidprofile.Decoder(
            prof, lambda k, v: print("    write {0} = {1!r}".format(k, v), file=out)
        )
    path = _select(args.device, sysfs)
    try:
        transport = HidrawTransport(path)
    except TransportError as e:
        raise SystemExit(str(e))
    print("reading {0}; Ctrl-C to stop".format(path), file=out)
    previous = {}
    seen = 0
    t0 = time.monotonic()
    try:
        while not args.count or seen < args.count:
            try:
                report = transport.read(0.5)
            except TransportError as e:
                print("device gone: {0}".format(e), file=out)
                return 1
            if report is None:
                continue
            seen += 1
            print("{0:9.3f}  {1}".format(time.monotonic() - t0, describe(report, numbered, previous)),
                  file=out, flush=True)
            if decoder is not None and not decoder.feed(report):
                print("    dropped: {0}".format(decoder.last_drop), file=out)
    except KeyboardInterrupt:
        pass
    finally:
        transport.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
