#!/usr/bin/env python3
"""xf6_glass.py -- the glass side of FPLX6 (AER-8025) in a sim-bench session.

Runs ON the Beelink, started by session.sh beside a private gateway built from
the FPLX6 fix-gateway branch (netfix 3492, the flight plan engine, the xplane
plugin's crossfill).  It is the pyEfis FPL page itself, from the FPLX6 pyEfis
branch, offscreen: the FlightPlan instrument with xplane_import on, on a real
pyavtools FIX client to the private gateway.  So X-Plane's plan is taken in by
the page's own code (FixBridge.read_xfpl, xp_import.build, FlightPlan._commit,
answer_xfpl), not by this script.

The X-Plane-side edit is the bench driver's own plan load, about 55 s into the
session: another plugin's XPLMLoadFMSFlightPlan, which the in-sim plugin
reports as an edit, as it does an edit made on the G1000's pages.

Cases (one per session):
  take     our engine empty: the driver's route is taken; the FPL page shows it
  missing  the page's navaids pack lacks RZS: refused, XP FIX RZS NOT IN <cycle>,
           our plan unchanged
  collide  our engine holds KSBA GVO KSMX, held in the air (FPLX5a): the
           driver's load is lost, XP EDIT LOST, and our plan stays

Every change of the crossfill and route keys goes to steps.jsonl, and the FPL
page is grabbed to glass_<n>.png at each one.

    python xf6_glass.py DIR --case take [--navaids PATH] [--for-s S]
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

A = argparse.ArgumentParser()
A.add_argument("dir")
A.add_argument("--case", choices=("take", "missing", "collide"), required=True)
A.add_argument("--port", type=int, default=3492)
A.add_argument("--airports", default="/data/makerplane-data/navdata/current/airports.sqlite")
A.add_argument("--navaids", default="/data/makerplane-data/navaids/current/navaids.sqlite")
A.add_argument("--procedures", default="/data/makerplane-data/procedures/current/procedures.sqlite")
A.add_argument("--for-s", type=float, default=0.0, help="stop after S seconds (rehearsal)")
A.add_argument("--ias", type=float, default=None,
               help="write IAS (kt) every poll: the airspeed the profile flies, for a gateway "
                    "whose RREF IAS reads near zero while X-Plane places the aircraft")
a = A.parse_args()
D = os.path.abspath(a.dir)
sys.path.insert(0, os.path.join(D, "pyefis", "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import pyavtools.fix as fix  # noqa: E402

KEYS = ("XFILL", "XFSTAT", "XFMSG", "XFSEQ", "XFBASE", "XFACK", "XFAMSG",
        "FPLSEQ", "FPLLDSEQ", "FPLMSG", "FPLCOUNT")


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def log(kind, **kw):
    row = dict(t=utc(), kind=kind, case=a.case, **kw)
    with open(os.path.join(D, "steps.jsonl"), "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row), flush=True)


app = QApplication([])
fix.initialize({"main": {"FixServer": "127.0.0.1", "FixPort": a.port, "FixInitTimeout": 30}})

from pyefis.flightplan import route_string  # noqa: E402
from pyefis.instruments import flight_plan  # noqa: E402

w = flight_plan.FlightPlan(None)
w.resize(600, 900)
w.nasr_db_path, w.navaid_db_path, w.procedures_db_path = a.airports, a.navaids, a.procedures
w.flightplan_dir = os.path.join(D, "fpdir")
os.makedirs(w.flightplan_dir, exist_ok=True)
w.xplane_import = True
w.show()
if not (w._bridge.available and w._bridge.xfpl):
    log("fail", why="the gateway has no route block or no XFPL block",
        available=w._bridge.available, xfpl=w._bridge.xfpl)
    sys.exit(2)
index = w._ensure_waypoint_index()
if not index.wait_ready(timeout=60):
    log("fail", why="navdata did not load in 60 s")
    sys.exit(2)


def write(key, value):
    item = fix.db.get_item(key)
    item.value = value
    item.output_value()


def bus():
    out = {}
    for key in KEYS:
        item = fix.db.get_item(key)
        out[key] = item.value
        if key == "XFSTAT":
            out["XFSTAT_old"] = item.old
    route = w._bridge.read_route()
    out["route"] = " ".join(s.id or s.pt for s in route.waypoints) if route else ""
    return out


shots = [0]


def snap(tag):
    shots[0] += 1
    path = os.path.join(D, "glass_%02d_%s.png" % (shots[0], tag))
    w.update()
    app.processEvents()
    w.grab().save(path)
    return os.path.basename(path)


write("XFILL", 2)
if a.ias is not None:
    write("IAS", a.ias)
if a.case == "collide":
    plan = route_string.expand("KSBA GVO KSMX", index, w._ensure_airway_graph(),
                               w._ensure_procedure_index())
    w._plan = plan
    w._commit()
log("start", bus=bus(), shot=snap("start"), navaids=a.navaids)

last = {}
t0 = time.monotonic()


def poll():
    global last
    if a.ias is not None:
        write("IAS", a.ias)
    if os.path.exists(os.path.join(D, "STOP")) or (a.for_s and time.monotonic() - t0 > a.for_s):
        log("end", bus=bus(), shot=snap("end"))
        app.quit()
        return
    now = bus()
    if now != last:
        moved = [k for k in now if now.get(k) != last.get(k)]
        shot = snap("change") if {"XFACK", "FPLLDSEQ", "route", "XFMSG"} & set(moved) else None
        log("change", moved=moved, bus=now, shot=shot)
        last = now


timer = QTimer()
timer.timeout.connect(poll)
timer.start(500)
app.exec()
fix.stop()
