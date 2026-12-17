#!/usr/bin/env python3
"""xf5f.py -- bench side of FPLX5's follower (AER-8026, fix-gateway#555): the
definition of done's X-Plane run per GPSSRC value.

Runs ON the Beelink, started by session.sh beside a private gateway built from
the FPLX5 branch (netfix 3492, the flight plan engine, the xplane plugin's
crossfill and RREF rows).  Three jobs:

- **The relay.**  The private gateway's crossfill connects to 127.0.0.1:49831;
  this passes every line to and from the in-sim plugin (X-Plane:49820), and can
  put a request of its own on the plugin's side: ``set_dest`` or ``direct_to``,
  standing in for a pilot's Activate Leg or Direct-To on the sim's G1000.  The
  plugin's ack for one goes to the gateway, which ignores acks.
- **What X-Plane flies.**  Its GPS ident and desired course over RREF (own
  port), as the truth the steps are judged against, beside the plugin's
  reported entries (from the relay).
- **The session.**  The plan commit (pyEfis's FixBridge, the editor's writer,
  and its procedure loader), GPSSRC, the injections, and the steps:

  en1  GPSSRC 1, KSBA RZS GVO V27..: the initial follow; each natural
       sequence (our engine on X-Plane's fix within 25 s); toward GVO, a
       pilot Direct-To back to RZS, an Activate Leg on to GOLET, and a
       Direct-To GVO, each followed within 8 s.
  app1 GPSSRC 1, GOLET then KSMX RNAV 30 via GVO and the missed: the
       initial follow, each sequence, approach activation (the driver's)
       followed within 8 s, and the missed: RESUME within 6 s of X-Plane
       leaving the MAP while our engine is suspended there.
  en0  GPSSRC 0, the en1 route: our engine activated on X-Plane's leg; each
       natural sequence with no XP LEG DIFFERS and no FPLCMD from the
       gateway; toward GVO an Activate Leg on to GOLET on X-Plane: XP LEG
       DIFFERS 18 to 27 s later, partial, no FPLCMD; then back to GVO: the
       message clears.

Files in --dir: events.log, steps.jsonl (one row per step, PASS/FAIL),
bus.csv (2 Hz), xp.jsonl (5 Hz: X-Plane's ident, course, position, entries),
plugin.jsonl (the relay's lines without plan bodies or entries), raw.jsonl
(every line: X-Plane's read-backs carry its licensed nav data, so it is never
committed).

    python xf5f.py --dir D --xp 10.110.10.167 --mode en1 [--deadline EPOCH]
    python xf5f.py --dir D --xp 127.0.0.1 --xp-port 49100 --plugin-port 49821 --mode en1   # rehearsal
"""
import argparse
import csv
import json
import math
import os
import socket
import struct
import sys
import threading
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "pyefis", "src"))

from nfx import NFX  # noqa: E402
from nfxdb import NfxDb  # noqa: E402

PACKS = "/data/makerplane-data"
PROCS = PACKS + "/procedures/current/procedures.sqlite"
APTS = PACKS + "/navdata/current/airports.sqlite"

BUS_KEYS = ["GPSSRC", "FPLACTLEG", "FPLSTATE", "FPLSUSPMAP", "FPLCMD", "FPLCMDACK", "FPLMSG",
            "XFSTAT", "XFMSG", "FPLSEQ", "FPLLDSEQ", "FPLCOUNT", "LAT", "LONG", "EXTCRS", "GS", "IAS"]
IDENT_LEN = 8
DREFS = [("crs", "sim/cockpit/radios/gps_course_degtm"),
         ("lat", "sim/flightmodel/position/latitude"),
         ("lon", "sim/flightmodel/position/longitude"),
         ("hmode", "sim/cockpit2/autopilot/heading_mode"),
         ("paused", "sim/time/paused")] + \
        [("id%d" % i, "sim/cockpit2/radios/indicators/gps_nav_id[%d]" % i) for i in range(IDENT_LEN)]

FOLLOW_S = 8.0       # a pilot action followed within this
WINDOW_S = 20.0      # follow_window_s
SEQ_S = 25.0         # a sequence: our engine on X-Plane's fix within the window and 5 s
QUIET_S = 30.0       # no new injection within this of the last event


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def dist_nm(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    c = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return 3440.065 * math.acos(max(-1.0, min(1.0, c)))


class Run:
    def __init__(self, a):
        self.a = a
        self.dir = os.path.abspath(a.dir)
        self.c = NFX(port=a.nfx_port)
        self.lock = threading.Lock()
        # the relay
        self.gw = None
        self.up = None
        self.xp = {"dest": None, "count": None, "plan": None}
        self.plugin_lines = 0
        # X-Plane over RREF
        self.v = {}
        self.v_t = 0.0
        self.bus = {}
        self.events = []      # (t, kind) of injections, for QUIET_S
        self.files = {k: open(os.path.join(self.dir, k), "a")
                      for k in ("raw.jsonl", "plugin.jsonl", "xp.jsonl", "steps.jsonl")}

    # --- records ---------------------------------------------------------------
    def log(self, *parts):
        line = "%s %s" % (now(), " ".join(str(p) for p in parts))
        print(line, flush=True)
        with open(os.path.join(self.dir, "events.log"), "a") as f:
            f.write(line + "\n")

    def rec(self, name, obj):
        with self.lock:
            f = self.files[name]
            f.write(json.dumps(obj) + "\n")
            f.flush()

    def step(self, name, ok, **detail):
        row = {"t": now(), "step": name, "result": "PASS" if ok else "FAIL"}
        row.update(detail)
        self.rec("steps.jsonl", row)
        self.log("STEP", name, row["result"], json.dumps(detail)[:600])

    def stopped(self):
        return os.path.exists(os.path.join(self.dir, "STOP")) or \
            (self.a.deadline and time.time() > self.a.deadline)

    # --- the relay ---------------------------------------------------------------
    def relay(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.a.relay_port))
        srv.listen(1)
        srv.settimeout(1.0)
        while not self.stopped():
            try:
                gw, _ = srv.accept()
            except socket.timeout:
                continue
            try:
                up = socket.create_connection((self.a.xp, self.a.plugin_port), timeout=3)
            except OSError as e:
                self.log("relay: no plugin at %s:%d (%s)" % (self.a.xp, self.a.plugin_port, e))
                gw.close()
                time.sleep(2)
                continue
            self.log("relay: gateway connected, plugin linked")
            self.gw, self.up = gw, up
            done = threading.Event()
            for src, dst, tag in ((gw, up, "out"), (up, gw, "in")):
                threading.Thread(target=self.pump, args=(src, dst, tag, done), daemon=True).start()
            while not done.is_set() and not self.stopped():
                time.sleep(0.2)
            for s in (gw, up):
                try:
                    s.close()
                except OSError:
                    pass
            self.gw = self.up = None
            self.log("relay: link closed")
        srv.close()

    def pump(self, src, dst, tag, done):
        buf = b""
        src.settimeout(1.0)
        while not done.is_set() and not self.stopped():
            try:
                data = src.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            try:
                dst.sendall(data)
            except OSError:
                break
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self.saw(tag, line.decode("utf-8", "replace").strip())
        done.set()

    def saw(self, tag, line, injected=False):
        if not line:
            return
        t = round(time.time(), 3)
        if '"hb"' in line:
            return
        self.rec("raw.jsonl", {"t": t, "dir": tag, "line": line, "inj": injected})
        try:
            m = json.loads(line)
        except ValueError:
            return
        keep = {k: m[k] for k in ("type", "op", "plan", "index", "gen", "dest", "count", "reason") if k in m}
        if m.get("type") in ("plan", "pushed", "rolled_back"):
            keep.pop("plan", None)
            keep["entries"] = {k: [e.get("id") for e in v] for k, v in (m.get("entries") or {}).items()}
            with self.lock:
                self.xp["plan"] = m
                d = m.get("dest") or {}
                self.xp["dest"] = [d.get("primary", -1), -1, d.get("approach", -1), -1]
        elif m.get("type") == "active":
            with self.lock:
                self.xp["dest"], self.xp["count"] = m.get("dest"), m.get("count")
        self.rec("plugin.jsonl", {"t": t, "dir": tag, "inj": injected, "msg": keep})

    def inject(self, op, index, why):
        up = self.up
        if up is None:
            self.log("inject: no link for", op, index)
            return None
        line = json.dumps({"op": op, "plan": "primary", "index": index})
        up.sendall((line + "\n").encode())
        self.saw("out", line, injected=True)
        self.events.append((time.time(), why))
        self.log("INJECT", why, line)
        return time.time()

    # --- X-Plane over RREF ---------------------------------------------------------
    def rref(self):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.bind(("0.0.0.0", self.a.rref_port))
        u.settimeout(0.5)
        last = 0.0

        def sub(freq):
            for i, (_n, path) in enumerate(DREFS):
                pkt = b"RREF\0" + struct.pack("<ii", freq, 9200 + i) + path.encode().ljust(400, b"\0")
                u.sendto(pkt, (self.a.xp, self.a.xp_port))
        while not self.stopped():
            if time.time() - last > 5:
                try:
                    sub(10)
                except OSError:
                    pass
                last = time.time()
            try:
                data, _ = u.recvfrom(8192)
            except (socket.timeout, OSError):
                continue
            if not data.startswith(b"RREF"):
                continue
            body = data[5:]
            for k in range(len(body) // 8):
                idx, val = struct.unpack_from("<if", body, k * 8)
                if 9200 <= idx < 9200 + len(DREFS):
                    self.v[DREFS[idx - 9200][0]] = val
            self.v_t = time.time()
        try:
            sub(0)
        except OSError:
            pass

    def xp_ident(self):
        return "".join(chr(int(self.v.get("id%d" % i, 0))) for i in range(IDENT_LEN)
                       if 32 < int(self.v.get("id%d" % i, 0)) < 127)

    def pos(self):
        return (self.v.get("lat", 0.0), self.v.get("lon", 0.0))

    # --- our bus -------------------------------------------------------------------
    def buslog(self):
        path = os.path.join(self.dir, "bus.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["t"] + BUS_KEYS + ["OURID", "XPID", "XPCRS", "XPDEST"])
            while not self.stopped():
                row = {k: self.c.read(k)[0] for k in BUS_KEYS}
                try:
                    act = int(float(row["FPLACTLEG"]))
                except ValueError:
                    act = 0
                ours = self.c.read("FPL%dID" % act)[0] if act > 0 else ""
                with self.lock:
                    self.bus = dict(row, OURID=ours)
                    dest = self.xp["dest"]
                w.writerow([round(time.time(), 2)] + [row[k] for k in BUS_KEYS] +
                           [ours, self.xp_ident(), round(self.v.get("crs", -1), 2), dest])
                f.flush()
                self.rec("xp.jsonl", {"t": round(time.time(), 2), "id": self.xp_ident(),
                                      "crs": round(self.v.get("crs", -1), 2), "lat": self.v.get("lat"),
                                      "lon": self.v.get("lon"), "dest": dest})
                time.sleep(0.5)

    def b(self, key):
        with self.lock:
            return self.bus.get(key)

    def ib(self, key):
        try:
            return int(float(self.b(key)))
        except (TypeError, ValueError):
            return None

    def wait(self, cond, timeout):
        end = time.time() + timeout
        while time.time() < end and not self.stopped():
            v = cond()
            if v:
                return v
            time.sleep(0.25)
        return cond()

    def matched(self):
        ours, xp = self.b("OURID"), self.xp_ident()
        return bool(ours) and ours == xp

    # --- the plan ---------------------------------------------------------------------
    def publish(self, plan):
        from pyefis.flightplan import fixbridge
        specs = {k: t for k, t, _ in fixbridge.route_key_specs()}
        specs.update({k: t for k, t, _ in fixbridge.segment_code_key_specs()})
        mod = type("fixmod", (), {})()
        mod.db = NfxDb(self.c, specs)
        br = fixbridge.FixBridge(mod)
        if not (br.available and br.segment_codes):
            raise RuntimeError("FixBridge probe: route keys %s, coded fields %s"
                               % (br.available, br.segment_codes))
        br.publish(plan)

    def plan(self):
        import sqlite3
        from pyefis.flightplan import airways, model
        from pyefis.flightplan import proc_load as L
        from pyefis.flightplan.procedures import ProcedureIndex
        W = model.Waypoint

        def airport(icao):
            with sqlite3.connect(APTS) as c:
                lat, lon = c.execute("select lat, lon from airports where icao=?", (icao[1:],)).fetchone()
            return W(id=icao, type="airport", lat=lat, lon=lon)
        ksba, ksmx = airport("KSBA"), airport("KSMX")
        if self.a.mode in ("app1", "app0"):
            golet = W(id="GOLET", type="fix", lat=34.281350, lon=-119.864375)
            p = model.FlightPlan(name="FPLX5 app1", waypoints=[ksba, golet, ksmx])
            idx = ProcedureIndex(PROCS)
            proc = idx.find("KSMX", "approach", "R30")
            segs = L.assemble(idx, proc, "GVO", None, magvar=-12.0, origin=None)
            L.insert(p, "approach", segs, "KSMX")
            return p
        rzs = W(id="RZS", type="vor", lat=34.509533, lon=-119.770989)
        gvo = W(id="GVO", type="vor", lat=34.53131944, lon=-120.09108889)
        p = model.FlightPlan(name="FPLX5 %s" % self.a.mode, waypoints=[ksba, rzs, gvo, ksmx])
        p.insert_airway(2, "V27", "AVOLS", airways.AirwayGraph(PROCS))
        return p

    def our_slot(self, ident):
        # read now, not from the 2 Hz snapshot, which may not have caught up
        try:
            n = int(float(self.c.read("FPLCOUNT")[0]))
        except ValueError:
            n = 0
        for k in range(1, n + 1):
            if self.c.read("FPL%dID" % k)[0] == ident:
                return k
        return None

    def pilot_cmd(self, text):
        """A pilot's command to our engine, as the editor writes one."""
        cmd = self.c.read("FPLCMD")[0].split()
        try:
            ack = abs(int(float(self.c.read("FPLCMDACK")[0])))
        except ValueError:
            ack = 0
        seq = max(int(cmd[0]) if cmd and cmd[0].isdigit() else 0, ack) + 1
        self.c.write("FPLCMD", "%d %s" % (seq, text))
        self.log("PILOT", "%d %s" % (seq, text))

    def fplcmd(self):
        return self.c.read("FPLCMD")[0]

    # --- the session --------------------------------------------------------------------
    def setup(self):
        self.log("waiting for the driver's plan in X-Plane")
        want = 3 if self.a.mode in ("app1", "app0") else 14
        got = self.wait(lambda: (self.xp["count"] or [0])[0] >= want or None, 600)
        self.log("X-Plane's plan", "count", self.xp["count"], "dest", self.xp["dest"])
        if not got:
            self.step("setup", False, why="the driver's plan never reached X-Plane", count=self.xp["count"])
            return False
        time.sleep(3)
        plan = self.plan()
        self.log("our plan:", " ".join(w.id or "-" for w in plan.waypoints))
        seq0 = self.ib("FPLSEQ") or 0
        self.publish(plan)
        loaded = self.wait(lambda: (self.ib("FPLLDSEQ") or 0) > seq0 or None, 15)
        instep = self.wait(lambda: self.ib("XFSTAT") in (1, 3) or None, 30)
        detail = {"fplldseq": self.b("FPLLDSEQ"), "fplmsg": self.b("FPLMSG"), "xfstat": self.b("XFSTAT"),
                  "xfmsg": self.b("XFMSG"), "count": self.b("FPLCOUNT")}
        self.step("setup: our plan loaded and equal to X-Plane's", bool(loaded and instep), **detail)
        if not (loaded and instep):
            return False
        gpssrc = 0 if self.a.mode in ("en0", "app0") else 1
        self.c.write("GPSSRC", gpssrc)
        self.log("GPSSRC", gpssrc)
        t0 = time.time()
        if gpssrc == 0:
            # our engine on the HSI: the pilot activates it on X-Plane's leg
            # X-Plane's ident over RREF may lag the setup by a second or
            # more (2026-12-15 and -16: ACT 0, BAD SLOT): wait for it, and
            # try again if X-Plane sequenced in between.
            self.wait(lambda: bool(self.xp_ident()), 30)
            ok, k = False, None
            for _ in range(3):
                k = self.our_slot(self.xp_ident())
                self.pilot_cmd("ACT %d" % (k or 0))
                ok = self.wait(self.matched, 10)
                if ok:
                    break
            self.step("initial: our engine activated on X-Plane's leg", bool(ok), slot=k,
                      ours=self.b("OURID"), xp=self.xp_ident())
        else:
            # within the window of X-Plane's last change, which may come after
            # GPSSRC is set: so up to 60 s, with the lag recorded
            cmd0 = self.fplcmd()
            ok = self.wait(self.matched, 60)
            self.step("initial: our engine follows X-Plane", bool(ok), after_s=round(time.time() - t0, 1),
                      fplcmd=self.fplcmd(), before=cmd0, ours=self.b("OURID"), xp=self.xp_ident(),
                      xfmsg=self.b("XFMSG"))
        return True

    def quiet(self):
        return not self.events or time.time() - self.events[-1][0] > QUIET_S

    def watch_sequences(self, until):
        """Each change of X-Plane's ident not made by an injection: our engine
        on X-Plane's fix within SEQ_S; with GPSSRC 0 no XP LEG DIFFERS and no
        FPLCMD from the gateway on the way."""
        last = self.xp_ident()
        while not self.stopped() and not until():
            time.sleep(0.25)
            cur = self.xp_ident()
            if not cur or cur == last:
                continue
            prev, last = last, cur
            if not self.quiet():
                continue
            if self.a.mode in ("app1", "app0") and cur == "KSMX":
                # X-Plane on its airport, a second before the driver activates
                # the approach: not a leg our engine follows (by design).
                continue
            t0, cmd0 = time.time(), self.fplcmd()
            seen = set()
            ok = self.wait(lambda: (seen.add(self.b("XFMSG")) or self.matched()), SEQ_S)
            detail = {"from": prev, "to": cur, "lag_s": round(time.time() - t0, 1), "ours": self.b("OURID"),
                      "fplcmd_before": cmd0, "fplcmd_after": self.fplcmd(), "xfmsgs": sorted(m for m in seen if m)}
            if self.a.mode == "app0" and cur == "HANNU":
                continue    # the missed: its own step
            if self.a.mode in ("en0", "app0"):
                ok = ok and not any("LEG DIFFERS" in (m or "") for m in seen) and cmd0 == self.fplcmd()
            self.step("sequence %s -> %s" % (prev, cur), bool(ok), **detail)

    def pilot_action(self, name, op, index, want_cmd):
        cmd0 = self.fplcmd()
        t = self.inject(op, index, name)
        if t is None:
            self.step(name, False, why="no link")
            return
        got = self.wait(lambda: self.fplcmd() != cmd0 and self.matched(), FOLLOW_S)
        cmd = self.fplcmd()
        verb = cmd.split()[1] if len(cmd.split()) > 1 else ""
        self.step(name, bool(got) and verb in want_cmd, after_s=round(time.time() - t, 1), fplcmd=cmd,
                  before=cmd0, ours=self.b("OURID"), xp=self.xp_ident(), xfmsg=self.b("XFMSG"),
                  xp_crs=round(self.v.get("crs", -1), 1))

    def toward(self, ident, min_nm, fix):
        return self.xp_ident() == ident and self.matched() and self.quiet() and dist_nm(self.pos(), fix) > min_nm

    def en1(self):
        gvo = (34.53131944, -120.09108889)
        t = threading.Thread(target=self.watch_sequences, args=(lambda: False,), daemon=True)
        t.start()
        if not self.wait(lambda: self.toward("GVO", 6.0, gvo), 900):
            self.step("injections", False, why="never established toward GVO with room", xp=self.xp_ident())
            return
        time.sleep(5)
        # Activate Leg two entries on: a jump, so a pilot action, followed at
        # once.  (One entry on reads as a sequence and waits for the window,
        # by design; a Direct-To to a fix already passed is undone by X-Plane
        # within 0.1 s: both measured on 2026-12-15, session 5a8602431bd2.)
        self.pilot_action("pilot Activate Leg KWANG (two on) on X-Plane", "set_dest", 4, ("ACT",))
        time.sleep(20)
        self.pilot_action("pilot Direct-To GVO on X-Plane", "direct_to", 2, ("DTO",))
        while not self.stopped():
            time.sleep(1)

    def app1(self):
        t = threading.Thread(target=self.watch_sequences, args=(lambda: False,), daemon=True)
        t.start()
        # approach activation: X-Plane's ident becomes the approach's first fix
        cmd0 = self.fplcmd()
        got = self.wait(lambda: self.xp_ident() == "GVO" or None, 1500)
        if not got:
            self.step("approach activation", False, why="X-Plane never on GVO", xp=self.xp_ident())
            return
        t0 = time.time()
        self.events.append((t0, "approach activation"))
        # Our engine may be on GVO already, by its own sequencing past GOLET
        # (X-Plane's airport leg before the approach is not followed): then
        # nothing needs writing.
        ok = self.wait(self.matched, FOLLOW_S)
        self.step("approach activation (the driver's direct-to GVO)", bool(ok),
                  after_s=round(time.time() - t0, 1), fplcmd=self.fplcmd(), before=cmd0,
                  ours=self.b("OURID"), xp=self.xp_ident(), xfmsg=self.b("XFMSG"))
        # the missed: our engine suspends at the MAP; X-Plane goes on to HANNU
        got = self.wait(lambda: self.ib("FPLSUSPMAP") == 1 or None, 1500)
        self.log("our engine at the MAP:", bool(got), self.b("FPLSTATE"), self.b("OURID"))
        cmd0 = self.fplcmd()
        got = self.wait(lambda: self.xp_ident() == "HANNU" or None, 600)
        if not got:
            self.step("the missed", False, why="X-Plane never on HANNU", xp=self.xp_ident(),
                      suspmap=self.b("FPLSUSPMAP"))
            return
        t0 = time.time()
        self.events.append((t0, "missed"))
        ok = self.wait(lambda: self.matched() and "RESUME" in self.fplcmd(), 6)
        self.step("the missed: RESUME at X-Plane's HANNU", bool(ok), after_s=round(time.time() - t0, 1),
                  fplcmd=self.fplcmd(), before=cmd0, ours=self.b("OURID"), xp=self.xp_ident(),
                  suspmap=self.b("FPLSUSPMAP"), state=self.b("FPLSTATE"))
        while not self.stopped():
            time.sleep(1)

    def app0(self):
        """GPSSRC 0 through the approach: our engine sequences into it by
        itself; at the missed it sits suspended at the MAP while X-Plane goes
        on, so the legs differ until the pilot resumes."""
        t = threading.Thread(target=self.watch_sequences, args=(lambda: False,), daemon=True)
        t.start()
        got = self.wait(lambda: self.xp_ident() == "GVO" or None, 1500)
        if not got:
            self.step("approach activation", False, why="X-Plane never on GVO", xp=self.xp_ident())
            return
        t0, cmd0, seen = time.time(), self.fplcmd(), set()
        ok = self.wait(lambda: (seen.add(self.b("XFMSG")) or (self.matched() and time.time() - t0 > 25)), 30)
        self.step("approach activation: no message, nothing written", bool(ok)
                  and not any("LEG" in (m or "") and "SET" not in (m or "") for m in seen)
                  and self.fplcmd() == cmd0, ours=self.b("OURID"), xp=self.xp_ident(),
                  xfmsgs=sorted(m for m in seen if m), fplcmd=self.fplcmd(), before=cmd0)
        got = self.wait(lambda: self.ib("FPLSUSPMAP") == 1 or None, 1500)
        self.log("our engine at the MAP:", bool(got), self.b("FPLSTATE"), self.b("OURID"))
        cmd0 = self.fplcmd()
        got = self.wait(lambda: self.xp_ident() == "HANNU" or None, 600)
        if not got:
            self.step("the missed", False, why="X-Plane never on HANNU", xp=self.xp_ident(),
                      suspmap=self.b("FPLSUSPMAP"))
            return
        t0 = time.time()
        self.events.append((t0, "missed"))
        early = self.wait(lambda: "LEG DIFFERS" in (self.b("XFMSG") or ""), 17)
        got = self.wait(lambda: "LEG DIFFERS" in (self.b("XFMSG") or ""), 10)
        self.step("the missed: XP LEG DIFFERS after the window, nothing written", bool(got) and not early
                  and self.ib("XFSTAT") == 3 and self.fplcmd() == cmd0, after_s=round(time.time() - t0, 1),
                  xfmsg=self.b("XFMSG"), xfstat=self.b("XFSTAT"), fplcmd=self.fplcmd(), before=cmd0,
                  ours=self.b("OURID"), xp=self.xp_ident(), suspmap=self.b("FPLSUSPMAP"))
        t0 = time.time()
        self.pilot_cmd("RESUME")
        ok = self.wait(lambda: self.matched() and "LEG DIFFERS" not in (self.b("XFMSG") or ""), 6)
        self.step("the pilot resumes our engine: the message clears", bool(ok),
                  after_s=round(time.time() - t0, 1), xfmsg=self.b("XFMSG"), xfstat=self.b("XFSTAT"),
                  ours=self.b("OURID"), xp=self.xp_ident())
        while not self.stopped():
            time.sleep(1)

    def en0(self):
        gvo = (34.53131944, -120.09108889)
        t = threading.Thread(target=self.watch_sequences, args=(lambda: False,), daemon=True)
        t.start()
        if not self.wait(lambda: self.toward("GVO", 6.0, gvo), 900):
            self.step("injection", False, why="never established toward GVO with room", xp=self.xp_ident())
            return
        time.sleep(5)
        cmd0 = self.fplcmd()
        t0 = self.inject("set_dest", 3, "pilot Activate Leg GOLET on X-Plane (GPSSRC 0)")
        early = self.wait(lambda: "LEG DIFFERS" in (self.b("XFMSG") or ""), 17)
        got = self.wait(lambda: "LEG DIFFERS" in (self.b("XFMSG") or ""), 10)
        self.step("XP LEG DIFFERS after the window, nothing written", bool(got) and not early
                  and self.ib("XFSTAT") == 3 and self.fplcmd() == cmd0,
                  after_s=round(time.time() - t0, 1), xfmsg=self.b("XFMSG"), xfstat=self.b("XFSTAT"),
                  fplcmd=self.fplcmd(), before=cmd0, ours=self.b("OURID"), xp=self.xp_ident())
        time.sleep(3)
        t0 = self.inject("set_dest", 2, "back to GVO on X-Plane")
        ok = self.wait(lambda: "LEG DIFFERS" not in (self.b("XFMSG") or "") and self.matched(), 6)
        self.step("the message clears when X-Plane is back on our leg", bool(ok),
                  after_s=round(time.time() - t0, 1), xfmsg=self.b("XFMSG"), xfstat=self.b("XFSTAT"),
                  fplcmd=self.fplcmd(), ours=self.b("OURID"), xp=self.xp_ident())
        # a pilot's Direct-To on X-Plane, to a fix ahead: the same, said not written
        time.sleep(10)
        cmd0 = self.fplcmd()
        t0 = self.inject("direct_to", 3, "pilot Direct-To GOLET on X-Plane (GPSSRC 0)")
        early = self.wait(lambda: "LEG DIFFERS" in (self.b("XFMSG") or ""), 17)
        got = self.wait(lambda: "LEG DIFFERS" in (self.b("XFMSG") or ""), 10)
        self.step("Direct-To: XP LEG DIFFERS after the window, nothing written", bool(got) and not early
                  and self.ib("XFSTAT") == 3 and self.fplcmd() == cmd0,
                  after_s=round(time.time() - t0, 1), xfmsg=self.b("XFMSG"), xfstat=self.b("XFSTAT"),
                  fplcmd=self.fplcmd(), before=cmd0, ours=self.b("OURID"), xp=self.xp_ident())
        time.sleep(3)
        t0 = self.inject("direct_to", 2, "Direct-To GVO on X-Plane")
        ok = self.wait(lambda: "LEG DIFFERS" not in (self.b("XFMSG") or "") and self.matched(), 6)
        self.step("Direct-To back: the message clears", bool(ok), after_s=round(time.time() - t0, 1),
                  xfmsg=self.b("XFMSG"), xfstat=self.b("XFSTAT"), ours=self.b("OURID"), xp=self.xp_ident())
        while not self.stopped():
            time.sleep(1)

    def run(self):
        self.log("xf5f start", self.a.mode, "pid", os.getpid())
        for fn in (self.relay, self.rref, self.buslog):
            threading.Thread(target=fn, daemon=True).start()
        try:
            if self.setup():
                getattr(self, self.a.mode)()
        except Exception as e:
            self.step("exception", False, why=repr(e))
        open(os.path.join(self.dir, "FINISHED"), "w").write(now() + "\n")
        self.log("xf5f finished")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--plugin-port", type=int, default=49820)
    ap.add_argument("--relay-port", type=int, default=49831)
    ap.add_argument("--rref-port", type=int, default=49079)
    ap.add_argument("--nfx-port", type=int, default=3492)
    ap.add_argument("--mode", choices=("en1", "app1", "en0", "app0"), required=True)
    ap.add_argument("--deadline", type=float, default=0.0, help="epoch s; stop then")
    Run(ap.parse_args()).run()


if __name__ == "__main__":
    main()
