#!/usr/bin/env python3
"""fake_xp.py -- a day-time stand-in for X-Plane + xplane-fpl-bridge, to
rehearse xf5a.py (AER-7875).  Plugin protocol on --port (TCP), RREF on
--xp-port (UDP).  A toy G1000: a load puts it on entry 0; set_dest/direct_to
put it on entry j, but toward entry 2 it flies the NEXT leg's course (the
FPLX4 bench failure) unless entry 1 was set within the last 2 s (a walk).
The aircraft moves at 110 kt along its desired course.  Plumbing only: this
says nothing about what X-Plane does.

    python3 fake_xp.py --port 49821 --xp-port 49100 --start 1
"""
import argparse
import json
import math
import socket
import struct
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49821)
ap.add_argument("--xp-port", type=int, default=49100)
ap.add_argument("--start", type=int, default=1)
ap.add_argument("--plan", default="r1.fms")
a = ap.parse_args()

VAR = 12.0


def pts_of(text):
    out, on = [], False
    for line in text.splitlines():
        p = line.split()
        if p and p[0] == "NUMENR":
            on = True
            continue
        if on and len(p) >= 6:
            out.append((p[1], float(p[4]), float(p[5])))
    return out


def brg(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def dist(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    c = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return 3440.065 * math.acos(max(-1, min(1, c)))


text0 = open(a.plan).read()
S = {"text": text0, "pts": pts_of(text0), "dest": a.start, "mode": "leg", "crs_t": None,
     "last_dest1": 0.0, "gen": 1}
p0 = S["pts"][a.start - 1][1:]
p1 = S["pts"][a.start][1:]
S["pos"] = [p0[0] + 0.15 * (p1[0] - p0[0]), p0[1] + 0.15 * (p1[1] - p0[1])]
L = threading.Lock()
listeners = []


def desired_true():
    d, pts = S["dest"], S["pts"]
    if S["mode"] == "next" and d + 1 < len(pts):
        return brg(pts[d][1:], pts[d + 1][1:])
    if S["mode"] == "dto" and S["crs_t"] is not None:
        return S["crs_t"]
    if d == 0:
        return brg(S["pos"], pts[0][1:])
    return brg(pts[d - 1][1:], pts[d][1:])


def set_active(j, direct, natural=False):
    S["dest"] = j
    if natural:
        S["mode"] = "leg"
    elif j == 2 and time.time() - S["last_dest1"] > 2.0:
        S["mode"] = "next"
    elif direct:
        S["mode"], S["crs_t"] = "dto", brg(S["pos"], S["pts"][j][1:])
    else:
        S["mode"] = "leg"
    if j == 1:
        S["last_dest1"] = time.time()
    for f in listeners:
        f({"type": "active", "dest": [j, -1, 0, -1], "count": [len(S["pts"]), 0, 0, 0]})


def sim():
    while True:
        time.sleep(0.1)
        with L:
            c = math.radians(desired_true())
            step = 110 / 3600 * 0.1 / 60
            S["pos"][0] += step * math.cos(c)
            S["pos"][1] += step * math.sin(c) / math.cos(math.radians(S["pos"][0]))
            d = S["dest"]
            if 0 < d < len(S["pts"]) - 1 and dist(S["pos"], S["pts"][d][1:]) < 0.5:
                set_active(d + 1, False, natural=True)


def body(kind, gen):
    m = {"type": kind, "gen": gen, "device": 0, "plan": S["text"],
         "entries": {"primary": [{"type": 512, "id": p[0], "alt": 0, "lat": p[1], "lon": p[2]}
                                 for p in S["pts"]], "approach": []},
         "dest": {"primary": S["dest"], "approach": -1}}
    return m


def serve(conn):
    lock = threading.Lock()

    def send(m):
        with lock:
            conn.sendall((json.dumps(m) + "\n").encode())
    listeners.append(send)
    send({"type": "hello", "proto": 1, "plugin": "fake", "api": True, "settle_ms": 4000})
    with L:
        p = body("plan", S["gen"])
    p["reason"] = "connect"
    send(p)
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
    saved = None
    for raw in conn.makefile("rb"):
        req = json.loads(raw)
        op = req["op"]
        with L:
            if op == "push":
                saved = (S["text"], S["dest"])
                S["text"], S["pts"] = req["plan"], pts_of(req["plan"])
                send({"type": "ack", "op": "push", "gen": req["gen"]})
                set_active(0, False)
                S["mode"] = "leg"
            elif op == "rollback":
                S["text"], S["pts"] = saved[0], pts_of(saved[0])
                send({"type": "ack", "op": "rollback", "gen": req.get("gen")})
                set_active(0, False)
            elif op in ("set_dest", "direct_to"):
                send({"type": "ack", "op": op})
                set_active(req["index"], op == "direct_to")
        if op in ("push", "rollback"):
            time.sleep(4)
            with L:
                if op == "rollback":
                    set_active(saved[1], False)
                send(body("pushed" if op == "push" else "rolled_back", req.get("gen")))
    alive[0] = False
    listeners.remove(send)


def rref():
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.bind(("127.0.0.1", a.xp_port))
    subs = {}
    u.settimeout(0.1)
    while True:
        try:
            data, peer = u.recvfrom(1024)
            if data.startswith(b"RREF"):
                freq, idx = struct.unpack_from("<ii", data, 5)
                path = data[13:].split(b"\0")[0].decode()
                if freq:
                    subs[idx] = (path, peer)
                else:
                    subs.pop(idx, None)
        except socket.timeout:
            pass
        with L:
            pts = S["pts"]
            d = S["dest"]
            to = pts[d][1:] if 0 <= d < len(pts) else pts[0][1:]
            ident = pts[d][0] if 0 <= d < len(pts) else ""
            vals = {"gps_course_degtm": (desired_true() - VAR) % 360,
                    "gps_bearing_deg_mag": (brg(S["pos"], to) - VAR) % 360,
                    "gps_dme_distance_nm": dist(S["pos"], to), "gps_xtk": 0.0, "gps_fromto": 1,
                    "heading_mode": 2, "latitude": S["pos"][0], "longitude": S["pos"][1],
                    "hpath": desired_true(), "servos_on": 1, "paused": 0, "magnetic_variation": VAR}
        out = {}
        for idx, (path, peer) in subs.items():
            leaf = path.rsplit("/", 1)[1]
            if leaf.startswith("gps_nav_id["):
                k = int(leaf[11:-1])
                v = float(ord(ident[k])) if k < len(ident) else 0.0
            else:
                v = float(vals.get(leaf, 0.0))
            out.setdefault(peer, []).append(struct.pack("<if", idx, v))
        for peer, parts in out.items():
            u.sendto(b"RREF," + b"".join(parts), peer)


threading.Thread(target=sim, daemon=True).start()
threading.Thread(target=rref, daemon=True).start()
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", a.port))
s.listen(1)
while True:
    c, _ = s.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
