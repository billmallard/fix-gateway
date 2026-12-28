#  SPDX-License-Identifier: GPL-2.0-or-later
"""Run our own inner loop's box beside a gateway, on the simulator bench.

    python -m fixgw.ilbox --xplane 10.110.10.241 [--gateway 127.0.0.1:3490] [--params TUNE.json]
    python -m fixgw.ilbox --xplane 10.110.10.241 --tune TUNE.json --vy KIAS --v-low KIAS --v-fast KIAS

It builds the core (``ilcore/``, with the compiler in ``CC`` or ``cc``),
connects to the gateway's netfix server, listens for ``LISTEN_S`` for another
inner loop, and then flies at 50 Hz until it is stopped (SIGTERM or SIGINT),
the gateway goes away, or a second inner loop is heard. ``--params`` flies
the core on the gains in a file (a ``--tune`` record, or a mapping of the
core's parameters); without it, on ILOOP2's proposals for the SR22.

``--tune`` flies the tune sequence instead (``fixgw.ilbox.tune``, ILOOP3), from
scratch, at once: the airplane trimmed hands off at its reference speed, and
X-Plane's servo entry free. It talks to no gateway and writes no key, so
nothing else may be flying X-Plane. It writes the record, every step of the
trace included, to the file, and lets go; with ``--hold S`` it first holds the
attitude it ended at, on its own gains, until X-Plane's own servos come on (the
next pilot has the airplane) or for S s, so the airplane is never left with
no one flying it. Exit status: 0 stopped (or, with
``--tune``, the sequence finished), 2 another inner loop was live at start, 3
one was heard while running, 4 the core would not build, 5 the sequence
stopped short (the record says why).
"""

import argparse
import json
import logging
import math
import os
import signal
import sys
import threading
import time

from fixgw import netfix
from fixgw.inner_loop import ATT_KEYS, STATE_KEYS
from fixgw.ilbox.core import BuildError, Core
from fixgw.ilbox.host import (ENGAGE_S, LINK_LOSS_S, OVERRIDE, RATE_HZ, SERVO_P, SERVO_R,
                              SERVOS_OFF, IlBox, XplaneServos)
from fixgw.ilbox.netfix_parent import NetfixParent
from fixgw.ilbox.tune import TuneSequence, jsonable, params_of

RECONNECT_S = 2.0
GAPS_S = 60.0           # the frame-gap distribution goes to the log this often
FIRST_FRAME_S = 30.0    # --tune waits this long for X-Plane


def _save(path, record):
    """The record, written whole: a reader never sees half of it."""
    with open(path + ".tmp", "w") as f:
        json.dump(jsonable(record), f, indent=1)
    os.replace(path + ".tmp", path)


def _clear(link, wait, period):
    """The servo entry handed back: the ratios to 0 and the override off."""
    for _ in range(10):
        link.dref(SERVO_P, 0)
        link.dref(SERVO_R, 0)
        link.dref(OVERRIDE, 0)
        wait(period)


def hand_over(link, seq, seconds, stop, clock, wait):
    """After the sequence: the core holds the pitch it ended at and the wings
    level, on the sequence's gains, until X-Plane's own servos come on (the
    next pilot has the airplane), for at most ``seconds``; then the servo
    entry is handed back. What ended it."""
    period = 1.0 / RATE_HZ
    t0 = clock()
    pitch_c = link.v.get("pitch", 0.0)
    why = "held %.0f s, no one took it" % seconds
    try:
        while not stop.is_set():
            start = clock()
            if start - t0 >= seconds:
                break
            link.poll()
            x = link.v
            if link.at is None or start - link.at > LINK_LOSS_S:
                why = "X-Plane link lost"
                break
            if x.get("servos", 0.0) > 0.5:
                why = "X-Plane's servos took it after %.1f s" % (start - t0)
                break
            out = seq.hand_over(x, link.sim_dt(), pitch_c)
            if out is None:
                why = "the core let go"
                break
            link.dref(OVERRIDE, 1)
            link.dref(SERVO_P, out[0])
            link.dref(SERVO_R, out[1])
            wait(max(0.0, period - (clock() - start)))
    finally:
        seq.core.step(engage=0)
        _clear(link, wait, period)
    return why


def tune(args, core, stop, log, link=None, clock=time.monotonic, wait=None):
    """Fly the tune sequence through X-Plane's servo entry, and write its
    record. The exit status. ``link``, ``clock`` and ``wait`` (the pause
    between cycles) are X-Plane's socket, the wall clock and ``stop.wait``,
    unless a test gives its own."""
    link = link or XplaneServos(args.xplane, args.xplane_port)
    wait = wait or stop.wait
    seq = TuneSequence(core, args.vy, args.v_low, args.v_fast,
                       fit_aside=getattr(args, "fit_aside", True))
    period = 1.0 / RATE_HZ
    t0 = clock()
    asked = flying = None
    why = ""
    try:
        while not stop.is_set() and not seq.done:
            start = clock()
            link.poll()
            x = link.v
            if link.at is None or start - link.at > LINK_LOSS_S:
                if flying or start - t0 > FIRST_FRAME_S:
                    why = "X-Plane link lost"
                    break
                wait(period)
                continue
            dt = link.sim_dt()
            if x.get("servos", 0.0) > 0.5:
                # The servo entry takes a write only with X-Plane's servos off.
                if flying is not None and start - flying > ENGAGE_S:
                    why = "X-Plane servos came on"
                    break
                if asked is None or start - asked >= 0.5:
                    link.cmnd(SERVOS_OFF)
                    asked = start
                flying = flying or start
                wait(period)
                continue
            flying = flying or start
            out = seq.step(x, dt)
            if out is None:
                break
            link.dref(OVERRIDE, 1)
            link.dref(SERVO_P, out[0])
            link.dref(SERVO_R, out[1])
            wait(max(0.0, period - (clock() - start)))
    finally:
        hold = getattr(args, "hold", 0.0) or 0.0
        holding = seq.result.get("status") == "done" and hold > 0 and not stop.is_set()
        if not holding:
            _clear(link, wait, period)
        log.info("ilbox: tune: X-Plane %s", link.gap_summary())
    r = seq.result
    if not seq.done:
        r["status"], r["why"] = "stopped", why or "stopped by a signal"
    r["trace_fields"] = ["t", "phase", "pitch", "roll", "q", "p", "ias", "vs", "de", "da"]
    r["trace"] = seq.trace
    try:
        _save(args.tune, r)
        log.info("ilbox: tune: %s%s in %.0f s; %s", r["status"], ": " + r.get("why", "") if r.get("why") else "",
                 seq.t, json.dumps(jsonable(r.get("params"))))
    finally:
        if holding:
            r["hand_over"] = hand_over(link, seq, hold, stop, clock, wait)
            log.info("ilbox: tune: hand-over: %s", r["hand_over"])
            _save(args.tune, r)
        link.close()
    return 0 if r["status"] == "done" else 5


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m fixgw.ilbox", description=__doc__.split("\n")[0])
    ap.add_argument("--xplane", required=True, help="the X-Plane machine")
    ap.add_argument("--xplane-port", type=int, default=49000)
    ap.add_argument("--gateway", default="127.0.0.1:3490", help="the gateway's netfix server")
    ap.add_argument("--params", help="fly on the core parameters in this JSON file")
    ap.add_argument("--tune", metavar="OUT", help="fly the tune sequence, write its record to OUT")
    ap.add_argument("--vy", type=float, help="--tune: the second speed, about Vy, KIAS")
    ap.add_argument("--v-low", type=float, help="--tune: the slowest the core flies, KIAS")
    ap.add_argument("--v-fast", type=float, help="--tune: the fastest the core flies, KIAS")
    ap.add_argument("--hold", type=float, default=0.0, metavar="S",
                    help="--tune: once done, hold the airplane up to S s, until X-Plane's servos take it")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    if args.tune and not all(v and math.isfinite(v) for v in (args.vy, args.v_low, args.v_fast)):
        ap.error("--tune needs --vy, --v-low and --v-fast")
    if args.tune and args.params:
        ap.error("--tune starts from scratch: no --params")
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    log = logging.getLogger("ilbox")
    host, _, port = args.gateway.partition(":")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_a: stop.set())
    params = {}
    if args.params:
        with open(args.params) as f:
            params = params_of(json.load(f))
    try:
        core = Core(**params)
    except BuildError as exc:
        log.error("ilbox: off: %s", exc)
        return 4
    log.info("ilbox: the core is built; simulators only; gains %s",
             json.dumps(params) if params else "ILOOP2's proposals")
    if args.tune:
        return tune(args, core, stop, log)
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
