#  SPDX-License-Identifier: GPL-2.0-or-later
"""Run our own inner loop's box beside a gateway, on the simulator bench.

    python -m fixgw.ilbox --xplane 10.110.10.241 [--gateway 127.0.0.1:3490]

It builds the core (``ilcore/``, with the compiler in ``CC`` or ``cc``),
connects to the gateway's netfix server, listens for ``LISTEN_S`` for another
inner loop, and then flies at 50 Hz until it is stopped (SIGTERM or SIGINT),
the gateway goes away, or a second inner loop is heard. Exit status: 0
stopped, 2 another inner loop was live at start, 3 one was heard while
running, 4 the core would not build.
"""

import argparse
import logging
import signal
import sys
import threading
import time

from fixgw import netfix
from fixgw.inner_loop import ATT_KEYS, STATE_KEYS
from fixgw.ilbox.core import BuildError, Core
from fixgw.ilbox.host import RATE_HZ, IlBox, XplaneServos
from fixgw.ilbox.netfix_parent import NetfixParent

RECONNECT_S = 2.0
GAPS_S = 60.0           # the frame-gap distribution goes to the log this often


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m fixgw.ilbox", description=__doc__.split("\n")[0])
    ap.add_argument("--xplane", required=True, help="the X-Plane machine")
    ap.add_argument("--xplane-port", type=int, default=49000)
    ap.add_argument("--gateway", default="127.0.0.1:3490", help="the gateway's netfix server")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    log = logging.getLogger("ilbox")
    host, _, port = args.gateway.partition(":")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_a: stop.set())
    try:
        core = Core()
    except BuildError as exc:
        log.error("ilbox: off: %s", exc)
        return 4
    log.info("ilbox: the core is built; simulators only")
    keys = ("ILCMD",) + ATT_KEYS + STATE_KEYS
    while not stop.is_set():
        client = netfix.Client(host, int(port or 3490))
        if not client.connect():
            client.disconnect()
            stop.wait(RECONNECT_S)
            continue
        parent = NetfixParent(client, keys, watch=STATE_KEYS, log=log)
        try:
            parent.open()
        except (KeyError, netfix.ResponseError, netfix.NotConnectedError) as exc:
            log.error("ilbox: the gateway did not answer for the inner-loop keys: %r", exc)
            client.disconnect()
            stop.wait(RECONNECT_S)
            continue
        parent.listen()
        link = XplaneServos(args.xplane, args.xplane_port)
        box = IlBox(parent, link, core)
        if not box.enabled:
            link.close()
            client.disconnect()
            return 2
        log.info("ilbox: flying X-Plane at %s through its servo entry, beside the gateway at %s",
                 args.xplane, args.gateway)
        period = 1.0 / RATE_HZ
        said = time.monotonic()
        while not stop.is_set() and client.isConnected() and not box.quiet:
            start = time.monotonic()
            box.tick()
            if start - said >= GAPS_S:
                log.info("ilbox: X-Plane %s", link.gap_summary())
                said = start
            stop.wait(max(0.0, period - (time.monotonic() - start)))
        log.info("ilbox: X-Plane %s", link.gap_summary())
        quiet = box.quiet
        box.close()
        link.close()
        client.disconnect()
        if quiet:
            return 3
        if not stop.is_set():
            log.warning("ilbox: the gateway went away; let go, and connecting again")
            stop.wait(RECONNECT_S)
    return 0


if __name__ == "__main__":
    sys.exit(main())
