#!/usr/bin/env python3
"""xs1.py -- bench side of XPSTEER1 (AER-8339, fix-gateway#572): X-Plane's
autopilot in NAV flies our engine's needle while GPSSRC is 0.

Runs ON the Beelink, started by session.sh beside a private gateway built from
the XPSTEER1 branch (netfix, the flight plan engine, the xplane plugin with its
crossfill and RREF rows; the GPS steering is on with no setting).  It reuses
FPLX5's probe (xf5f.py, copied beside it) for the relay to the in-sim plugin,
the plan commit through pyEfis's FixBridge and the setup with GPSSRC 0, and
adds:

- **The strip** (strip.csv, 5 Hz): X-Plane's position, roll, true track,
  heading, magnetic variation, autopilot mode and servos, the override flag,
  the GPS course and deviation it holds, its HSI deviation, its FMS
  destination index, GPS distance and cross-track, beside our engine's
  FPLCRS, FPLCDI, FPLXTK, active leg and EXTCRS with its flags.  Read on its
  own netfix connection and its own RREF socket.
- **The steps** (steps.jsonl), each judged live:

  steering    within 10 s of the activation: override_gps reads 1, X-Plane's
              GPS course is FPLCRS within 0.5 deg and its deviation is
              FPLCDI x 2.5 within 0.1 dot, and EXTCRS reads old.
  turn <FIX>  each of our engine's sequences: the autopilot stays in NAV with
              the servos on, the track (magnetic) comes within 10 deg of the
              new FPLCRS within 90 s, and the turn's peak |FPLXTK| and roll
              are recorded (from 30 s before the sequence to 90 s after).
              X-Plane's FMS destination index is recorded at the same time:
              XPB-030's sequencing question.
  edit        on HENER-VTU, established (|FPLCDI| < 0.3, VTU more than 5 nm
              ahead), a user waypoint XSTR1 is inserted after VTU, 7 nm down
              the VTU-EXERT leg and 5 nm right of it, and the plan committed
              as the FPL page commits one (FixBridge).  Pass: FPLLDSEQ moves,
              the active leg is kept (still VTU), no FPLMSG.  VTU, collinear
              on V27, becomes a 35 deg turn onto the new needle, and XSTR1 a
              62 deg turn back to EXERT.
  kill        45 s into XSTR1-EXERT: the private gateway is SIGKILLed.  For
              60 s the strip shows the residual: the flag stays set and the
              needle frozen.  Then this script clears override_gps itself, as
              an in-sim heartbeat would, and records X-Plane taking the needle
              back for 90 s.  Pass: the flag stayed 1 for the 60 s and read 0
              within 3 s of the clear.

Whatever happens, override_gps is written 0 when the script ends.

    python xs1.py --dir D --xp 10.110.10.167 [--deadline EPOCH]
    python xs1.py --dir D --xp 127.0.0.1 --xp-port 49100 --plugin-port 49821   # rehearsal
"""
import argparse
import csv
import json
import math
import os
import signal
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import xf5f  # noqa: E402
from nfx import NFX  # noqa: E402

OVERRIDE = "sim/operation/override/override_gps"
EXTRA = [
    ("roll", "sim/flightmodel/position/phi"),
    ("trk", "sim/flightmodel/position/hpath"),
    ("hdg", "sim/flightmodel/position/mag_psi"),
    ("magvar", "sim/flightmodel/position/magnetic_variation"),
    ("gs", "sim/flightmodel/position/groundspeed"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("ov", OVERRIDE),
    ("hdef", "sim/cockpit/radios/gps_hdef_dot"),
    ("hsi_hdef", "sim/cockpit2/radios/indicators/hsi_hdef_dots_pilot"),
    ("hsi_src", "sim/cockpit2/radios/actuators/HSI_source_select_pilot"),
    ("dest", "sim/cockpit/gps/destination_index"),
    ("dme", "sim/cockpit2/radios/indicators/gps_dme_distance_nm"),
    ("xtk", "sim/cockpit2/radios/indicators/gps_xtk"),
]
xf5f.DREFS = xf5f.DREFS + EXTRA
XP_COLS = ["lat", "lon", "roll", "trk", "hdg", "magvar", "gs", "hmode", "servos", "ov", "crs",
           "hdef", "hsi_hdef", "hsi_src", "dest", "dme", "xtk"]
BUS = ["GPSSRC", "FPLCRS", "FPLCDI", "FPLXTK", "FPLACTLEG", "FPLSTATE", "CDISCALE", "EXTCRS", "EXTCDI",
       "XFSTAT", "XFMSG"]

VTU = (34.115064, -119.049500)
EXERT = (33.877761, -118.846092)
NEW_ID = "XSTR1"
ALONG_NM, RIGHT_NM = 7.0, 5.0
TRACK_TOL = 10.0
TURN_S = 90.0
PRE_S = 30.0
KILL_AFTER_S = 45.0
RESIDUAL_S = 60.0
BACK_S = 90.0


def wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def brg(p, q):
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return math.degrees(math.atan2(y, x)) % 360.0


def dest_pt(p, crs, nm):
    """The point nm along the great circle from p on true course crs."""
    d = nm / 3440.065
    la1, lo1, c = math.radians(p[0]), math.radians(p[1]), math.radians(crs)
    la2 = math.asin(math.sin(la1) * math.cos(d) + math.cos(la1) * math.sin(d) * math.cos(c))
    lo2 = lo1 + math.atan2(math.sin(c) * math.sin(d) * math.cos(la1), math.cos(d) - math.sin(la1) * math.sin(la2))
    return math.degrees(la2), math.degrees(lo2)


def new_point():
    """ALONG_NM down VTU-EXERT, then RIGHT_NM to its right."""
    leg = brg(VTU, EXERT)
    return dest_pt(dest_pt(VTU, leg, ALONG_NM), (leg + 90.0) % 360.0, RIGHT_NM)


class LockedNFX(NFX):
    """One command at a time.  NFX skips any reply that is not its own
    command's, so two threads on one connection lose each other's replies,
    and the plan commit's writes timed out behind the bus logger's reads
    (rehearsal, 2026-12-17)."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.lock = threading.Lock()

    def cmd(self, line):
        with self.lock:
            return super().cmd(line)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class Steer1(xf5f.Run):
    def __init__(self, a):
        a.mode = "en0"              # FPLX5's GPSSRC 0 setup: our engine leads
        super().__init__(a)
        self.c = LockedNFX(port=a.nfx_port)    # shared by the bus logger and the plan commit
        self.c2 = NFX(port=a.nfx_port)         # the strip's own connection
        self.row = {}
        self.rows = []                     # (t, row) kept for the turn windows
        self.rlock = threading.Lock()
        self.dsock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.t_steer = None                # when the steering step passed
        self.gw_dead = False               # set at the kill

    # --- X-Plane ---------------------------------------------------------------
    def dref(self, path, value):
        pkt = struct.pack("<4sxf500s", b"DREF", float(value), path.encode("ascii"))
        self.dsock.sendto(pkt, (self.a.xp, self.a.xp_port))

    def clear_override(self, why):
        for _ in range(3):
            self.dref(OVERRIDE, 0)
        self.log("override_gps 0 written:", why)

    # --- the strip --------------------------------------------------------------
    def strip(self):
        path = os.path.join(self.dir, "strip.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["t"] + ["xp_" + k for k in XP_COLS] + ["xp_id"] + BUS
                           + ["EXTCRS_flags", "EXTCDI_flags", "FPLCDI_flags", "OURID"])
            while not self.stopped():
                t = round(time.time(), 2)
                xp = {k: self.v.get(k) for k in XP_COLS}
                bus, flags = {}, {}
                # After the kill every netfix read waits out its timeout, which
                # stalled the strip in the rehearsal: X-Plane's columns only.
                for k in BUS:
                    bus[k], flags[k] = ("", "") if self.gw_dead else self.c2.read(k)
                act = num(bus["FPLACTLEG"])
                ours = self.c2.read("FPL%dID" % int(act))[0] if act and act > 0 and not self.gw_dead else ""
                row = dict(xp, xp_id=self.xp_ident(), OURID=ours, t=t,
                           **{k: bus[k] for k in BUS},
                           EXTCRS_flags=flags["EXTCRS"], EXTCDI_flags=flags["EXTCDI"],
                           FPLCDI_flags=flags["FPLCDI"])
                with self.rlock:
                    self.row = row
                    self.rows.append((t, row))
                w.writerow([t] + [xp[k] for k in XP_COLS] + [row["xp_id"]] + [bus[k] for k in BUS]
                           + [flags["EXTCRS"], flags["EXTCDI"], flags["FPLCDI"], ours])
                f.flush()
                time.sleep(max(0.0, 0.2 - (time.time() - t)))

    def r(self, key):
        with self.rlock:
            return self.row.get(key)

    def window(self, t0, t1):
        with self.rlock:
            return [row for t, row in self.rows if t0 <= t <= t1]

    def track_err(self):
        """Magnetic track minus FPLCRS (X-Plane's variation: east negative,
        magnetic = true + variation)."""
        trk, var, crs = num(self.r("trk")), num(self.r("magvar")), num(self.r("FPLCRS"))
        if None in (trk, var, crs):
            return None
        return wrap(trk + var - crs)

    # --- steps ------------------------------------------------------------------
    def steering(self):
        ok = self.wait(self._steering_now, 10)
        if ok:
            self.t_steer = time.time()
        self.step("steering: override_gps set, X-Plane's GPS holds our needle, EXTCRS old", bool(ok),
                  **self._needle())
        return ok

    def _needle(self):
        return {k: self.r(k) for k in ("ov", "crs", "hdef", "hsi_hdef", "FPLCRS", "FPLCDI", "EXTCRS",
                                        "EXTCRS_flags", "hmode", "servos", "OURID", "xp_id", "dest")}

    def _steering_now(self):
        ov, crs, hdef = num(self.r("ov")), num(self.r("crs")), num(self.r("hdef"))
        fcrs, fcdi = num(self.r("FPLCRS")), num(self.r("FPLCDI"))
        if None in (ov, crs, hdef, fcrs, fcdi):
            return False
        flags = self.r("EXTCRS_flags") or ""        # netfix "aobfs": o is old
        return (ov == 1 and abs(wrap(crs - fcrs)) < 0.5 and abs(hdef - fcdi * 2.5) < 0.1
                and flags[1:2] == "1")

    def turns(self):
        """Each sequence of our engine, judged as it happens."""
        last = self.r("OURID")
        while not self.stopped():
            time.sleep(0.2)
            cur = self.r("OURID")
            if not cur or cur == last:
                continue
            prev, last = last, cur
            t_seq = time.time()
            dest0 = self.r("dest")
            got = self.wait(lambda: (e := self.track_err()) is not None and abs(e) < TRACK_TOL, TURN_S)
            t_on = time.time()
            rest = t_seq + TURN_S - time.time()
            if rest > 0 and not self.stopped():
                time.sleep(rest)
            # never before the steering started: those rows are X-Plane's own navigator
            rows = self.window(max(t_seq - PRE_S, self.t_steer or t_seq), t_seq + TURN_S)
            xtk = [abs(v) for v in (num(rw["FPLXTK"]) for rw in rows) if v is not None]
            cdi = [abs(v) for v in (num(rw["FPLCDI"]) for rw in rows) if v is not None]
            roll = [abs(v) for v in (num(rw["roll"]) for rw in rows) if v is not None]
            nav = all(num(rw["hmode"]) == 2 and num(rw["servos"]) == 1 for rw in rows
                      if rw.get("hmode") is not None)
            ov = all(num(rw["ov"]) == 1 for rw in rows if rw.get("ov") is not None)
            dests = []
            for rw in rows:
                d = rw.get("dest")
                if d is not None and (not dests or dests[-1][1] != d):
                    dests.append((rw["t"], d))
            self.step("turn %s -> %s" % (prev, cur), bool(got) and nav,
                      on_track_s=round(t_on - t_seq, 1) if got else None,
                      peak_xtk_nm=round(max(xtk), 3) if xtk else None,
                      peak_cdi=round(max(cdi), 3) if cdi else None,
                      peak_roll=round(max(roll), 1) if roll else None,
                      nav_and_servos=nav, override_held=ov,
                      xp_dest_at_seq=dest0, xp_dest_changes=[(round(t - t_seq, 1), d) for t, d in dests])

    def edit(self):
        def ready():
            cdi = num(self.r("FPLCDI"))
            return (self.r("OURID") == "VTU" and cdi is not None and abs(cdi) < 0.3
                    and xf5f.dist_nm(self.pos(), VTU) > 5.0)
        if not self.wait(ready, 900):
            self.step("edit", False, why="never established toward VTU with room", ours=self.r("OURID"))
            return False
        from pyefis.flightplan import model
        plan = self.plan()
        ids = [w.id for w in plan.waypoints]
        lat, lon = new_point()
        # the FPL page's insert: inside V27 it cuts the airway in two
        plan.insert_after(ids.index("VTU"), model.Waypoint(id=NEW_ID, type="user", lat=lat, lon=lon))
        seq0 = self.ib("FPLLDSEQ") or 0
        act0 = self.r("FPLACTLEG")
        t0 = time.time()
        self.log("EDIT insert", NEW_ID, "after VTU at %.6f %.6f" % (lat, lon))
        self.publish(plan)
        loaded = self.wait(lambda: (self.ib("FPLLDSEQ") or 0) > seq0 or None, 15)
        # XSTR1 goes in after VTU, so VTU keeps its slot.  A dropped activation
        # shows as FPLSTATE 0 with the engine's reason in FPLMSG (HOLDFIX0).
        kept = self.wait(lambda: self.r("OURID") == "VTU" and self.r("FPLACTLEG") == act0
                         and self.r("FPLSTATE") not in ("0", "", None), 5)
        msg = self.c.read("FPLMSG")[0]
        self.step("edit: %s inserted after VTU in flight, active leg kept" % NEW_ID,
                  bool(loaded) and bool(kept), after_s=round(time.time() - t0, 1), state=self.r("FPLSTATE"),
                  fplldseq=self.b("FPLLDSEQ"), act_before=act0, act_after=self.r("FPLACTLEG"),
                  ours=self.r("OURID"), fplmsg=msg, xfmsg=self.r("XFMSG"), new=[round(lat, 6), round(lon, 6)])
        return bool(loaded)

    def kill(self):
        if not self.wait(lambda: self.r("OURID") == "EXERT", 1200):
            self.step("kill", False, why="our engine never toward EXERT after %s" % NEW_ID, ours=self.r("OURID"))
            return
        time.sleep(KILL_AFTER_S)
        pid = int(open(os.path.join(self.dir, "gateway.pid")).read().strip())
        before = self._needle()
        self.gw_dead = True
        os.kill(pid, signal.SIGKILL)
        t0 = time.time()
        self.log("KILL private gateway pid", pid, json.dumps(before))
        time.sleep(RESIDUAL_S)
        rows = self.window(t0 + 1.0, t0 + RESIDUAL_S)
        held = bool(rows) and all(num(rw["ov"]) == 1 for rw in rows if rw.get("ov") is not None)
        crs = sorted({rw["crs"] for rw in rows if rw.get("crs") is not None})
        hdef = sorted({rw["hdef"] for rw in rows if rw.get("hdef") is not None})
        trk = [num(rw["trk"]) for rw in rows if num(rw.get("trk")) is not None]
        self.clear_override("the stand-in for an in-sim heartbeat, %d s after the kill" % RESIDUAL_S)
        t1 = time.time()
        cleared = self.wait(lambda: num(self.r("ov")) == 0, 3)
        self.step("kill: the residual, then the flag cleared from outside", held and bool(cleared),
                  flag_held_s=RESIDUAL_S if held else None, needle_crs=crs[:5], needle_hdef=hdef[:5],
                  track_first_last=[round(trk[0], 1), round(trk[-1], 1)] if trk else None,
                  cleared_after_s=round(time.time() - t1, 1) if cleared else None, before=before)
        time.sleep(BACK_S)
        self.log("after the clear:", json.dumps(self._needle()))

    def session(self):
        threading.Thread(target=self.turns, daemon=True).start()
        if not self.steering():
            return
        if self.edit():
            self.kill()
        while not self.stopped():
            time.sleep(1)

    def run(self):
        self.log("xs1 start pid", os.getpid())
        for fn in (self.relay, self.rref, self.buslog, self.strip):
            threading.Thread(target=fn, daemon=True).start()
        try:
            if self.setup():
                self.session()
        except Exception as e:
            self.step("exception", False, why=repr(e))
        finally:
            self.clear_override("xs1 ends")
        open(os.path.join(self.dir, "FINISHED"), "w").write(xf5f.now() + "\n")
        self.log("xs1 finished")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--plugin-port", type=int, default=49820)
    ap.add_argument("--relay-port", type=int, default=49841)
    ap.add_argument("--rref-port", type=int, default=49091)
    ap.add_argument("--nfx-port", type=int, default=3496)
    ap.add_argument("--deadline", type=float, default=0.0, help="epoch s; stop then")
    Steer1(ap.parse_args()).run()


if __name__ == "__main__":
    main()
