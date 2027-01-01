#!/usr/bin/env python3
"""xf5a.py -- FPLX5a (AER-7875, fix-gateway#494) bench probe: after an
in-flight plan load, which call sequence puts X-Plane's G1000 back on the leg
it was flying?

Runs ON the Beelink, detached, stdlib only, inside one sim-bench session (the
sim_follow.py on-start hook).  It is its own client of the in-sim plugin
(xplane-fpl-bridge, protocol 1; the bench's own gateway has crossfill off), and
it reads X-Plane's GPS over RREF on its own UDP port.  Nothing on the bench is
restarted or reconfigured.

Per leg ("case"), while X-Plane flies toward entry j:
  C0  X-Plane's desired course on the leg before any push (gps_course_degtm).
  a trial = push a plan (R1, the driver's own route as the gateway writes it,
            or R1U, R1 plus a user waypoint after AVOLS), then a METHOD: the
            plugin calls that should put X-Plane back toward entry j, timed
            from the push's ack or its read-back (pushed).
  a rollback trial = push R1U, roll it back at once, then (RB_<m>) the method
            timed from rolled_back.  RB_plugin is the plugin's own restore only.
  verdict (live, for choosing the next trial; the evidence is judged again
            from X-Plane's truth log): 7 to 15 s after the last call, X-Plane's
            entry is j and its desired course is within TOL of C0 (the leg) or
            of the direct-to course to entry j from where the call was made.

Files in --dir: raw.jsonl (every plugin line), live.jsonl (5 Hz: RREF values
and the plugin's entry), trials.jsonl (one row per trial), events.log.

    python3 xf5a.py --dir . [--xp 10.110.10.167] [--xp-port 49000] [--port 49820]
"""
import argparse
import json
import math
import os
import queue
import socket
import statistics
import struct
import threading
import time

TOL = 2.0          # deg, live verdict
C0_TOL = 4.0      # deg, X-Plane's course vs the leg computed from the plan
STOP_NM = 2.0      # no trial this close to the TO fix (turn anticipation)
GAP_S = 3.0        # between trials

DREFS = [
    ("crs", "sim/cockpit/radios/gps_course_degtm"),
    ("brg", "sim/cockpit2/radios/indicators/gps_bearing_deg_mag"),
    ("dme", "sim/cockpit2/radios/indicators/gps_dme_distance_nm"),
    ("xtk", "sim/cockpit2/radios/indicators/gps_xtk"),
    ("fromto", "sim/cockpit/radios/gps_fromto"),
    ("hmode", "sim/cockpit2/autopilot/heading_mode"),
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("trk", "sim/flightmodel/position/hpath"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("paused", "sim/time/paused"),
    ("magvar", "sim/flightmodel/position/magnetic_variation"),
] + [("id%d" % i, "sim/cockpit2/radios/indicators/gps_nav_id[%d]" % i) for i in range(5)]

# name -> list of (anchor, delay_s, op, which); which: "j" or "j-1" or "walk"
METHODS = {
    "A_dto": [("pushed", 0.0, "direct_to", "j")],
    "B_dest": [("pushed", 0.0, "set_dest", "j")],
    "C_walk": [("pushed", 0.0, "walk", "j")],
    "D_dto_late": [("pushed", 5.0, "direct_to", "j")],
    "E_dto_ack": [("ack", 0.3, "direct_to", "j")],
    "F_dest_dto": [("pushed", 0.0, "set_dest", "j"), ("pushed", 1.0, "direct_to", "j")],
    "G_dto_twice": [("pushed", 0.0, "direct_to", "j"), ("pushed", 2.0, "direct_to", "j")],
    "H_prev_dest": [("pushed", 0.0, "set_dest", "j-1"), ("pushed", 1.0, "set_dest", "j")],
}
BASE_ORDER = ["A_dto", "B_dest", "C_walk", "H_prev_dest", "E_dto_ack", "D_dto_late", "F_dest_dto", "G_dto_twice"]


def utc(t=None):
    t = time.time() if t is None else t
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


def dist_nm(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    c = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return 3440.065 * math.acos(max(-1.0, min(1.0, c)))


def brg_true(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def adiff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def plan_points(text):
    pts, on = [], False
    for line in text.splitlines():
        p = line.split()
        if p and p[0] == "NUMENR":
            on = True
            continue
        if on and len(p) >= 6:
            pts.append((p[1], float(p[4]), float(p[5])))
    return pts


class Probe:
    def __init__(self, a):
        self.a = a
        self.dir = os.path.abspath(a.dir)
        here = os.path.dirname(os.path.abspath(__file__))
        self.r1 = open(os.path.join(here, "r1.fms")).read()
        self.r1u = open(os.path.join(here, "r1u.fms")).read()
        self.pts = plan_points(self.r1)
        self.v = {}                  # latest RREF values by name
        self.v_t = 0.0
        self.dest = None             # plugin: primary active entry
        self.count = None
        self.gen = 0
        self.msgs = queue.Queue()
        self.sock = None
        self.sock_lock = threading.Lock()
        self.stop = threading.Event()
        self.best = None             # first method that passed
        self.var_sign = None         # mag = true - sign * |var| (learned)
        self.files = {k: open(os.path.join(self.dir, k + ".jsonl"), "a")
                      for k in ("raw", "live", "trials")}

    # --- records -----------------------------------------------------------
    def log(self, *x):
        line = utc() + " " + " ".join(str(v) for v in x)
        with open(os.path.join(self.dir, "events.log"), "a") as f:
            f.write(line + "\n")
        print(line, flush=True)

    def rec(self, kind, obj):
        f = self.files[kind]
        f.write(json.dumps(obj) + "\n")
        f.flush()

    def stopped(self):
        return self.stop.is_set() or os.path.exists(os.path.join(self.dir, "STOP"))

    # --- the plugin --------------------------------------------------------
    def plugin_loop(self):
        while not self.stopped():
            try:
                s = socket.create_connection((self.a.xp, self.a.port), timeout=3)
            except OSError:
                time.sleep(2)
                continue
            s.settimeout(1.0)
            with self.sock_lock:
                self.sock = s
            self.log("plugin: connected")
            buf = b""
            last = time.time()
            while not self.stopped():
                try:
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    last = time.time()
                except socket.timeout:
                    if time.time() - last > 5:
                        break
                    continue
                except OSError:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self.on_line(line.decode("utf-8", "replace").strip())
            with self.sock_lock:
                self.sock = None
            try:
                s.close()
            except OSError:
                pass
            self.log("plugin: link lost")
            time.sleep(2)

    def on_line(self, line):
        if not line:
            return
        t = time.time()
        if '"hb"' not in line:
            self.rec("raw", {"t": round(t, 3), "dir": "in", "line": line})
        try:
            m = json.loads(line)
        except ValueError:
            return
        kind = m.get("type")
        if kind == "active":
            d = m.get("dest") or []
            if d:
                self.dest = int(d[0])
            self.count = (m.get("count") or [None])[0]
        elif kind in ("plan", "pushed", "rolled_back"):
            g = m.get("gen")
            if isinstance(g, int):
                self.gen = max(self.gen, g)
            d = (m.get("dest") or {}).get("primary")
            if isinstance(d, int):
                self.dest = d
        if kind != "hb":
            self.msgs.put((t, m))

    def send(self, obj):
        line = json.dumps(obj)
        with self.sock_lock:
            s = self.sock
        if s is None:
            raise RuntimeError("no plugin link")
        s.sendall((line + "\n").encode())
        t = time.time()
        self.rec("raw", {"t": round(t, 3), "dir": "out", "line": line})
        return t

    def wait_msg(self, pred, timeout):
        end = time.time() + timeout
        while time.time() < end:
            try:
                t, m = self.msgs.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                break
            if pred(m):
                return t, m
        return None, None

    # --- X-Plane over RREF -------------------------------------------------
    def rref_loop(self):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.bind(("0.0.0.0", self.a.rref_port))
        u.settimeout(0.5)
        last_sub = 0.0

        def sub(freq):
            for i, (_, path) in enumerate(DREFS):
                pkt = b"RREF\0" + struct.pack("<ii", freq, 9100 + i) + path.encode().ljust(400, b"\0")
                u.sendto(pkt, (self.a.xp, self.a.xp_port))
        while not self.stopped():
            if time.time() - last_sub > 5:
                try:
                    sub(10)
                except OSError:
                    pass
                last_sub = time.time()
            try:
                data, _ = u.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                continue
            if not data.startswith(b"RREF"):
                continue
            body = data[5:]
            for k in range(len(body) // 8):
                idx, val = struct.unpack_from("<if", body, k * 8)
                if 9100 <= idx < 9100 + len(DREFS):
                    self.v[DREFS[idx - 9100][0]] = val
            self.v_t = time.time()
        try:
            sub(0)
        except OSError:
            pass

    def ident(self):
        return "".join(chr(int(self.v.get("id%d" % i, 0))) for i in range(5)
                       if 32 < int(self.v.get("id%d" % i, 0)) < 127)

    def live_loop(self):
        while not self.stopped():
            if time.time() - self.v_t < 2:
                row = {"t": round(time.time(), 2), "dest": self.dest, "id": self.ident()}
                for k, _ in DREFS:
                    if not k.startswith("id") and k in self.v:
                        row[k] = round(self.v[k], 6 if k in ("lat", "lon") else 3)
                self.rec("live", row)
            time.sleep(0.2)

    # --- geometry ----------------------------------------------------------
    def pos(self):
        return (self.v.get("lat", 0.0), self.v.get("lon", 0.0))

    def to_mag(self, true):
        var = self.v.get("magvar", 0.0)
        sign = self.var_sign if self.var_sign is not None else 1.0
        return (true - sign * var) % 360.0

    def leg_mag(self, j):
        a, b = self.pts[j - 1][1:], self.pts[j][1:]
        return self.to_mag(brg_true(a, b))

    def nm_to(self, j):
        return dist_nm(self.pos(), self.pts[j][1:])

    def learn_var(self, j, crs):
        t = brg_true(self.pts[j - 1][1:], self.pts[j][1:])
        var = self.v.get("magvar", 0.0)
        s = 1.0 if adiff((t - var) % 360, crs) <= adiff((t + var) % 360, crs) else -1.0
        if self.var_sign != s:
            self.var_sign = s
            self.log("magvar sign", s, "var", round(var, 2), "leg", j, "true", round(t, 1), "crs", round(crs, 1))

    def coupled(self):
        return (time.time() - self.v_t < 2 and int(self.v.get("hmode", 0)) == 2
                and int(self.v.get("servos", 0)) == 1 and int(self.v.get("paused", 0)) == 0)

    # --- one trial ---------------------------------------------------------
    def trial(self, name, j, c0, n):
        rb = name.startswith("RB_")
        meth = name[3:] if rb else name
        r1u = rb or name.endswith("+R1U")
        if name.endswith("+R1U"):
            meth = name[:-4]
        steps = [] if meth == "plugin" else METHODS[meth]
        text = self.r1u if r1u else self.r1
        row = {"case_j": j, "fix": self.pts[j][0], "trial": name, "n": n, "c0": round(c0, 2),
               "pre": {"dest": self.dest, "crs": self.v.get("crs"), "nm_to": round(self.nm_to(j), 2),
                       "lat": self.v.get("lat"), "lon": self.v.get("lon"), "trk": self.v.get("trk")}}
        while not self.msgs.empty():
            self.msgs.get_nowait()
        self.gen += 1
        gen = self.gen
        anchors = {}
        try:
            row["t_push"] = self.send({"op": "push", "gen": gen, "plan": text})
            t, _ = self.wait_msg(lambda m: m.get("type") == "ack" and m.get("op") == "push", 3)
            anchors["ack"] = t
            if t is None:
                row["verdict"] = "NO_ACK"
                return row
            # steps anchored on the ack run now, before the read-back
            sent = []
            for anc, d, op, which in steps:
                if anc == "ack":
                    self.wait_until(t + d)
                    sent += self.call(op, which, j)
            t, m = self.wait_msg(lambda m: m.get("type") == "pushed" and m.get("gen") == gen, 10)
            anchors["pushed"] = t
            if t is None:
                row["verdict"] = "NO_READBACK"
                return row
            ids = [e.get("id") for e in ((m.get("entries") or {}).get("primary") or [])]
            row["readback_ok"] = ids == [p[0] for p in plan_points(text)]
            base = t
            if rb:
                self.send({"op": "rollback", "gen": gen})
                t, m = self.wait_msg(lambda m: m.get("type") == "rolled_back", 10)
                anchors["rolled_back"] = t
                if t is None:
                    row["verdict"] = "NO_ROLLBACK"
                    return row
                base = t
                ids = [e.get("id") for e in ((m.get("entries") or {}).get("primary") or [])]
                row["rollback_ok"] = ids == [p[0] for p in self.pts]
                row["dest_after_rollback"] = (m.get("dest") or {}).get("primary")
            for anc, d, op, which in steps:
                if anc != "ack":
                    self.wait_until(base + d)
                    sent += self.call(op, which, j)
            row["calls"] = sent
            last = max([c["t"] for c in sent] + [base])
            dto = [c for c in sent if c["op"] == "direct_to"]
            row["dto_mag"] = round(dto[0]["dto_mag"], 2) if dto else None
            samples = []
            while time.time() < last + 15:
                samples.append((time.time() - last, self.dest, self.v.get("crs"), self.ident(),
                                self.v.get("xtk")))
                time.sleep(0.2)
            tail = [s for s in samples if s[0] >= 7 and s[2] is not None]
            row["tail_dest"] = sorted(set(s[1] for s in tail if s[1] is not None))
            row["tail_ident"] = sorted(set(s[3] for s in tail))
            crs = statistics.median(s[2] for s in tail) if tail else None
            row["tail_crs"] = round(crs, 2) if crs is not None else None
            row["tail_xtk"] = round(statistics.median(s[4] for s in tail if s[4] is not None), 3) if tail else None
            on_leg = crs is not None and adiff(crs, c0) <= TOL
            on_dto = crs is not None and row["dto_mag"] is not None and adiff(crs, row["dto_mag"]) <= TOL
            ok = bool(tail) and row["tail_dest"] == [j] and (on_leg or on_dto)
            row["verdict"] = "PASS" if ok else "FAIL"
            row["how"] = "leg" if on_leg else ("dto" if on_dto else None)
            return row
        except (RuntimeError, OSError) as e:
            row["verdict"] = "LINK " + str(e)
            return row
        finally:
            row["anchors"] = anchors

    def wait_until(self, t):
        while time.time() < t:
            time.sleep(0.02)

    def call(self, op, which, j):
        out = []
        idxs = list(range(1, j + 1)) if op == "walk" else [j - 1 if which == "j-1" else j]
        real = "set_dest" if op == "walk" else op
        for k, i in enumerate(idxs):
            if k:
                time.sleep(1.0)
            t = self.send({"op": real, "plan": "primary", "index": i})
            c = {"t": round(t, 3), "op": real, "index": i}
            if real == "direct_to":
                c["dto_mag"] = self.to_mag(brg_true(self.pos(), self.pts[i][1:]))
            out.append(c)
        return out

    # --- the night ---------------------------------------------------------
    def run(self):
        for fn in (self.plugin_loop, self.rref_loop, self.live_loop):
            threading.Thread(target=fn, daemon=True).start()
        self.log("start", "xp", self.a.xp, "plugin", self.a.port, "rref", self.a.rref_port)
        done, warned, last_dest, t_dest = set(), set(), None, time.time()
        stable = []
        coupled_since = None
        while not self.stopped():
            time.sleep(0.2)
            if not self.coupled() or self.sock is None or self.dest is None:
                coupled_since = None
                continue
            coupled_since = coupled_since or time.time()
            if time.time() - coupled_since < self.a.couple_s:
                continue
            if self.dest != last_dest:
                last_dest, t_dest, stable = self.dest, time.time(), []
                self.log("X-Plane entry", self.dest, self.ident(), "crs", round(self.v.get("crs", -1), 1))
            j = self.dest
            if j < 1 or j >= len(self.pts) - 1 or j in done:
                continue
            crs = self.v.get("crs")
            stable.append(crs)
            stable = stable[-25:]
            ok_stable = len(stable) >= 25 and max(adiff(c, stable[-1]) for c in stable) <= 0.5
            repro = j in self.a.repro and time.time() - t_dest >= 8
            min_nm = 1.5 if j == 1 else 2.5
            if not (ok_stable or repro) or self.nm_to(j) < min_nm:
                continue
            if ok_stable:
                self.learn_var(j, statistics.median(stable))
                c0 = statistics.median(stable)
                if adiff(c0, self.leg_mag(j)) > C0_TOL:
                    # X-Plane is not on the leg it should fly: not a baseline
                    if time.time() - t_dest > 60 and j not in warned:
                        warned.add(j)
                        self.log("entry", j, "course", round(c0, 1), "is not the leg's", round(self.leg_mag(j), 1))
                    continue
            else:
                c0 = self.leg_mag(j)
            self.log("CASE entry", j, self.pts[j][0], "C0", round(c0, 2), "leg_mag", round(self.leg_mag(j), 2),
                     "nm", round(self.nm_to(j), 1), "repro" if repro and not ok_stable else "")
            self.run_case(j, c0)
            done.add(j)
        self.log("stop")

    def run_case(self, j, c0):
        order = list(BASE_ORDER)
        if j == 1:
            order.remove("C_walk")
            order.remove("H_prev_dest")
        elif j == 2:
            order.remove("H_prev_dest")   # the same calls as C_walk
        todo = list(order)
        proven = set()
        n = 0
        last_ok = True
        while todo and not self.stopped():
            if self.nm_to(j) < STOP_NM:
                self.log("case", j, "too close to", self.pts[j][0], "-- trials left:", todo)
                break
            name = todo.pop(0)
            n += 1
            row = self.trial(name, j, c0, n)
            row["t_end"] = round(time.time(), 3)
            self.rec("trials", row)
            self.log("TRIAL", j, self.pts[j][0], name, row.get("verdict"), "crs", row.get("tail_crs"),
                     "c0", round(c0, 1), "dto", row.get("dto_mag"), "dest", row.get("tail_dest"),
                     "ident", row.get("tail_ident"))
            last_ok = row.get("verdict") == "PASS"
            base = name.split("+")[0]
            if last_ok and not name.startswith("RB_") and base not in proven:
                proven.add(base)
                if self.best is None:
                    self.best = base
                # prove it holds: again, with a changed plan, and through a rollback
                todo = [base, base + "+R1U", "RB_plugin", "RB_" + base] + [t for t in todo if t != base]
            if not todo and not proven:
                todo = ["RB_plugin"]
                proven.add("-")
            time.sleep(GAP_S)
        if not last_ok and self.best and not self.stopped():
            self.log("case", j, "ends off its leg; recovering with", self.best)
            row = self.trial(self.best, j, c0, n + 1)
            row["recovery"] = True
            self.rec("trials", row)
            self.log("RECOVERY", j, row.get("verdict"), "crs", row.get("tail_crs"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--port", type=int, default=49820)
    ap.add_argument("--rref-port", type=int, default=49075)
    ap.add_argument("--couple-s", type=float, default=10.0)
    ap.add_argument("--repro", default="", help="entries to try at once after X-Plane sequences to them, e.g. 2")
    ap.add_argument("--deadline", type=float, default=0, help="epoch s; stop then")
    a = ap.parse_args()
    a.repro = {int(x) for x in a.repro.split(",") if x}
    p = Probe(a)
    if a.deadline:
        threading.Timer(max(0, a.deadline - time.time()), p.stop.set).start()
    p.run()


if __name__ == "__main__":
    main()
