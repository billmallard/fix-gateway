#!/usr/bin/env python3
"""fake_xp.py -- a stand-in for xplane-fpl-bridge, for rehearsing the FPLX6
hook by day (no X-Plane).  Speaks the plugin's protocol: hello, the plan on
connect (empty, as X-Plane starts), a heartbeat a second, ack + pushed after a
push, ack + rolled_back after a rollback.  EDIT_AFTER_S after the connect it
reports the bench driver's own route as an edit, in the shape X-Plane's G1000
saves it: ADEP/ADES, every fix an en-route line, V27 in the via column.
Positions are the FAA's, from the bench's 2612 packs.

    python3 fake_xp.py [EDIT_AFTER_S]
"""
import json
import socket
import sys
import threading
import time

PORT = 49820
EDIT_AFTER_S = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
# (.fms type, ident, via, lat, lon): KSBA RZS GVO V27 AVOLS KSMX.
DRIVER = [(1, "KSBA", "ADEP", 34.426193, -119.841499), (3, "RZS", "DRCT", 34.509533, -119.770988),
          (3, "GVO", "DRCT", 34.531319, -120.091089)] + [
    (11 if t == "fix" else 3, i, "V27", la, lo) for i, t, la, lo in (
        ("GOLET", "fix", 34.28135, -119.864375), ("KWANG", "fix", 34.309114, -119.51415),
        ("DEANO", "fix", 34.316664, -119.41645), ("HENER", "fix", 34.331064, -119.227689),
        ("VTU", "vor", 34.115064, -119.0495), ("EXERT", "fix", 33.877761, -118.846092),
        ("DOYLE", "fix", 33.741986, -118.730361), ("PAROL", "fix", 33.59605, -118.604942),
        ("SXC", "vor", 33.375056, -118.419911), ("AVOLS", "fix", 33.351794, -118.241839))] + [
    (1, "KSMX", "ADES", 34.899933, -120.458076)]
NAV = {1: 1, 2: 2, 3: 4, 11: 512, 28: 2048}


def body(kind, gen, lines, reason=None):
    text = ["I", "1100 Version", "CYCLE 2611 "]
    if lines:
        text += ["ADEP %s " % lines[0][1], "ADES %s " % lines[-1][1]]
    text.append("NUMENR %d " % len(lines))
    text += ["%d %s %s 0.000000 %.6f %.6f " % ln for ln in lines]
    m = {"type": kind, "gen": gen, "device": 0, "plan": "\n".join(text) + "\n",
         "entries": {"primary": [{"type": NAV[f], "id": i, "alt": 0, "lat": la, "lon": lo}
                                 for f, i, _v, la, lo in lines], "approach": []},
         "dest": {"primary": 0, "approach": 0}}
    if reason:
        m["reason"] = reason
    return m


def parse(text):
    out, on = [], False
    for line in text.splitlines():
        p = line.split()
        if p and p[0] == "NUMENR":
            on = True
        elif on and len(p) >= 6:
            out.append((int(p[0]), p[1], p[2], float(p[4]), float(p[5])))
    return out


def serve(conn):
    st = {"lines": [], "saved": [], "gen": 1}
    lock = threading.Lock()

    def send(m):
        with lock:
            conn.sendall((json.dumps(m) + "\n").encode())

    send({"type": "hello", "proto": 1, "plugin": "fake", "xplane": 12441, "xplm": 440,
          "aircraft": "fake", "api": True, "settle_ms": 1000})
    send(body("plan", st["gen"], st["lines"], "connect"))
    t0 = time.monotonic()
    edited = [False]

    def hb():
        n = 0
        while True:
            time.sleep(1)
            n += 1
            try:
                send({"type": "hb", "seq": n})
                if not edited[0] and time.monotonic() - t0 > EDIT_AFTER_S:
                    edited[0] = True
                    st["gen"] += 1
                    st["lines"] = list(DRIVER)
                    send(body("plan", st["gen"], st["lines"], "edit"))
                    print("sent the driver's route as an edit", flush=True)
            except OSError:
                return

    threading.Thread(target=hb, daemon=True).start()
    buf = b""
    while True:
        data = conn.recv(65536)
        if not data:
            return
        buf += data
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            req = json.loads(line)
            print("req", req.get("op"), flush=True)
            if req.get("op") == "push":
                st["saved"], st["lines"] = st["lines"], parse(req["plan"])
                send({"type": "ack", "op": "push", "gen": req["gen"]})
                time.sleep(1)
                send(body("pushed", req["gen"], st["lines"]))
            elif req.get("op") == "rollback":
                st["lines"] = st["saved"]
                send({"type": "ack", "op": "rollback", "gen": req.get("gen")})
                send(body("rolled_back", req.get("gen"), st["lines"]))


s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", PORT))
s.listen(1)
while True:
    c, _ = s.accept()
    print("client", flush=True)
    try:
        serve(c)
    except (OSError, ValueError) as e:
        print("client gone", e, flush=True)
