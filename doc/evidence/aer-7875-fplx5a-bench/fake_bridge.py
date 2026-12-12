#!/usr/bin/env python3
"""fake_bridge.py -- a stand-in for xplane-fpl-bridge, for rehearsing xf7.py
by day (no X-Plane).  Speaks the plugin's protocol (hello, plan on connect,
a heartbeat a second, ack + pushed after a push, ack + rolled_back after a
rollback), and loads a pushed text the way X-Plane does with procedures it
does not have: en-route entries only, no procedure legs.  So every case with
a procedure reads back as "XP NO APP ..." and rolls back; that exercises the
hook's waits and the rollback path, not the procedure check itself.

    python3 fake_bridge.py [port]
"""
import json
import socket
import sys
import threading
import time

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 49820
NAV = {1: 1, 2: 2, 3: 4, 11: 512, 28: 2048}


def body(kind, gen, entries, reason=None):
    lines = ["I", "1100 Version", "CYCLE 2611 ", "NUMENR %d " % len(entries)]
    for e in entries:
        lines.append("%d %s %s 0.000000 %.6f %.6f " % (e["fms"], e["id"], e["via"], e["lat"], e["lon"]))
    m = {"type": kind, "gen": gen, "device": 0, "plan": "\n".join(lines) + "\n",
         "entries": {"primary": [{"type": e["type"], "id": e["id"], "alt": 0, "lat": e["lat"],
                                  "lon": e["lon"]} for e in entries], "approach": []},
         "dest": {"primary": 0, "approach": 0}}
    if reason:
        m["reason"] = reason
    return m


def serve(conn):
    state = {"entries": [], "saved": [], "gen": 1}
    lock = threading.Lock()

    def send(m):
        with lock:
            conn.sendall((json.dumps(m) + "\n").encode())

    send({"type": "hello", "proto": 1, "plugin": "fake", "xplane": 12441, "xplm": 440,
          "aircraft": "fake", "api": True, "settle_ms": 1000})
    send(body("plan", 1, [], "connect"))
    alive = [True]

    def hb():
        n = 0
        while alive[0]:
            try:
                send({"type": "hb", "seq": n})
            except OSError:
                return
            n += 1
            time.sleep(1)
    threading.Thread(target=hb, daemon=True).start()
    f = conn.makefile("rb")
    for raw in f:
        req = json.loads(raw)
        if req["op"] == "push":
            send({"type": "ack", "op": "push", "gen": req["gen"]})
            time.sleep(1)
            state["saved"] = state["entries"]
            ents, on = [], False
            for line in req["plan"].splitlines():
                p = line.split()
                if p and p[0] == "NUMENR":
                    on = True
                    continue
                if on and len(p) == 6:
                    ents.append({"fms": int(p[0]), "type": NAV[int(p[0])], "id": p[1], "via": p[2],
                                 "lat": float(p[4]), "lon": float(p[5])})
            state["entries"] = ents
            send(body("pushed", req["gen"], ents))
        elif req["op"] == "rollback":
            send({"type": "ack", "op": "rollback", "gen": req.get("gen")})
            state["entries"] = state["saved"]
            send(body("rolled_back", req.get("gen"), state["entries"]))
    alive[0] = False


s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", PORT))
s.listen(1)
while True:
    c, _ = s.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
