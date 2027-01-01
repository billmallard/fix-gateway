#!/usr/bin/env python3
"""fake_xs1.py -- a day-time stand-in for X-Plane, the in-sim plugin and the
sim-bench driver, to rehearse XPSTEER1's kit (AER-8339).  FPLX5's fake_xp5.py
(AER-8026), plus the GPS override.  Plumbing only: it says nothing about what
X-Plane does.

XPSTEER1's additions: DREF writes are applied.  While
``override_gps`` is 1 the GPS course and deviation are the written ones, the
GPS distance and cross-track freeze (XPB-030), and the aircraft flies a NAV
law on them (heading = course + 20 deg per dot, at most 45); otherwise it
flies X-Plane's own desired course.  The heading turns at most 3 deg/s, and
roll is reported as 7 x the turn rate.  The FMS keeps sequencing by position
either way.  ``--start-dest`` and ``--start-before`` place the aircraft on the
leg to that entry.

- The plugin protocol on --port (one client): hello, an empty connect plan,
  then the driver's plan --load-after s later (an edit, as on the bench).
  ``set_dest``/``direct_to`` move the active entry; a push is read back as
  sent.
- RREF on --xp-port, by dataref name: position, track, ground speed,
  indicated airspeed, altitude, magnetic variation (east negative, as
  X-Plane), the GPS course and the GPS ident.
- The aircraft flies X-Plane's desired course at --kt times --speed, and
  sequences 0.3 nm before each fix (XPB-001).  --mode app: the en-route plan
  ends at KSMX; one second after X-Plane sequences to it, the driver goes
  direct to the approach's first entry (GVO), and 5 s past RW30 direct to
  HANNU (the missed).  The approach legs come from the bench's procedures
  pack through pyEfis's loader, as xf5f.py builds our side.

    python fake_xp5.py --mode en --port 49821 --xp-port 49100 --speed 4
"""
import argparse
import json
import math
import os
import socket
import struct
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("--mode", choices=("en", "app"), default="en")
ap.add_argument("--port", type=int, default=49821)
ap.add_argument("--xp-port", type=int, default=49100)
ap.add_argument("--kt", type=float, default=110.0)
ap.add_argument("--speed", type=float, default=1.0)
ap.add_argument("--load-after", type=float, default=5.0)
ap.add_argument("--start-dest", type=int, default=1)
ap.add_argument("--start-before", type=float, default=0.0, help="nm before the entry; 0: the old 15 %%")
a = ap.parse_args()
HERE = os.path.dirname(os.path.abspath(__file__))
VAR = -11.7          # X-Plane's magnetic_variation here: east is negative


def brg(p, q):
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def dist(p, q):
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    c = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return 3440.065 * math.acos(max(-1, min(1, c)))


def pts_of(text):
    out, on = [], False
    for line in text.splitlines():
        p = line.split()
        if p and p[0] == "NUMENR":
            on = True
            continue
        if on and len(p) >= 6:
            out.append((p[1], float(p[4]), float(p[5]), int(p[0])))
    return out


NAV = {1: 1, 2: 2, 3: 4, 11: 512, 28: 2048}
if a.mode == "en":
    TEXT = open(os.path.join(HERE, "r1.fms")).read()
    APPROACH = []
else:
    TEXT = ("I\n1100 Version\nCYCLE 2611\nADEP KSBA\nADES KSMX\nDESRWY RW30\nAPP R30\nAPPTRANS GVO\n"
            "NUMENR 3\n1 KSBA ADEP 0.000000 34.426210 -119.840370\n"
            "11 GOLET DRCT 0.000000 34.281350 -119.864375\n1 KSMX ADES 0.000000 34.898920 -120.457580\n")
    sys.path.insert(0, os.path.join(HERE, "pyefis", "src"))
    from pyefis.flightplan import model, proc_load as L  # noqa: E402
    from pyefis.flightplan.procedures import ProcedureIndex  # noqa: E402
    idx = ProcedureIndex("/data/makerplane-data/procedures/current/procedures.sqlite")
    W = model.Waypoint
    p = model.FlightPlan(name="fake", waypoints=[W(id="KSBA", type="airport", lat=34.42621, lon=-119.84037),
                                                 W(id="GOLET", type="fix", lat=34.28135, lon=-119.864375),
                                                 W(id="KSMX", type="airport", lat=34.89892, lon=-120.45758)])
    L.insert(p, "approach", L.assemble(idx, idx.find("KSMX", "approach", "R30"), "GVO", None,
                                       magvar=-12.0, origin=None), "KSMX")
    ids = [w.id for w in p.waypoints]
    legs = p.waypoints[ids.index("GOLET") + 1:len(ids) - 1]
    APPROACH = [(w.id, w.lat, w.lon, 2048 if w.id.startswith("RW") else 512) for w in legs if w.id]
PRIMARY = pts_of(TEXT)

OV = {"on": 0.0, "crs": 0.0, "hdef": 0.0, "dme": 0.0, "hdg": None, "roll": 0.0}
S = {"loaded": False, "plan": "primary", "dest": [0, 0], "mode": "leg", "dto": None,
     "app_at": None, "map_at": None, "gen": 1}
_first = PRIMARY[1][1:3]
_before = PRIMARY[0][1:3]
S["pos"] = [_before[0] + 0.15 * (_first[0] - _before[0]), _before[1] + 0.15 * (_first[1] - _before[1])]
if a.mode == "app":
    S["pos"] = [_first[0] + 0.07, _first[1] - 0.0]
elif a.start_before > 0:
    _to, _fr = PRIMARY[a.start_dest][1:3], PRIMARY[a.start_dest - 1][1:3]
    _f = a.start_before / dist(_fr, _to)
    S["pos"] = [_to[0] + _f * (_fr[0] - _to[0]), _to[1] + _f * (_fr[1] - _to[1])]
L_ = threading.Lock()
listeners = []


def plan_pts():
    return PRIMARY if S["plan"] == "primary" else APPROACH


def cur():
    i = 0 if S["plan"] == "primary" else 1
    return S["dest"][i]


def desired_true():
    pts, d = plan_pts(), cur()
    if not S["loaded"] or not pts:
        return 0.0
    if S["mode"] == "dto" and S["dto"] is not None:
        return S["dto"]
    if d == 0:
        return brg(S["pos"], pts[0][1:3])
    return brg(pts[d - 1][1:3], pts[d][1:3])


def active():
    return {"type": "active", "dest": [S["dest"][0], -1, S["dest"][1], -1],
            "count": [len(PRIMARY) if S["loaded"] else 0, 0, len(APPROACH) if S["loaded"] else 0, 0]}


def tell(m):
    for f in list(listeners):
        try:
            f(m)
        except OSError:
            pass


def set_active(plan, j, direct):
    S["plan"] = plan
    S["dest"][0 if plan == "primary" else 1] = j
    S["mode"] = "dto" if direct else "leg"
    S["dto"] = brg(S["pos"], plan_pts()[j][1:3]) if direct else None
    tell(active())


def sim():
    dt = 0.1
    while True:
        time.sleep(dt)
        with L_:
            if not S["loaded"]:
                continue
            if OV["on"]:
                want = OV["crs"] - VAR + max(-45.0, min(45.0, 20.0 * OV["hdef"]))
            else:
                want = desired_true()
            if OV["hdg"] is None:
                OV["hdg"] = want
            turn = ((want - OV["hdg"] + 180) % 360 - 180)
            rate = max(-3.0, min(3.0, turn / 2.0)) * a.speed
            OV["hdg"] = (OV["hdg"] + rate * dt) % 360
            OV["roll"] = 7.0 * rate / a.speed
            c = math.radians(OV["hdg"])
            step = a.kt * a.speed / 3600 * dt / 60
            S["pos"][0] += step * math.cos(c)
            S["pos"][1] += step * math.sin(c) / math.cos(math.radians(S["pos"][0]))
            pts, d = plan_pts(), cur()
            t = time.time()
            if S["plan"] == "primary" and d == len(pts) - 1 and APPROACH:
                if S["app_at"] is None:
                    S["app_at"] = t + 1.0
                elif t >= S["app_at"]:
                    set_active("approach", 0, True)
            elif (0 < d or S["plan"] == "approach") and d < len(pts) - 1 \
                    and dist(S["pos"], pts[d][1:3]) < 0.3 * max(1.0, a.speed / 2):
                if S["plan"] == "approach" and pts[d][0].startswith("RW"):
                    if S["map_at"] is None:
                        S["map_at"] = t + 5.0 / a.speed
                    continue
                set_active(S["plan"], d + 1, False)
            if S["map_at"] is not None and t >= S["map_at"]:
                S["map_at"] = float("inf")
                j = next(i for i, p in enumerate(APPROACH) if p[0] == "HANNU")
                set_active("approach", j, True)


def text_now():
    return TEXT if S["loaded"] else "I\n1100 Version\nCYCLE 2611\nNUMENR 0\n"


def body(kind, gen, reason=None):
    pr = [{"type": NAV[p[3]], "id": p[0], "alt": 0, "lat": p[1], "lon": p[2]} for p in PRIMARY] if S["loaded"] else []
    apr = [{"type": p[3], "id": p[0], "alt": 0, "lat": p[1], "lon": p[2]} for p in APPROACH] if S["loaded"] else []
    m = {"type": kind, "gen": gen, "device": 0, "plan": text_now(), "entries": {"primary": pr, "approach": apr},
         "dest": {"primary": S["dest"][0], "approach": S["dest"][1]}}
    if reason:
        m["reason"] = reason
    return m


def serve(conn):
    lock = threading.Lock()

    def send(m):
        with lock:
            conn.sendall((json.dumps(m) + "\n").encode())
    listeners.append(send)
    send({"type": "hello", "proto": 1, "plugin": "fake5", "api": True, "settle_ms": 4000})
    with L_:
        send(body("plan", S["gen"], "connect"))
        send(active())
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
    for raw in conn.makefile("rb"):
        req = json.loads(raw)
        op = req.get("op")
        with L_:
            if op in ("set_dest", "direct_to"):
                send({"type": "ack", "op": op})
                set_active(req.get("plan", "primary"), int(req["index"]), op == "direct_to")
            elif op == "push":
                send({"type": "ack", "op": "push", "gen": req["gen"]})
            elif op == "hello":
                send({"type": "hello", "proto": 1, "plugin": "fake5", "api": True, "settle_ms": 4000})
        if op == "push":
            time.sleep(4)
            with L_:
                send(body("pushed", req["gen"]))
    alive[0] = False
    listeners.remove(send)


def driver_load():
    time.sleep(a.load_after)
    with L_:
        S["loaded"] = True
        S["gen"] += 1
        S["dest"] = [a.start_dest, 0]
        tell(body("plan", S["gen"], "edit"))
        tell(active())


def rref():
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.bind(("127.0.0.1", a.xp_port))
    subs = {}
    u.settimeout(0.1)
    while True:
        try:
            data, peer = u.recvfrom(1024)
            if data.startswith(b"DREF") and len(data) == 509:
                value, path = struct.unpack("<xxxxxf500s", data)
                leaf = path.rstrip(b"\0").decode().rsplit("/", 1)[1]
                with L_:
                    if leaf == "override_gps":
                        if value and not OV["on"]:
                            OV["dme"] = dist(S["pos"], plan_pts()[cur()][1:3]) if S["loaded"] else 0.0
                        OV["on"] = value
                    elif leaf == "gps_course_degtm":
                        OV["crs"] = value
                    elif leaf == "gps_hdef_dot":
                        OV["hdef"] = value
            elif data.startswith(b"RREF"):
                freq, idx = struct.unpack_from("<ii", data, 5)
                path = data[13:].split(b"\0")[0].decode()
                if freq:
                    subs[idx] = (path, peer)
                else:
                    subs.pop(idx, None)
        except socket.timeout:
            pass
        with L_:
            pts, d = plan_pts(), cur()
            ident = pts[d][0] if S["loaded"] and 0 <= d < len(pts) else ""
            trk = OV["hdg"] if OV["hdg"] is not None else desired_true()
            own = ((desired_true() + VAR) % 360, 0.0)
            crs, hdef = (OV["crs"], OV["hdef"]) if OV["on"] else own
            dme = OV["dme"] if OV["on"] else (dist(S["pos"], pts[d][1:3]) if S["loaded"] and 0 <= d < len(pts) else 0.0)
            vals = {"gps_course_degtm": crs, "gps_hdef_dot": hdef, "hsi_hdef_dots_pilot": hdef,
                    "latitude": S["pos"][0], "longitude": S["pos"][1],
                    "hpath": trk, "mag_psi": (trk + VAR) % 360, "phi": OV["roll"],
                    "groundspeed": a.kt * a.speed / 1.943844, "indicated_airspeed": a.kt,
                    "altitude_ft_pilot": 4000.0, "magnetic_variation": VAR, "heading_mode": 2, "paused": 0,
                    "servos_on": 1, "override_gps": OV["on"], "destination_index": d,
                    "gps_dme_distance_nm": dme, "gps_xtk": 0.0, "HSI_source_select_pilot": 2,
                    "gps_fromto": 1}
        out = {}
        for idx, (path, peer) in list(subs.items()):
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
threading.Thread(target=driver_load, daemon=True).start()
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", a.port))
s.listen(1)
while True:
    c, _ = s.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
