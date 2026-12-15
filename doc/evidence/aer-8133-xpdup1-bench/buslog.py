#!/usr/bin/env python3
"""XPDUP1 (AER-8133) bench logger: every value netfix pushes for the attitude
and autopilot keys, with the arrival time, as JSON lines. Blocks on reads and
reconnects (AER-7033 run 1 lost a logger to a read timeout). Stops when the
STOP file appears in the run directory.

    python3 buslog.py <run dir>
"""
import json
import os
import socket
import sys
import time

D = sys.argv[1]
KEYS = ("PITCH ROLL AOA VPATH HEAD TRACK ALT VS IAS ALAT "
        "APLAT APVERT HEADBUG ALTSEL VSSEL APCMD APCMDSEQ").split()
out = open(os.path.join(D, "bus.jsonl"), "a")


def once():
    s = socket.create_connection(("127.0.0.1", 3490), 5)
    s.settimeout(None)
    f = s.makefile("rb")
    for k in KEYS:
        s.sendall(("@r%s\n@s%s\n" % (k, k)).encode())
    while not os.path.exists(os.path.join(D, "STOP")):
        line = f.readline().decode(errors="replace")
        if not line:
            raise ConnectionError("netfix closed")
        line = line.strip()
        if line.startswith("@") and not line.startswith("@r"):
            continue
        parts = (line[2:] if line.startswith("@r") else line).split(";")
        if len(parts) < 2 or parts[0] not in KEYS:
            continue
        out.write(json.dumps({"t": round(time.time(), 4), "k": parts[0],
                              "v": parts[1], "f": parts[2] if len(parts) > 2 else ""}) + "\n")
        out.flush()


while not os.path.exists(os.path.join(D, "STOP")):
    try:
        once()
    except Exception as exc:
        out.write(json.dumps({"t": round(time.time(), 4), "error": repr(exc)}) + "\n")
        out.flush()
        time.sleep(1)
