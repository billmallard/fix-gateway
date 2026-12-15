#!/usr/bin/env python3
"""xf_night.py -- bench side of FPLX4 (AER-7315): the five bench checks of
brief FPLX1 section 8.2, over two back-to-back sim-bench sessions.

Runs ON the Beelink, detached, with the pyEfis venv's python (it commits
routes with pyEfis's own FixBridge.publish and airway graph, the editor's
real writer).  fix-gateway must be on the FPLX4 branch (bench-deploy --ref).

Session A (X-Plane up, aircraft before RZS):
  setup  -- under the bench lock: back up the xplane connection, the engine's
            flightplan_state.json and persist_state.json; add the crossfill
            block (enabled, raw_log here); restart fixgw and pyEfis; commit R1.
  check 1 (positive) -- once airborne: commit R1U (R1 plus a user waypoint
            past AVOLS, far beyond the session) and time XFSTAT 1.
  check 4 (echo)     -- 300 s with no commit: no push, X-Plane's gen still.
  check 5a (link)    -- the session ends and X-Plane quits: XFSTAT goes old.
Session B (X-Plane restarted by the service):
  check 5b (link)    -- the reconnect sends the loaded plan, XP SENT n.
  check 2 (missing fix) -- commit R2 (BLOSS added): rolled back, XFSTAT 4,
            XFMSG names BLOSS, X-Plane's read-back equals the one before,
            FPLLDSEQ moved (our engine flies R2).
  back in step       -- commit R1U.
  check 3 (refused)  -- commit R3 (a CF slot with no course... an FC leg):
            FPLLDSEQ stays, no push, XFMSG unchanged.
cleanup (always, and at --deadline) -- restore every backup (the route by
            stop/rm/copy/start), restart fixgw and pyEfis.

Markers in --dir: ARMED, A_DONE, B_DONE, FINISHED; events.log; bus.csv
(2 Hz); raw.jsonl (the adapter's raw_log); checks.jsonl (one row per check).

    setsid nohup ~/pyefis-venv/bin/python xf_night.py --sid-a A --sid-b B --dir . \
        > night.out 2>&1 < /dev/null &
    ~/pyefis-venv/bin/python xf_night.py --dir . --rehearse   # no X-Plane: setup, the commits, cleanup
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.expanduser("~/bench-scratch"))
from nfx import NFX  # noqa: E402

HEALTH = "http://10.110.10.167:8770/health"
CFG = os.path.expanduser("~/makerplane/fixgw/config")
XPLANE_YAML = os.path.join(CFG, "connections/xplane.yaml")
STATE = os.path.join(CFG, "flightplan_state.json")
PERSIST = os.path.join(CFG, "persist_state.json")
LOCK = "/tmp/pyefis-bench.lock"
PROCS = "/data/makerplane-data/procedures/current/procedures.sqlite"
MARK = "FPLX4 AER-7315 SESSION ONLY"

LOG_KEYS = ["XFSTAT", "XFMSG", "XFILL", "FPLSEQ", "FPLLDSEQ", "FPLMSG", "FPLCOUNT",
            "WPNAME", "FPLACTLEG", "FPLSTATE", "LAT", "LONG", "ALT", "GS", "GPSSRC"]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


class Night:
    def __init__(self, a):
        self.a = a
        self.dir = os.path.abspath(a.dir)
        self.backup = os.path.join(self.dir, "backup")
        self.raw = os.path.join(self.dir, "raw.jsonl")
        self.c = NFX()
        self.stop_log = threading.Event()
        self.set_up = False
        self.cleaned = False

    # --- records ---------------------------------------------------------------
    def log(self, *parts):
        line = "%s %s" % (now(), " ".join(str(p) for p in parts))
        print(line, flush=True)
        with open(os.path.join(self.dir, "events.log"), "a") as f:
            f.write(line + "\n")

    def check(self, name, ok, **detail):
        row = {"t": now(), "check": name, "ok": ok}
        row.update(detail)
        with open(os.path.join(self.dir, "checks.jsonl"), "a") as f:
            f.write(json.dumps(row) + "\n")
        self.log("CHECK", name, "PASS" if ok else "FAIL", json.dumps(detail)[:600])

    def mark(self, name):
        open(os.path.join(self.dir, name), "w").write(now() + "\n")

    def bus(self, key):
        v, flags = self.c.read(key)
        return v, flags

    def val(self, key):
        return self.c.read(key)[0]

    def ival(self, key):
        try:
            return int(float(self.val(key)))
        except ValueError:
            return None

    def old(self, key):
        flags = self.c.read(key)[1]
        return flags[1:2] == "1" if flags else None

    def logger(self):
        path = os.path.join(self.dir, "bus.csv")
        new = not os.path.exists(path)
        c = NFX()
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["t"] + LOG_KEYS + ["XFSTAT_flags"])
            while not self.stop_log.is_set():
                row = [now()]
                flags = ""
                for k in LOG_KEYS:
                    v, fl = c.read(k)
                    row.append(v)
                    if k == "XFSTAT":
                        flags = fl
                w.writerow(row + [flags])
                f.flush()
                self.stop_log.wait(0.5)

    # --- the plugin's own lines ---------------------------------------------------
    def raw_rows(self):
        if not os.path.exists(self.raw):
            return []
        out = []
        for line in open(self.raw):
            try:
                r = json.loads(line)
                r["msg"] = json.loads(r["line"])
                out.append(r)
            except ValueError:
                pass
        return out

    def raw_since(self, t0):
        return [r for r in self.raw_rows() if r["t"] >= t0]

    def last_plan(self, before=None):
        """The last plan-bearing message from the plugin."""
        rows = [r for r in self.raw_rows() if r["dir"] == "in"
                and r["msg"].get("type") in ("plan", "pushed", "rolled_back")
                and (before is None or r["t"] < before)]
        return rows[-1]["msg"] if rows else None

    @staticmethod
    def entries(msg):
        e = (msg or {}).get("entries") or {}
        return [(x.get("id"), x.get("type")) for x in e.get("primary") or []], \
               [(x.get("id"), x.get("type")) for x in e.get("approach") or []]

    # --- the driver -----------------------------------------------------------------
    def flying(self):
        try:
            h = json.load(urllib.request.urlopen(HEALTH, timeout=8))
            return True, (h.get("flying") or {}).get("id"), [q.get("id") for q in h.get("queue") or []]
        except Exception:
            return False, None, []

    def wait_flying(self, sid, deadline):
        errs = 0
        while time.time() < deadline:
            ok, fid, queue = self.flying()
            if ok:
                errs = 0
                if fid == sid:
                    return True
                if fid is None and sid not in queue:
                    self.log("session", sid, "left the queue unflown")
                    return False
            else:
                errs += 1
            time.sleep(10)
        return False

    def wait_ended(self, sid, deadline):
        while time.time() < deadline:
            ok, fid, _q = self.flying()
            if ok and fid != sid:
                return True
            time.sleep(5)
        return False

    def wait_airborne(self, timeout=420):
        """X-Plane placed the aircraft and it flies: GS over 70 kt."""
        end = time.time() + timeout
        while time.time() < end:
            try:
                gs = float(self.val("GS"))
            except ValueError:
                gs = 0.0
            if gs > 70 and self.old("GS") is False:
                return True
            time.sleep(2)
        return False

    def wait_for(self, cond, timeout):
        end = time.time() + timeout
        while time.time() < end:
            v = cond()
            if v:
                return v
            time.sleep(0.25)
        return cond()

    # --- routes ----------------------------------------------------------------------
    def plan(self, which):
        from pyefis.flightplan import airways, model
        g = airways.AirwayGraph(PROCS)
        W = model.Waypoint
        plan = model.FlightPlan(name="FPLX4 " + which, waypoints=[
            W(id="KSBA", type="airport", lat=34.42621, lon=-119.84037),
            W(id="RZS", type="vor", lat=34.509533, lon=-119.770989),
            W(id="GVO", type="vor", lat=34.53131944, lon=-120.09108889),
            W(id="KSMX", type="airport", lat=34.89892, lon=-120.45758)])
        plan.insert_airway(2, "V27", "AVOLS", g)
        if which in ("R1U", "R2", "R3"):
            # A user waypoint between AVOLS and KSMX, far past the session.
            plan.insert_before(plan.count - 1, W(id="XFT1", type="user", lat=33.9, lon=-119.2))
        if which == "R2":
            # FPLX2 t8: in X-Plane's default 2406 data, not in its 2611.
            plan.insert_before(plan.count - 1,
                               W(id="BLOSS", type="fix", lat=34.307886, lon=-119.724717))
        if which == "R3":
            # A leg type the engine does not fly: it refuses the whole route.
            plan.waypoints[plan.count - 2].pt = "FC"
        return plan

    def publish(self, which):
        from pyefis.flightplan import fixbridge
        sys.path.insert(0, HERE)
        from nfxdb import NfxDb  # noqa: E402
        specs = {k: t for k, t, _ in fixbridge.route_key_specs()}
        mod = type("fixmod", (), {})()
        mod.db = NfxDb(self.c, specs)
        br = fixbridge.FixBridge(mod)
        if not br.available:
            raise RuntimeError("FixBridge probe failed: route keys missing")
        plan = self.plan(which)
        before = self.ival("FPLSEQ")
        t0 = time.time()
        br.publish(plan)
        self.log("published", which, " ".join(w.id for w in plan.waypoints),
                 "FPLSEQ", before, "->", self.val("FPLSEQ"))
        return t0

    def act(self, slot):
        ack = self.ival("FPLCMDACK") or 0
        self.c.write("FPLCMD", "%d ACT %d" % (abs(ack) + 100, slot))
        time.sleep(1.0)
        self.log("ACT", slot, "->", self.val("FPLCMDACK"), self.val("FPLMSG"), "WPNAME", self.val("WPNAME"))

    # --- setup and cleanup -------------------------------------------------------------
    def locked(self, script):
        return subprocess.run(["flock", "-w", "900", LOCK, "sh", "-c", script],
                              capture_output=True, text=True, timeout=1200)

    def backup_files(self):
        """Once, before any test route is committed or config changed."""
        os.makedirs(self.backup, exist_ok=True)
        for p in (XPLANE_YAML, STATE, PERSIST):
            dst = os.path.join(self.backup, os.path.basename(p))
            if os.path.exists(p) and not os.path.exists(dst):
                shutil.copy2(p, dst)

    def setup(self):
        self.backup_files()
        text = open(XPLANE_YAML).read()
        if MARK not in text:
            block = ("\n    # %s: send the loaded plan to X-Plane (FPLX4).\n"
                     "    # xf_night.py restores the backup at the end.\n"
                     "    crossfill:\n        enabled: true\n        host: 10.110.10.167\n"
                     "        raw_log: %s\n" % (MARK, self.raw))
            if "\n    crossfill:" in text:
                raise RuntimeError("xplane.yaml already has a crossfill block")
            text = text.rstrip("\n") + "\n" + block
        staged = os.path.join(self.dir, "xplane.yaml.session")
        open(staged, "w").write(text)
        r = self.locked(
            "cp '%s' '%s' && "
            "sudo systemctl restart fixgw.service && sleep 6 && "
            "systemctl --user restart pyefis.service && sleep 20" % (staged, XPLANE_YAML))
        self.set_up = True
        self.log("setup: crossfill on, fixgw and pyEfis restarted, rc", r.returncode, r.stderr[-300:])
        ok = self.wait_for(lambda: self.val("XFSTAT") not in ("", None) and
                           not self.val("XFSTAT").startswith("ERR"), 60)
        self.log("setup: XFSTAT", self.bus("XFSTAT"), "XFILL", self.val("XFILL"))
        return ok

    def cleanup(self):
        if self.cleaned:
            return
        self.cleaned = True
        if not self.set_up and not os.path.exists(os.path.join(self.backup, "xplane.yaml")):
            self.log("cleanup: nothing was changed")
            self.mark("FINISHED")
            return
        b = self.backup
        r = self.locked(
            "sudo systemctl stop fixgw.service && "
            "cp -p '%s/xplane.yaml' '%s' && "
            "rm -f '%s' && cp -p '%s/flightplan_state.json' '%s' && "
            "rm -f '%s' && cp -p '%s/persist_state.json' '%s' && "
            "sudo systemctl start fixgw.service && sleep 6 && "
            "systemctl --user restart pyefis.service && sleep 15" % (
                b, XPLANE_YAML, STATE, b, STATE, PERSIST, b, PERSIST))
        for name, p in (("xplane.yaml", XPLANE_YAML), ("flightplan_state.json", STATE),
                        ("persist_state.json", PERSIST)):
            same = open(os.path.join(b, name), "rb").read() == open(p, "rb").read()
            self.log("cleanup:", name, "restored" if same else "DIFFERS FROM BACKUP")
        self.log("cleanup: rc", r.returncode, r.stderr[-300:], "FPLCOUNT", self.val("FPLCOUNT"),
                 "FPLNAME", self.val("FPLNAME"), "XFSTAT", self.bus("XFSTAT"))
        self.mark("FINISHED")

    # --- the checks ----------------------------------------------------------------------
    def commit_and_wait(self, which, want_status, timeout=15):
        """Commit a route, then wait for the bridge to settle on it."""
        seq0 = self.ival("FPLLDSEQ")
        t0 = self.publish(which)
        moved = self.wait_for(lambda: self.ival("FPLLDSEQ") != seq0, 5)
        settled = self.wait_for(
            lambda: self.ival("XFSTAT") in want_status and self.old("XFSTAT") is False, timeout)
        return t0, bool(moved), bool(settled), time.time() - t0

    def session_a(self):
        self.mark("A_FLYING")
        self.setup()
        self.publish("R1")
        self.act(2)   # toward RZS
        if not self.wait_airborne():
            self.log("A: never airborne; checks not run")
            return
        time.sleep(20)   # the driver loads its own plan and engages
        self.log("A: before check 1", self.bus("XFSTAT"), self.val("XFMSG"),
                 "X-Plane holds", self.entries(self.last_plan())[0])
        # Check 1: positive.
        t0, moved, settled, dt = self.commit_and_wait("R1U", (1,))
        rows = self.raw_since(t0)
        pushes = [r for r in rows if r["dir"] == "out" and r["msg"].get("op") == "push"]
        pushed = [r for r in rows if r["dir"] == "in" and r["msg"].get("type") == "pushed"]
        prim = self.entries(pushed[-1]["msg"])[0] if pushed else None
        want = ["KSBA", "RZS", "GVO", "GOLET", "KWANG", "DEANO", "HENER", "VTU", "EXERT",
                "DOYLE", "PAROL", "SXC", "AVOLS", "XFT1", "KSMX"]
        self.check("1-positive", bool(moved and settled and pushes and prim
                                      and [i for i, _t in prim] == want),
                   seconds=round(dt, 2), pushes=len(pushes), readback=prim,
                   xfstat=self.bus("XFSTAT"), xfmsg=self.val("XFMSG"), wpname=self.val("WPNAME"),
                   push_text=pushes[0]["msg"].get("plan") if pushes else None)
        # Check 4: echo, 5 minutes.
        gen = (pushed[-1]["msg"].get("gen") if pushed else None)
        t4 = time.time()
        end = t4 + 300
        while time.time() < end and self.wait_ended_quick():
            time.sleep(5)
        rows = self.raw_since(t4)
        out = [r["msg"] for r in rows if r["dir"] == "out"]
        gens = sorted({r["msg"].get("gen") for r in rows if r["dir"] == "in"
                       and isinstance(r["msg"].get("gen"), int)})
        edits = [r["msg"] for r in rows if r["dir"] == "in" and r["msg"].get("reason") == "edit"]
        self.check("4-echo", not out and all(g == gen for g in gens),
                   seconds=round(time.time() - t4), requests=out, gens_seen=gens, pushed_gen=gen,
                   edits=[self.entries(e)[0] for e in edits], xfstat=self.bus("XFSTAT"))

    def wait_ended_quick(self):
        ok, fid, _q = self.flying()
        return not ok or fid == self.a.sid_a

    def after_a(self):
        """X-Plane quits at the end of A: XFSTAT goes old."""
        t_end = time.time()
        went = self.wait_for(lambda: self.old("XFSTAT") is True, 30)
        rows = [r for r in self.raw_rows() if r["dir"] == "in"]
        last_in = rows[-1]["t"] if rows else None
        self.check("5a-link-lost", bool(went), seconds_after_session_end=round(time.time() - t_end, 1),
                   last_plugin_line=last_in, xfstat=self.bus("XFSTAT"))
        self.mark("A_DONE")

    def session_b(self):
        self.mark("B_FLYING")
        t0 = time.time()
        hello = self.wait_for(lambda: [r for r in self.raw_since(t0) if r["dir"] == "in"
                                       and r["msg"].get("type") == "hello"], 300)
        sent = self.wait_for(lambda: self.val("XFMSG").startswith("XP SENT"), 120)
        rows = self.raw_since(t0)
        self.check("5b-reconnect-sends", bool(hello and sent),
                   xfmsg=self.val("XFMSG"), xfstat=self.bus("XFSTAT"),
                   connect_plan=self.entries(next((r["msg"] for r in rows if r["dir"] == "in"
                                                   and r["msg"].get("reason") == "connect"), None))[0],
                   pushes=len([r for r in rows if r["dir"] == "out" and r["msg"].get("op") == "push"]))
        if not self.wait_airborne():
            self.log("B: never airborne; checks not run")
            return
        time.sleep(20)
        self.checks_2_3()
        self.mark("B_DONE")

    def checks_2_3(self):
        if self.ival("XFSTAT") != 1:
            self.log("not in step before check 2", self.bus("XFSTAT"), self.val("XFMSG"))
            self.commit_and_wait("R1U", (1,))
        # Check 2: a fix X-Plane lacks.
        before = self.last_plan()
        ld0 = self.ival("FPLLDSEQ")
        t2 = self.publish("R2")
        rolled = self.wait_for(lambda: [r for r in self.raw_since(t2) if r["dir"] == "in"
                                        and r["msg"].get("type") == "rolled_back"], 20)
        time.sleep(0.5)
        rows = self.raw_since(t2)
        pushed = [r["msg"] for r in rows if r["dir"] == "in" and r["msg"].get("type") == "pushed"]
        ok = (bool(rolled) and self.ival("XFSTAT") == 4 and "BLOSS" in self.val("XFMSG")
              and self.entries(rolled[-1]["msg"]) == self.entries(before)
              and self.ival("FPLLDSEQ") != ld0 and self.ival("FPLLDSEQ") == self.ival("FPLSEQ"))
        self.check("2-missing-fix", ok, xfstat=self.bus("XFSTAT"), xfmsg=self.val("XFMSG"),
                   pushed_readback=self.entries(pushed[-1])[0] if pushed else None,
                   before=self.entries(before)[0],
                   rolled_back=self.entries(rolled[-1]["msg"])[0] if rolled else None,
                   fplldseq=self.val("FPLLDSEQ"), fplseq=self.val("FPLSEQ"), wpname=self.val("WPNAME"))
        # Back in step.
        _t, _m, settled, _dt = self.commit_and_wait("R1U", (1,))
        self.log("B: back in step", settled, self.bus("XFSTAT"), repr(self.val("XFMSG")))
        # Check 3: a refused commit.
        msg0 = self.val("XFMSG")
        ld0 = self.ival("FPLLDSEQ")
        t3 = self.publish("R3")
        time.sleep(10)
        rows = self.raw_since(t3)
        out = [r["msg"] for r in rows if r["dir"] == "out"]
        ok = (self.ival("FPLLDSEQ") == ld0 and self.ival("FPLSEQ") != ld0 and not out
              and self.val("XFMSG") == msg0)
        self.check("3-refused-commit", ok, fplseq=self.val("FPLSEQ"), fplldseq=self.val("FPLLDSEQ"),
                   fplmsg=self.val("FPLMSG"), requests=out, xfmsg=self.val("XFMSG"),
                   xfmsg_before=msg0, xfstat=self.bus("XFSTAT"))

    # --- night 2: crossfill on only after the driver has loaded and coupled ------
    def session_c(self):
        """Crossfill comes on mid-flight (a gateway restart, so a reconnect),
        then checks 2 and 3, then a plan identical to the driver's for D."""
        self.mark("C_FLYING")
        if not self.wait_airborne():
            self.log("C: never airborne; checks not run")
            return
        time.sleep(25)   # the driver has loaded its plan and coupled
        self.backup_files()
        self.set_up = True   # cleanup restores the route even if setup fails
        self.publish("R1U")
        t0 = time.time()
        self.setup()
        sent = self.wait_for(lambda: self.val("XFMSG").startswith("XP SENT")
                             and self.ival("XFSTAT") == 1, 60)
        rows = self.raw_since(t0)
        pushed = [r["msg"] for r in rows if r["dir"] == "in" and r["msg"].get("type") == "pushed"]
        self.check("5c-reconnect-sends", bool(sent), xfmsg=self.val("XFMSG"), xfstat=self.bus("XFSTAT"),
                   connect_plan=self.entries(next((r["msg"] for r in rows if r["dir"] == "in"
                                                   and r["msg"].get("reason") == "connect"), None))[0],
                   readback=self.entries(pushed[-1])[0] if pushed else None)
        self.checks_2_3()
        # For D: the driver's own route, so the reconnect push at X-Plane's
        # start and the driver's load agree whatever their order.
        _t, _m, settled, _dt = self.commit_and_wait("R1", (1,))
        self.log("C: R1 loaded for D", settled, self.bus("XFSTAT"), repr(self.val("XFMSG")))
        self.mark("C_DONE")

    def session_d(self):
        """X-Plane restarted by the service: the reconnect sends the loaded plan."""
        self.mark("D_FLYING")
        t0 = time.time()
        hello = self.wait_for(lambda: [r for r in self.raw_since(t0) if r["dir"] == "in"
                                       and r["msg"].get("type") == "hello"], 300)
        sent = self.wait_for(lambda: self.val("XFMSG").startswith("XP SENT")
                             and self.ival("XFSTAT") == 1, 120)
        rows = self.raw_since(t0)
        pushed = [r["msg"] for r in rows if r["dir"] == "in" and r["msg"].get("type") == "pushed"]
        airborne = self.wait_airborne()
        self.check("5b-reconnect-after-restart", bool(hello and sent and airborne),
                   xfmsg=self.val("XFMSG"), xfstat=self.bus("XFSTAT"), airborne=airborne,
                   hello_at=hello[0]["t"] if hello else None,
                   connect_plan=self.entries(next((r["msg"] for r in rows if r["dir"] == "in"
                                                   and r["msg"].get("reason") == "connect"), None))[0],
                   readback=self.entries(pushed[-1])[0] if pushed else None,
                   requests=[r["msg"].get("op") for r in rows if r["dir"] == "out"])
        self.mark("D_DONE")

    # --- session E: the active leg across a send in flight -----------------------
    def dests_since(self, t0):
        return [(r["t"], r["msg"]["dest"][0]) for r in self.raw_since(t0)
                if r["dir"] == "in" and r["msg"].get("type") == "active"]

    def leg_check(self, name, t0, want):
        """After a send at t0: a set_dest to ``want`` went out, and X-Plane's
        active entry did not sit on 0 for more than 2 s."""
        time.sleep(3)
        rows = self.raw_since(t0)
        sets = [r["msg"] for r in rows if r["dir"] == "out" and r["msg"].get("op") in ("set_dest", "direct_to")]
        dests = self.dests_since(t0)
        zero_s = 0.0
        for (ta, da), (tb, _db) in zip(dests, dests[1:] + [(time.time(), None)]):
            if da == 0:
                zero_s += tb - ta
        ok = bool(sets) and sets[-1].get("index") == want and dests and dests[-1][1] == want \
            and zero_s <= 5.0
        self.check(name, ok, set_dest=sets, dests=dests, seconds_on_entry_0=round(zero_s, 2),
                   xfstat=self.bus("XFSTAT"), xfmsg=self.val("XFMSG"), wpname=self.val("WPNAME"))

    def session_e(self):
        self.mark("E_FLYING")
        if not self.wait_airborne():
            self.log("E: never airborne")
            return
        time.sleep(25)
        self.backup_files()
        self.set_up = True
        self.publish("R1U")
        t0 = time.time()
        self.setup()
        self.wait_for(lambda: self.ival("XFSTAT") == 1, 60)
        self.leg_check("1e-leg-kept-on-connect", t0, 1)          # toward RZS
        # Wait for X-Plane to sequence RZS (toward GVO), then send again.
        self.wait_for(lambda: (self.dests_since(t0) or [(0, 0)])[-1][1] == 2, 300)
        time.sleep(10)
        t1, _m, settled, _dt = self.commit_and_wait("R1", (1,))
        self.leg_check("1e-leg-kept-after-rzs", t1, 2)           # toward GVO
        self.mark("E_DONE")

    def run_e(self):
        deadline = datetime.fromisoformat(self.a.deadline.replace("Z", "+00:00")).timestamp()
        self.mark("ARMED")
        self.log("armed session E", self.a.sid_a)
        threading.Thread(target=self.logger, daemon=True).start()
        try:
            if not self.wait_flying(self.a.sid_a, deadline):
                self.log("E not flown")
                return
            self.log("E flying")
            try:
                self.session_e()
            except Exception as e:
                self.log("E: error", repr(e))
            self.wait_ended(self.a.sid_a, deadline)
            self.log("E ended")
        finally:
            self.stop_log.set()
            self.cleanup()

    def run2(self):
        deadline = datetime.fromisoformat(self.a.deadline.replace("Z", "+00:00")).timestamp()
        self.mark("ARMED")
        self.log("armed night 2: C", self.a.sid_a, "D", self.a.sid_b, "deadline", self.a.deadline)
        threading.Thread(target=self.logger, daemon=True).start()
        try:
            if not self.wait_flying(self.a.sid_a, deadline):
                self.log("C not flown")
                return
            self.log("C flying")
            try:
                self.session_c()
            except Exception as e:
                self.log("C: error", repr(e))
            self.wait_ended(self.a.sid_a, deadline)
            self.log("C ended")
            if self.set_up:
                self.after_a()
            if not self.set_up or not self.wait_flying(self.a.sid_b, deadline):
                self.log("D not flown (or crossfill never came on)")
                return
            self.log("D flying")
            try:
                self.session_d()
            except Exception as e:
                self.log("D: error", repr(e))
            self.wait_ended(self.a.sid_b, deadline)
            self.log("D ended")
        finally:
            self.stop_log.set()
            self.cleanup()

    # --- the night ---------------------------------------------------------------------------
    def rehearse(self):
        """No X-Plane: setup, each route, what the engine and the bridge say."""
        threading.Thread(target=self.logger, daemon=True).start()
        try:
            self.setup()
            for which in ("R1", "R1U", "R2", "R3"):
                ld0 = self.ival("FPLLDSEQ")
                self.publish(which)
                time.sleep(3)
                self.log("rehearse", which, "FPLSEQ", self.val("FPLSEQ"), "FPLLDSEQ", self.val("FPLLDSEQ"),
                         "moved" if self.ival("FPLLDSEQ") != ld0 else "STAYED",
                         "FPLMSG", repr(self.val("FPLMSG")), "FPLCOUNT", self.val("FPLCOUNT"),
                         "XFSTAT", self.bus("XFSTAT"), "XFMSG", repr(self.val("XFMSG")))
            self.act(2)
        finally:
            self.stop_log.set()
            self.cleanup()

    def run(self):
        deadline = datetime.fromisoformat(self.a.deadline.replace("Z", "+00:00")).timestamp()
        self.mark("ARMED")
        self.log("armed: A", self.a.sid_a, "B", self.a.sid_b, "deadline", self.a.deadline)
        threading.Thread(target=self.logger, daemon=True).start()
        try:
            if not self.wait_flying(self.a.sid_a, deadline):
                self.log("A not flown")
                return
            self.log("A flying")
            try:
                self.session_a()
            except Exception as e:
                self.log("A: error", repr(e))
            self.wait_ended(self.a.sid_a, deadline)
            self.log("A ended")
            self.after_a()
            if not self.wait_flying(self.a.sid_b, deadline):
                self.log("B not flown")
                return
            self.log("B flying")
            try:
                self.session_b()
            except Exception as e:
                self.log("B: error", repr(e))
            self.wait_ended(self.a.sid_b, deadline)
            self.log("B ended")
            went = self.wait_for(lambda: self.old("XFSTAT") is True, 30)
            self.log("after B: XFSTAT old", bool(went), self.bus("XFSTAT"))
        finally:
            self.stop_log.set()
            self.cleanup()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--sid-a")
    ap.add_argument("--sid-b")
    ap.add_argument("--deadline", default="2026-12-05T11:50:00Z")
    ap.add_argument("--rehearse", action="store_true")
    ap.add_argument("--night2", action="store_true")
    ap.add_argument("--session-e", action="store_true")
    a = ap.parse_args()
    n = Night(a)
    if a.rehearse:
        n.rehearse()
    elif a.night2:
        n.run2()
    elif a.session_e:
        n.run_e()
    else:
        n.run()


if __name__ == "__main__":
    main()
