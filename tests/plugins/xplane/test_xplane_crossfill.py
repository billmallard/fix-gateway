"""X-Plane flight plan crossfill, send only (FPLX4, AER-7315).

The adapter sends the plan the engine loaded to the in-sim plugin
xplane-fpl-bridge, checks the read-back, and keeps or rolls back the whole
plan.  These tests run it on the real database the default configuration
loads, against a stand-in for the plugin:

- ``data/fplx3_g1000_plugin.jsonl`` is the plugin's own log from the FPLX3
  G1000 bench check (X-Plane 12.4.4, 2026-12-01), with X-Plane's licensed
  nav data (XPB-021) replaced by the FAA CIFP's, cycle 2611; the method is in
  ``data/README.md``.  Every line it received is fed through the adapter's
  reader, and its hello, connect plan, read-back, rollback and pilot edit
  drive the tests that need X-Plane's exact wording.
- ``Sim`` loads a pushed .fms text the way FPLX2 measured X-Plane doing it
  (brief section 4.7): each entry read back with X-Plane's own position for
  its ident, a fix its cycle lacks as a lat/lon entry (type 2048) with our
  ident and position, and the saved text rewritten (cycle, altitudes,
  spacing).  The positions here are the FAA CIFP's, cycle 2611.

Section 8.2 of the brief lists the cases: positive, a missing fix, a refused
commit, echo, the link, and a moved entry, an extra entry and a plan too long.
FPLX5a (AER-7875) adds the hold: a plan goes to X-Plane only on the ground
(``IAS`` below ``IAS.Vgnd``), since a load in flight puts its navigator on
entry 0 and no call puts it back reliably.  Every other test is on the ground.
"""

import json
import logging
import socket
import threading
import time
from pathlib import Path

import pytest

import fixgw.plugin as plugin_base
from fixgw import geo
from fixgw.plugins.fpl_exchange import fpl
from fixgw.plugins.xplane import adapter, crossfill

DATA = Path(__file__).parent / "data"
LOG = DATA / "fplx3_g1000_plugin.jsonl"

# Our slot types (FPLfTYPE) and X-Plane's .fms types to its XPLMNavType.
FIX_TYPE = {"AIRPORT": 1, "VOR": 2, "NDB": 3, "INT": 4, "USER WAYPOINT": 5}
NAV_OF_FMS = {1: 1, 2: 2, 3: 4, 11: 512, 28: 2048}

# Positions, and airport and runway threshold elevations: FAA CIFP 2611.
PLACES = {
    "KSBA": ("AIRPORT", 34.426192, -119.841492, 14),
    "RZS": ("VOR", 34.509533, -119.770989, 0),
    "GVO": ("VOR", 34.531319, -120.091089, 0),
    "KSMX": ("AIRPORT", 34.899944, -120.458083, 261),
    "BLOSS": ("INT", 34.307886, -119.724717, 0),
    "NIRLE": ("INT", 34.624317, -120.206844, 0),
    "ELZUS": ("INT", 34.721236, -120.327839, 0),
    "RW30": ("USER WAYPOINT", 34.892619, -120.445619, 261),
    "FLOUT": ("INT", 34.257589, -119.953203, 0),
}
# The route of FPLX2's test plan t1, en route: KSBA, RZS, V12 to GVO, KSMX.
ROUTE = [(0, "", ["KSBA"]), (1, "V12", ["RZS", "GVO"]), (0, "", ["KSMX"])]
ROUTE_TEXT = (
    "I\n1100 Version\nADEP KSBA\nADES KSMX\nNUMENR 4\n"
    "1 KSBA ADEP 0.000000 34.426192 -119.841492\n"
    "3 RZS DRCT 0.000000 34.509533 -119.770989\n"
    "3 GVO V12 0.000000 34.531319 -120.091089\n"
    "1 KSMX ADES 0.000000 34.899944 -120.458083\n")
# As the adapter sends it: with the cycle X-Plane reported, since the bus
# carries none here.
SENT_TEXT = ROUTE_TEXT.replace("1100 Version\n", "1100 Version\nCYCLE 2611\n")


def log_lines(direction="in"):
    return [json.loads(json.loads(line)["line"]) for line in LOG.read_text().splitlines()
            if json.loads(line)["dir"] == direction]


def from_log(kind, reason=None):
    for msg in log_lines():
        if msg.get("type") == kind and (reason is None or msg.get("reason") == reason):
            return msg
    raise LookupError(kind)


HELLO = from_log("hello")

# FPLX2 block a (X-Plane 12.4.4, SR22 G1000, XPNavData cycle 2611): the two
# plans with procedures as the bridge sent them and X-Plane read them back,
# in the shape of maos-workspace makerplane/briefs/fplx2_evidence/
# a_ground_sr22.jsonl at 44b4dfb.  t1 is SID FLOUT5.RZS from RW25, V12 and
# the RNAV 30 from GVO at KSMX; t2 is the STAR PITBL2.PORPS and the ILS 07
# from GVO at KSBA.
#
# The sim's nav data is licensed and may not be reproduced
# (src/fixgw/sim/XPLANE_BEHAVIORS.md, XPB-021), so only X-Plane's behaviour
# is kept: the messages, the entry types and their order, the runway it adds
# to a SID, the fixes it lists twice, and its names for legs with no fix
# ("(413)", "(INTC)", "RZS4", "VECTOR", "(700)").  Every ident, position and
# elevation is the FAA CIFP's, cycle 2611 (public domain).  "RZS4" has no
# FAA record; it sits 4 nm from RZS on the course from FLOUT.  An entry for a
# leg with no fix, which is never compared, takes the position of the entry
# before it.
FPLX2 = [json.loads(line) for line in (DATA / "fplx2_procedures.jsonl").read_text().splitlines()]
T1_SENT, T1_READ, T2_SENT, T2_READ = (json.loads(d["line"]) for d in FPLX2)
# The legs X-Plane built for each procedure, as read back.
XP_PROCEDURES = {
    ("SID", "FLOUT5"): T1_READ["entries"]["primary"][1:7],
    ("APP", "R30"): T1_READ["entries"]["approach"],
    ("STAR", "PITBL2"): T2_READ["entries"]["primary"][1:9],
    ("APP", "I07"): T2_READ["entries"]["approach"],
}
# The plan's slots at the fixture's positions for the same fixes.
TYPE_OF_NAV = {1: "AIRPORT", 4: "VOR", 512: "INT", 2048: "USER WAYPOINT"}
PROC_PLACES = dict(PLACES)
for _legs in XP_PROCEDURES.values():
    for _e in _legs:
        if _e["type"] in TYPE_OF_NAV:
            PROC_PLACES[_e["id"]] = (TYPE_OF_NAV[_e["type"]], _e["lat"], _e["lon"], 0)


def airspeed(database, ias=0.0, vgnd=40.0, old=False):
    """IAS and its Vgnd as the gateway has them (init_data/default.ini sets
    Vgnd 40).  ``tol`` 0, so a slow test never sees it expire."""
    item = database.get_raw_item("IAS")
    item.tol = 0
    if vgnd is None:
        item.aux["Vgnd"] = None     # as the database starts, before init_data
    else:
        item.set_aux_value("Vgnd", vgnd)
    database.write("IAS", ias)
    item.old = old


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def commit(database, segments, seq, loaded=True, places=PLACES):
    """Write a route as the editor does (slots, segment table, count, then
    FPLSEQ last) and, when ``loaded``, FPLLDSEQ as the engine does."""
    slot = 0
    for s, (kind, ident, fixes, *proc) in enumerate(segments, start=1):
        first = slot + 1
        for name in fixes:
            slot += 1
            # "" is a leg with no fix of its own (a CA or VA).
            typ, lat, lon, _alt = places[name] if name else ("USER WAYPOINT", 0.0, 0.0, 0)
            database.write("FPL%dID" % slot, name)
            database.write("FPL%dTYPE" % slot, FIX_TYPE[typ])
            database.write("FPL%dLAT" % slot, lat)
            database.write("FPL%dLON" % slot, lon)
            database.write("FPL%dSGI" % slot, s)
        database.write("FPLS%dKIND" % s, kind)
        database.write("FPLS%dID" % s, ident)
        database.write("FPLS%dFIRST" % s, first)
        database.write("FPLS%dLAST" % s, slot)
        database.write("FPLS%dENT" % s, fixes[0])
        database.write("FPLS%dEXT" % s, fixes[-1])
        # FPLX7: a procedure row's coded ident, transition and runway.
        pid, trn, rwy = proc[0] if proc else ("", "", "")
        database.write("FPLS%dPID" % s, pid)
        database.write("FPLS%dTRN" % s, trn)
        database.write("FPLS%dRWY" % s, rwy)
    database.write("FPLSEGCNT", len(segments))
    database.write("FPLCOUNT", slot)
    database.write("FPLSEQ", seq)
    if loaded:
        database.write("FPLLDSEQ", seq)


class Sim:
    """X-Plane and the in-sim plugin, as FPLX2 measured them: what a pushed
    .fms text reads back as, and a rollback to the plan before."""

    def __init__(self, places=PLACES):
        self.places = places
        self.missing = set()    # idents X-Plane's cycle lacks
        self.moved = {}         # ident -> degrees of latitude moved
        self.extra = {}         # ident -> an entry X-Plane adds after it
        self.entries = []       # the plan it holds
        self.approach = []      # its approach plan
        self.header = []        # the procedure lines of its saved text
        self.saved = None       # the rollback copy
        self.gen = 1
        # (part, coded ident) -> the legs X-Plane builds, as measured.
        self.procedures = dict(XP_PROCEDURES)

    def load(self, text):
        """The primary plan for a pushed text; sets the approach plan and
        header as X-Plane does: SID legs after the departure, STAR legs
        before the destination, the approach in its own plan, and a
        procedure its cycle lacks dropped without a word."""
        lines = text.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("NUMENR")) + 1
        head = [line.split(None, 1) for line in lines[:start - 1] if " " in line]
        names = dict(head)
        procs = {part: [dict(e, proc=True) for e in self.procedures.get((part, names[part]), [])]
                 for part in ("SID", "STAR", "APP") if part in names}
        # The saved text names only the procedures it loaded.
        part_of = {"DEPRWY": "SID", "SID": "SID", "SIDTRANS": "SID", "STAR": "STAR",
                   "STARTRANS": "STAR", "APP": "APP", "APPTRANS": "APP", "DESRWY": "APP"}
        self.header = ["%s %s" % (k, v) for k, v in head
                       if k in part_of and (procs.get(part_of[k]) or k == "DESRWY" and
                                            (procs.get("APP") or procs.get("STAR")))]
        self.approach = procs.get("APP", [])
        entries = self._load_enroute(lines[start:])
        return entries[:1] + procs.get("SID", []) + entries[1:-1] + procs.get("STAR", []) + entries[-1:]

    def _load_enroute(self, lines):
        entries = []
        for line in lines:
            fms, ident, via, _alt, lat, lon = line.split()
            lat, lon = float(lat), float(lon)
            typ = NAV_OF_FMS[int(fms)]
            alt = 0
            if ident in self.missing:
                typ = 2048
            elif ident in self.places:
                _t, lat, lon, alt = self.places[ident]
            lat += self.moved.get(ident, 0.0)
            entries.append({"type": typ, "id": ident, "via": via, "alt": alt,
                            "lat": round(lat, 6), "lon": round(lon, 6)})
            if ident in self.extra:
                e = dict(self.extra[ident])
                e.setdefault("via", "DRCT")
                entries.append(e)
        return entries

    def body(self, kind, gen, reason=None):
        lines = ["I", "1100 Version", "CYCLE 2611 "]
        enroute = [e for e in self.entries if not e.get("proc")]
        if self.entries:
            lines += ["ADEP %s " % self.entries[0]["id"], "ADES %s " % self.entries[-1]["id"]]
            lines += ["%s " % h for h in self.header]
        lines.append("NUMENR %d " % len(enroute))
        fms_of = {v: k for k, v in NAV_OF_FMS.items()}
        for e in enroute:
            lines.append("%d %s %s %d.000000 %.6f %.6f " % (
                fms_of.get(e["type"], 11), e["id"][:5] if e["type"] == 2048 else e["id"],
                e["via"], e["alt"], e["lat"], e["lon"]))
        msg = {"type": kind, "gen": gen, "device": 0, "plan": "\n".join(lines) + "\n",
               "entries": {"primary": [{k: v for k, v in e.items() if k not in ("via", "proc")}
                                       for e in self.entries],
                           "approach": [{k: v for k, v in e.items() if k not in ("via", "proc")}
                                        for e in self.approach]},
               "dest": {"primary": 1 if self.entries else 0, "approach": 0}}
        if reason:
            msg["reason"] = reason
        return msg

    def answer(self, req):
        """The plugin's replies to one request, in order."""
        op = req["op"]
        if op == "push":
            self.saved = (list(self.entries), list(self.approach), list(self.header))
            self.entries = self.load(req["plan"])
            self.gen = max(self.gen, req["gen"])
            return [{"type": "ack", "op": "push", "gen": req["gen"]},
                    self.body("pushed", req["gen"])]
        if op == "rollback":
            self.entries, self.approach, self.header = self.saved
            return [{"type": "ack", "op": "rollback", "gen": req.get("gen")},
                    self.body("rolled_back", req.get("gen"))]
        if op == "hello":
            return [HELLO]
        if op == "hb":
            return []            # plugin 0.2.0 answers nothing
        raise AssertionError("unexpected request %r" % req)


class Bridge:
    """The adapter on a link that is up, its clock, and the requests it sent."""

    def __init__(self, database, sim=None, config=None):
        self.db = database
        airspeed(database)
        self.clock = Clock()
        self.sent = []
        self.sim = sim or Sim()
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.xf = crossfill.Crossfill(self.parent, config or {}, clock=self.clock)
        assert self.xf.enabled
        self.xf.send = self.sent.append
        self.answered = 0

    def connect(self, plan=None):
        """The link comes up: hello, then the plan X-Plane holds."""
        self.xf._reset_link()
        self.xf.link = True
        self.xf.last_rx = self.clock()
        self.xf.handle(HELLO)
        self.xf.handle(plan or self.sim.body("plan", self.sim.gen, reason="connect"))
        self.run()

    def run(self, dt=0.1, passes=5):
        """Let the adapter work, and the sim answer each request."""
        for _ in range(passes):
            self.clock.t += dt
            self.xf.tick()
            while self.answered < len(self.sent):
                req = self.sent[self.answered]
                self.answered += 1
                for msg in self.sim.answer(req):
                    self.xf.handle(msg)

    def heartbeat(self, seconds):
        for n in range(int(seconds)):
            self.clock.t += 1.0
            self.xf.handle({"type": "hb", "seq": n})
            self.run(dt=0.0, passes=1)

    def ops(self):
        return [r["op"] for r in self.sent]

    def bus(self, key):
        r = self.db.read(key)
        return (r[0], r[2])


# --------------------------------------------------------------------------
# What is sent
# --------------------------------------------------------------------------
def test_the_plan_text_is_x_planes_1100_format(database):
    commit(database, ROUTE, seq=3)
    plan, why = fpl.loaded_plan(database.read)
    assert why is None
    exp = crossfill.expected_plan(plan)
    entries, left_out = exp.entries, exp.left_out
    assert left_out == ""
    assert crossfill.fms_text(exp) == ROUTE_TEXT
    # The airway's entry fix is reached direct; the fixes after it on the airway.
    assert [(e["id"], e["via"], e["type"]) for e in entries] == [
        ("KSBA", "ADEP", 1), ("RZS", "DRCT", 4), ("GVO", "V12", 4), ("KSMX", "ADES", 1)]
    assert crossfill.fms_text(exp, "2611").splitlines()[2] == "CYCLE 2611"


def test_procedures_are_left_out_and_named(database):
    route = ROUTE + [(4, "R30.GVO", ["GVO", "NIRLE", "ELZUS", "RW30"])]
    commit(database, route, seq=3)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    entries, left_out = exp.entries, exp.left_out
    assert [e["id"] for e in entries] == ["KSBA", "RZS", "GVO", "KSMX"]
    assert left_out == "XP NO APPROACH"
    commit(database, [(0, "", ["KSBA"]), (2, "FLOUT5.RZS", ["FLOUT", "RZS"])] + ROUTE[1:], seq=4)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    entries, left_out = exp.entries, exp.left_out
    assert left_out == "XP NO SID"
    assert [e["id"] for e in entries] == ["KSBA", "RZS", "GVO", "KSMX"]


def test_user_waypoint_idents_are_cut_to_five(database):
    places = dict(PLACES, BENCH1=("USER WAYPOINT", 34.7, -120.3, 0))
    commit(database, [(0, "", ["KSBA"]), (0, "", ["BENCH1"]), (0, "", ["KSMX"])], seq=3,
           places=places)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    entries = exp.entries
    assert entries[1] == {"id": "BENCH", "type": 2048, "fms": 28, "via": "DRCT",
                          "lat": 34.7, "lon": -120.3}


def test_a_plan_without_both_airports_is_refused(database):
    commit(database, [(0, "", ["RZS"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=3)
    with pytest.raises(crossfill.Refused, match="XP NO DEPARTURE AIRPORT"):
        crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    commit(database, [(0, "", ["KSBA"]), (0, "", ["RZS"]), (0, "", ["GVO"])], seq=4)
    with pytest.raises(crossfill.Refused, match="XP NO DESTINATION AIRPORT"):
        crossfill.expected_plan(fpl.loaded_plan(database.read)[0])


# --------------------------------------------------------------------------
# Brief 8.2, case 1: positive
# --------------------------------------------------------------------------
def test_positive_a_commit_is_sent_and_read_back(database):
    b = Bridge(database)
    b.connect()
    # X-Plane holds only KSBA (the FPLX3 log's connect plan); our engine has
    # nothing loaded, so nothing is sent.
    assert b.ops() == []
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push"]
    assert b.sent[0]["plan"] == SENT_TEXT
    assert b.sent[0]["gen"] == 2
    assert [e["id"] for e in b.sim.entries] == ["KSBA", "RZS", "GVO", "KSMX"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    # The first send after connect is annunciated.
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    # The next one is quiet.
    commit(database, [(0, "", ["KSBA"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=4)
    b.run()
    assert b.ops() == ["push", "push"]
    assert b.sent[1]["gen"] == 3
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("", False)


def test_positive_with_an_approach_reads_partial(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE + [(4, "R30.GVO", ["GVO", "NIRLE", "ELZUS", "RW30"])], seq=3)
    b.run()
    assert b.sent[0]["plan"] == SENT_TEXT
    assert b.bus("XFSTAT") == (crossfill.PARTIAL, False)
    assert b.bus("XFMSG") == ("XP SENT 4, NO APPROACH", False)
    commit(database, ROUTE + [(4, "R30.GVO", ["GVO", "NIRLE", "RW30"])], seq=4)
    b.run()
    # In step already, so not sent again, and still partial.
    assert b.ops() == ["push"]
    assert b.bus("XFMSG") == ("XP NO APPROACH", False)


# --------------------------------------------------------------------------
# Brief 8.2, case 2: a fix X-Plane's cycle lacks
# --------------------------------------------------------------------------
def test_a_fix_x_plane_lacks_rolls_back(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    before = list(b.sim.entries)
    b.sim.missing.add("BLOSS")
    commit(database, [(0, "", ["KSBA"]), (0, "", ["BLOSS"]), (0, "", ["GVO"]), (0, "", ["KSMX"])],
           seq=4)
    b.run()
    assert b.ops() == ["push", "push", "rollback"]
    assert b.sent[2]["gen"] == b.sent[1]["gen"]
    # X-Plane's plan is the one before the commit.
    assert b.sim.entries == before
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP NO FIX BLOSS", False)
    # Our engine still has the new plan loaded: the bridge never touches it.
    assert database.read("FPLLDSEQ")[0] == 4


def test_the_fplx2_read_back_of_bloss_is_a_missing_fix(database):
    """FPLX2 t8, as X-Plane really answered, at the FAA CIFP's positions:
    BLOSS loaded as a lat/lon entry (2048) with our ident and position, so
    ident and distance both pass."""
    commit(database, [(0, "", ["KSBA"]), (0, "", ["BLOSS"]), (0, "", ["GVO"]), (0, "", ["KSMX"])],
           seq=4)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    entries = exp.entries
    readback = {"entries": {"primary": [
        {"type": 1, "id": "KSBA", "alt": 14, "lat": 34.426192, "lon": -119.841492},
        {"type": 2048, "id": "BLOSS", "alt": 0, "lat": 34.307886, "lon": -119.724717},
        {"type": 4, "id": "GVO", "alt": 0, "lat": 34.531319, "lon": -120.091089},
        {"type": 1, "id": "KSMX", "alt": 261, "lat": 34.899944, "lon": -120.458083}],
        "approach": []}}
    assert crossfill.check(exp, readback) == "XP NO FIX BLOSS"
    readback["entries"]["primary"][1]["type"] = 512
    assert crossfill.check(exp, readback) == ""


# --------------------------------------------------------------------------
# Brief 8.2, case 3: a refused commit never travels
# --------------------------------------------------------------------------
def test_a_refused_commit_is_not_sent(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    commit(database, ROUTE, seq=4)   # FPLMSG says the commit was fine; quiet again
    b.run()
    msg = b.bus("XFMSG")
    # The engine refuses seq 5: the slots change, FPLLDSEQ stays at 4.
    commit(database, [(0, "", ["KSBA"]), (0, "", ["BLOSS"]), (0, "", ["KSMX"])], seq=5,
           loaded=False)
    b.run()
    assert b.ops() == ["push"]
    assert b.bus("XFMSG") == msg
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    # Nor on a reconnect, when the slots still hold the refused route.
    b.connect()
    assert b.ops() == ["push"]


# --------------------------------------------------------------------------
# Brief 8.2, case 4: echo
# --------------------------------------------------------------------------
def test_no_echo_after_a_push(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    gen = b.sim.gen
    # Five minutes of heartbeats, with X-Plane's plan as X-Plane re-saved it.
    b.heartbeat(300)
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    # The same route committed again is the same content: not sent.
    commit(database, ROUTE, seq=4)
    b.run()
    assert b.ops() == ["push"]
    assert b.sim.gen == gen
    # X-Plane's re-save rewrites cycle, altitudes and spacing; the content is equal.
    pushed = b.sim.body("plan", gen, reason="request")
    assert pushed["plan"] != ROUTE_TEXT
    assert crossfill.holds(b.xf.sent, pushed)


def test_an_edit_in_the_sim_is_logged_not_answered(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    # An off-route Direct-To in the G1000 appends the fix after ADES (FPLX2 4.7 item 4).
    b.sim.entries.append({"type": 512, "id": "BLOSS", "via": "DRCT", "alt": 0,
                          "lat": 34.307886, "lon": -119.724717})
    b.xf.handle(b.sim.body("plan", 5, reason="edit"))
    b.run()
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP EDITED IN SIM", False)
    # The next commit overwrites the edit, with a generation past X-Plane's.
    commit(database, ROUTE, seq=4)
    b.run()
    assert b.ops() == ["push", "push"]
    assert b.sent[1]["gen"] == 6
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


# --------------------------------------------------------------------------
# Brief 8.2, case 5: the link
# --------------------------------------------------------------------------
def test_link_lost_goes_old_and_reconnect_sends(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    b.heartbeat(2)
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    # X-Plane stops: no line for LINK_LOST_S.
    b.clock.t += crossfill.LINK_LOST_S + 0.5
    b.xf.tick()
    assert not b.xf.link
    assert b.bus("XFSTAT") == (crossfill.NO_LINK, True)
    assert b.bus("XFMSG") == ("XP NO LINK", False)
    # X-Plane restarts with an empty plan; the reconnect sends ours, annunciated.
    b.sim = Sim()
    b.connect(b.sim.body("plan", 0, reason="connect"))
    assert b.ops() == ["push", "push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("XP SENT 4", False)


def test_reconnect_to_a_sim_that_kept_the_plan_sends_nothing(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    b.connect(b.sim.body("plan", b.sim.gen, reason="connect"))
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


def test_xstat_goes_old_by_its_tol_without_heartbeats(database):
    b = Bridge(database)
    b.connect()
    item = database.get_raw_item("XFSTAT")
    assert item.tol == 3000
    item.timestamp -= 3.5
    assert database.read("XFSTAT")[2] is True


# --------------------------------------------------------------------------
# The fixture tests the brief adds
# --------------------------------------------------------------------------
def test_an_entry_moved_0_6_nm_rolls_back(database):
    b = Bridge(database)
    b.sim.moved["GVO"] = 0.6 / 60.0
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push", "rollback"]
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP MOVED GVO 0.6NM", False)
    # Under the limit it stays.
    b.sim.moved["GVO"] = 0.4 / 60.0
    commit(database, ROUTE, seq=4)
    b.run()
    assert b.ops() == ["push", "rollback", "push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


def test_an_airport_has_one_nm(database):
    b = Bridge(database)
    b.sim.moved["KSMX"] = 0.9 / 60.0
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push"]
    b.sim.moved["KSMX"] = 1.1 / 60.0
    commit(database, [(0, "", ["KSBA"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=4)
    b.run()
    assert b.ops() == ["push", "push", "rollback"]
    assert b.bus("XFMSG") == ("XP MOVED KSMX 1.1NM", False)


def test_an_extra_entry_rolls_back(database):
    """AER-809: X-Plane put a transition's fix in the route."""
    b = Bridge(database)
    b.sim.extra["GVO"] = {"type": 512, "id": "ELZUS", "alt": 0,
                          "lat": 34.721236, "lon": -120.327839}
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push", "rollback"]
    assert b.bus("XFMSG") == ("XP EXTRA ELZUS", False)
    # And one after the destination, where a G1000 Direct-To puts it.
    b.sim.extra = {"KSMX": {"type": 4, "id": "RZS", "alt": 0,
                            "lat": 34.509533, "lon": -119.770989}}
    commit(database, ROUTE, seq=4)
    b.run()
    assert b.ops() == ["push", "rollback", "push", "rollback"]
    assert b.bus("XFMSG") == ("XP EXTRA RZS", False)


def test_a_plan_of_100_en_route_entries_is_refused(database):
    places = dict(PLACES)
    fixes = []
    for n in range(98):
        name = "WP%03d" % n
        places[name] = ("INT", 34.0 + n * 0.01, -120.0, 0)
        fixes.append((0, "", [name]))
    commit(database, [(0, "", ["KSBA"])] + fixes + [(0, "", ["KSMX"])], seq=3, places=places)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    entries = exp.entries
    assert len(entries) == 100      # the largest plan X-Plane takes: sent
    # 100 en-route entries and the two airports: one route block cannot carry
    # it, so the plan is built by hand.
    points = ([fpl.Point("KSBA", "AIRPORT", 34.426192, -119.841492)]
              + [fpl.Point("WP%03d" % n, "INT", 34.0 + n * 0.01, -120.0) for n in range(100)]
              + [fpl.Point("KSMX", "AIRPORT", 34.899944, -120.458083)])
    with pytest.raises(crossfill.Refused, match="XP TOO LONG 102"):
        crossfill.expected_plan(fpl.Plan(points=points))


def test_a_too_long_plan_is_not_sent(database, monkeypatch):
    monkeypatch.setattr(crossfill, "MAX_ENTRIES", 3)
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == []
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP TOO LONG 4", False)


def test_an_approach_left_in_x_plane_rolls_back(database):
    """The gateway sends no approach, so an approach plan in the read-back is
    X-Plane's own, and the plans are not the same."""
    commit(database, ROUTE, seq=3)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    entries = exp.entries
    sim = Sim()
    sim.entries = sim.load(ROUTE_TEXT)
    msg = sim.body("pushed", 2)
    assert crossfill.check(exp, msg) == ""
    msg["entries"]["approach"] = from_log("pushed")["entries"]["approach"]
    assert crossfill.check(exp, msg) == "XP APPROACH DIFFERS"


# --------------------------------------------------------------------------
# FPLX7: procedures by coded ident
# --------------------------------------------------------------------------
# FPLX2's t1 as the pyEfis editor writes it: the SID's legs (a CA and a CF
# with no fix of their own, as our pack codes them; X-Plane reads them back
# as "(413)" and "(INTC)"), the airway from the SID's exit fix, and the
# approach and missed (a hold at WINCH, so WINCH twice).
SID_FLOUT5 = (2, "FLOUT5.RW25.RZS", ["", "", "FLOUT", "RZS4", "RZS"], ("FLOUT5", "RZS", "RW25"))
APP_R30 = (4, "RNAV30.GVO", ["GVO", "NIRLE", "ELZUS", "PAMJI", "CIMSO", "ANIBY", "RW30"],
           ("R30", "GVO", "RW30"))
MISSED_R30 = (5, "RNAV30", ["HANNU", "WINCH", "WINCH"], ("R30", "GVO", "RW30"))
T1 = [(0, "", ["KSBA"]), SID_FLOUT5, (1, "V12", ["RZS", "GVO"]), APP_R30, MISSED_R30,
      (0, "", ["KSMX"])]
# FPLX2's t2: the STAR from PORPS (its last leg a vector, no fix) and the
# ILS 07 from GVO with its missed.
T2 = [(0, "", ["KSMX"]),
      (3, "PITBL2.PORPS", ["PORPS", "HMBOY", "PITBL", "TELLA", "STBBZ", "HHOME", "LCLRK", ""],
       ("PITBL2", "PORPS", "")),
      (4, "ILS07.GVO", ["GVO", "YONNI", "HABUT", "GOYED", "NAPPS", "RW07"], ("I07", "GVO", "RW07")),
      (5, "ILS07", ["GOLET", "GOLET"], ("I07", "GVO", "RW07")),
      (0, "", ["KSBA"])]


def header(text):
    """The lines of a .fms text from ADEP to NUMENR."""
    lines = [line.strip() for line in text.splitlines()]
    return lines[next(i for i, x in enumerate(lines) if x.startswith("ADEP")):
                 next(i for i, x in enumerate(lines) if x.startswith("NUMENR")) + 1]


def test_procedures_are_sent_by_coded_ident_as_fplx2_loaded_them(database):
    """The header is the one X-Plane loaded in FPLX2, line for line: the
    coded idents come from FPLSfPID/TRN/RWY, not the display name."""
    commit(database, T1, seq=3, places=PROC_PLACES)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    assert exp.left_out == ""
    assert header(crossfill.fms_text(exp, "2611")) == header(T1_SENT["plan"])
    # The en-route part is unchanged: the SID's exit fix is the airway's entry.
    assert [(e["id"], e["via"]) for e in exp.entries] == [
        ("KSBA", "ADEP"), ("RZS", "DRCT"), ("GVO", "V12"), ("KSMX", "ADES")]
    commit(database, T2, seq=4, places=PROC_PLACES)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    assert header(crossfill.fms_text(exp, "2611")) == header(T2_SENT["plan"])


def test_fplx2s_own_read_backs_pass_the_check(database):
    """X-Plane's answers to t1 and t2 match the plan's slots leg for leg:
    its "(413)"/"VECTOR" entries for legs with no fix, the runway it adds to
    a SID, the SID's exit fix twice and the hold fix twice are all expected."""
    commit(database, T1, seq=3, places=PROC_PLACES)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    assert crossfill.check(exp, T1_READ) == ""
    assert crossfill.holds(exp, T1_READ)
    commit(database, T2, seq=4, places=PROC_PLACES)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    assert crossfill.check(exp, T2_READ) == ""
    # And t1's answer is not t2's plan.
    assert crossfill.check(exp, T1_READ) != ""


def test_a_vor_dme_approach_goes_by_its_coded_prefix(database):
    """D and S approaches both display as VORDME (pyEfis proc_load); the
    push sends the coded ident from FPLSfPID, never one rebuilt from it."""
    for coded in ("S29", "D29"):
        app = (4, "VORDME29.GVO", ["GVO", "NIRLE"], (coded, "GVO", "RW29"))
        commit(database, ROUTE + [app], seq=3, places=PROC_PLACES)
        exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
        text = crossfill.fms_text(exp)
        assert "APP %s\n" % coded in text
        assert "DESRWY RW29\n" in text


def test_a_procedure_without_its_coded_ident_is_left_out(database):
    """An editor from before FPLX7 writes no PID: that procedure stays out,
    and is named, while one with its PID goes."""
    app_no_pid = APP_R30[:3]
    commit(database, [T1[0], SID_FLOUT5, T1[2], app_no_pid, T1[5]], seq=3, places=PROC_PLACES)
    exp = crossfill.expected_plan(fpl.loaded_plan(database.read)[0])
    assert exp.left_out == "XP NO APPROACH"
    assert [kv[0] for kv in exp.header()] == ["DEPRWY", "SID", "SIDTRANS"]


def test_positive_procedures_cross_and_read_in_step(database):
    b = Bridge(database)
    b.connect()
    commit(database, T1, seq=3, places=PROC_PLACES)
    b.run()
    assert b.ops() == ["push"]
    assert "APP R30" in b.sent[0]["plan"]
    assert b.sim.approach and b.sim.approach[0]["id"] == "GVO"
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    # Echo: the same plan committed again is not sent again, and the sim's
    # re-save is still ours.
    commit(database, T1, seq=4, places=PROC_PLACES)
    b.run()
    assert b.ops() == ["push"]
    b.xf.handle(b.sim.body("plan", b.sim.gen, reason="edit"))
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


def test_a_procedure_x_planes_cycle_lacks_rolls_back_by_name(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3, places=PROC_PLACES)
    b.run()
    before = (list(b.sim.entries), list(b.sim.approach))
    # X-Plane's cycle has no S29 at KSMX: the plan loads without it.
    app = (4, "VORDME29.GVO", ["GVO", "NIRLE", "ELZUS"], ("S29", "GVO", "RW29"))
    commit(database, ROUTE + [app], seq=4, places=PROC_PLACES)
    b.run()
    assert b.ops() == ["push", "push", "rollback"]
    assert (b.sim.entries, b.sim.approach) == before
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP NO APP S29", False)
    # The same for a SID.
    del b.sim.procedures[("SID", "FLOUT5")]
    commit(database, T1, seq=5, places=PROC_PLACES)
    b.run()
    assert b.ops()[-2:] == ["push", "rollback"]
    assert b.bus("XFMSG") == ("XP NO SID FLOUT5", False)


def test_a_procedure_x_plane_builds_differently_rolls_back(database):
    b = Bridge(database)
    b.connect()
    legs = [dict(e) for e in XP_PROCEDURES[("APP", "R30")]]
    del legs[3]     # PAMJI missing from X-Plane's coding of the approach
    b.sim.procedures[("APP", "R30")] = legs
    commit(database, T1, seq=3, places=PROC_PLACES)
    b.run()
    assert b.ops() == ["push", "rollback"]
    assert b.bus("XFMSG") == ("XP APP R30 DIFFERS", False)
    # A STAR leg 0.6 nm from ours.
    b = Bridge(database)
    b.connect()
    legs = [dict(e) for e in XP_PROCEDURES[("STAR", "PITBL2")]]
    legs[2]["lat"] += 0.01
    b.sim.procedures[("STAR", "PITBL2")] = legs
    commit(database, T2, seq=4, places=PROC_PLACES)
    b.run()
    # (The new link first finds t1 not in the sim, and sends it.)
    assert b.ops()[-2:] == ["push", "rollback"]
    assert b.bus("XFMSG") == ("XP MOVED PITBL 0.6NM", False)


def test_an_approach_removed_in_the_sim_reads_differ(database):
    b = Bridge(database)
    b.connect()
    commit(database, T1, seq=3, places=PROC_PLACES)
    b.run()
    b.sim.approach = []
    b.xf.handle(b.sim.body("plan", b.sim.gen + 1, reason="edit"))
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP EDITED IN SIM", False)


# --------------------------------------------------------------------------
# The plugin's other answers
# --------------------------------------------------------------------------
def test_no_read_back_rolls_back(database):
    b = Bridge(database)
    b.connect()
    b.sim.answer = lambda req: [{"type": "ack", "op": req["op"], "gen": req.get("gen")}]
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.SYNCING, False)
    b.clock.t += 4.0 + crossfill.READBACK_GRACE_S
    b.xf.handle({"type": "hb", "seq": 1})
    b.xf.tick()
    assert b.ops() == ["push", "rollback"]
    assert b.bus("XFMSG") == ("XP NO READBACK", False)


def test_busy_is_retried(database):
    b = Bridge(database)
    b.connect()
    real = b.sim.answer
    calls = []

    def busy_once(req):
        calls.append(req["op"])
        if len(calls) == 1:
            return [{"type": "error", "op": "push", "gen": req["gen"], "code": "busy",
                     "msg": "a push or rollback is still settling"}]
        return real(req)
    b.sim.answer = busy_once
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push"]
    b.run(dt=crossfill.BUSY_RETRY_S / 2, passes=3)
    assert b.ops() == ["push", "push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


def test_an_x_plane_without_the_api_is_annunciated(database):
    b = Bridge(database)
    b.xf.link = True
    b.xf.last_rx = b.clock()
    b.xf.handle(dict(HELLO, api=False))
    b.xf.handle(b.sim.body("plan", 1, reason="connect"))
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == []
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP NO FMS", False)


def test_xfill_off_sends_nothing_and_on_sends_annunciated(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    database.write("XFILL", 0)
    assert b.xf.xfill() == 0
    database.write("XFILL", 1)
    b.run()
    # Switched on again with X-Plane already holding the plan: nothing to send.
    assert b.ops() == ["push"]
    b.sim.entries = b.sim.entries[:1]
    b.xf.handle(b.sim.body("plan", 9, reason="request"))
    database.write("XFILL", 0)
    database.write("XFILL", 1)
    b.run()
    assert b.ops() == ["push", "push"]
    assert b.bus("XFMSG") == ("XP SENT 4", False)


def test_a_message_that_raises_is_logged_and_the_next_is_handled(database, caplog):
    """XPPUBGUARD1 (register 7.42 WF14): a plan with ``entries`` a list, not
    the object the protocol names, raised out of ``feed`` and ended the
    crossfill thread.  It is logged, and the heartbeat behind it is read."""
    b = Bridge(database)
    b.connect()
    b.parent.db_get_item("XFSTAT").old = True
    bad = {"type": "plan", "gen": 7, "reason": "edit", "entries": [{"id": "KSBA"}]}
    with caplog.at_level("WARNING"):
        b.xf.feed((json.dumps(bad) + "\n" + json.dumps({"type": "hb", "seq": 1})
                   + "\n").encode("utf-8"))
    assert b.bus("XFSTAT")[1] is False      # the heartbeat refreshed it
    assert any("'plan'" in r.getMessage() for r in caplog.records
               if r.levelname == "WARNING")


# --------------------------------------------------------------------------
# FPLX5a: only on the ground
# --------------------------------------------------------------------------
def test_in_flight_a_commit_is_held_until_the_ground(database):
    b = Bridge(database)
    b.connect()
    airspeed(database, 110.0)
    commit(database, ROUTE, seq=3)
    b.run()
    # Not sent: a load would put X-Plane on entry 0, the departure airport.
    assert b.ops() == []
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP HELD IN FLIGHT", False)
    # A second commit in flight is held as well; only the latest goes.
    commit(database, [(0, "", ["KSBA"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=4)
    b.run()
    assert b.ops() == []
    # At Vgnd it is still flying (IAS below Vgnd is the ground).
    airspeed(database, 40.0)
    b.run()
    assert b.ops() == []
    airspeed(database, 39.0)
    b.run()
    assert b.ops() == ["push"]
    assert [e["id"] for e in b.sim.entries] == ["KSBA", "GVO", "KSMX"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("XP SENT 3", False)


def test_without_a_usable_airspeed_the_plan_is_held(database):
    b = Bridge(database)
    b.connect()
    for ias, vgnd, old in ((0.0, 40.0, True), (0.0, None, False)):
        airspeed(database, ias, vgnd, old)
        commit(database, ROUTE, seq=3)
        b.run()
        assert b.ops() == []
        assert b.bus("XFMSG") == ("XP HELD NO IAS", False)
        assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    # Airspeed back, but flying: still held, and the message says why.
    airspeed(database, 110.0)
    b.run()
    assert b.ops() == []
    assert b.bus("XFMSG") == ("XP HELD IN FLIGHT", False)
    bad = database.get_raw_item("IAS")
    airspeed(database, 0.0)
    bad.bad = True
    commit(database, ROUTE, seq=4)
    b.run()
    assert b.ops() == []
    bad.bad = False
    b.run()
    assert b.ops() == ["push"]
    assert b.bus("XFMSG") == ("XP SENT 4", False)


def test_a_reconnect_in_flight_is_held(database):
    """X-Plane restarted in flight with another plan: the reconnect send of
    FPLX4 waits for the ground too."""
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push"]
    airspeed(database, 110.0)
    b.sim = Sim()
    b.connect(b.sim.body("plan", 0, reason="connect"))
    assert b.ops() == ["push"]
    assert b.bus("XFMSG") == ("XP HELD IN FLIGHT", False)
    # Switching crossfill off and on in flight does not send either.
    database.write("XFILL", 0)
    database.write("XFILL", 1)
    b.run()
    assert b.ops() == ["push"]
    airspeed(database, 0.0)
    b.run()
    assert b.ops() == ["push", "push"]
    assert b.bus("XFMSG") == ("XP SENT 4", False)


def test_in_flight_a_plan_x_plane_holds_already_is_in_step(database):
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    airspeed(database, 110.0)
    # The same route committed again in flight: an echo, nothing to hold.
    commit(database, ROUTE, seq=4)
    b.run()
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("", False)
    assert not b.xf.held


# --------------------------------------------------------------------------
# The steering watchdog's heartbeat (XPSTEER2)
# --------------------------------------------------------------------------
WATCHDOG_HELLO = dict(HELLO, plugin="0.2.0", watchdog_ms=2000)


def hbs(b):
    return [r for r in b.sent if r["op"] == "hb"]


def test_a_plugin_with_a_watchdog_hears_once_a_second_whether_we_steer(database):
    b = Bridge(database)
    steering = [False]
    b.xf.steering = lambda: steering[0]
    b.connect()
    b.xf.handle(WATCHDOG_HELLO)
    b.run(dt=0.0, passes=1)
    assert hbs(b) == [{"op": "hb", "steer": 0, "fd": 0}]
    b.heartbeat(5)               # the plugin's beats keep the link; ours go once a second
    assert len(hbs(b)) == 6
    # Steering starts: said at once, not at the next second.
    steering[0] = True
    b.run(dt=0.1, passes=1)
    assert hbs(b)[-1] == {"op": "hb", "steer": 1, "fd": 0}
    assert len(hbs(b)) == 7
    b.run(dt=0.1, passes=5)
    assert len(hbs(b)) == 7
    b.heartbeat(3)
    assert [r["steer"] for r in hbs(b)[-3:]] == [1, 1, 1]
    steering[0] = False
    b.run(dt=0.1, passes=1)
    assert hbs(b)[-1] == {"op": "hb", "steer": 0, "fd": 0}


# The flight director watchdog rides the same heartbeat (ATTWDOG1)
FD_HELLO = dict(WATCHDOG_HELLO, plugin="0.3.0", watchdog_fd=1)


def test_the_heartbeat_says_when_the_inner_loop_holds_the_flight_director(database, caplog):
    b = Bridge(database)
    fd = [False]
    b.xf.fd_override = lambda: fd[0]
    b.connect()
    b.xf.handle(FD_HELLO)
    b.run(dt=0.0, passes=1)
    assert hbs(b) == [{"op": "hb", "steer": 0, "fd": 0}]
    # xplane_inner engages: said at once, then once a second.
    fd[0] = True
    b.run(dt=0.1, passes=1)
    assert hbs(b)[-1] == {"op": "hb", "steer": 0, "fd": 1}
    n = len(hbs(b))
    b.run(dt=0.1, passes=5)
    assert len(hbs(b)) == n
    b.heartbeat(3)
    assert [r["fd"] for r in hbs(b)[-3:]] == [1, 1, 1]
    # It lets go: said at once.
    fd[0] = False
    b.run(dt=0.1, passes=1)
    assert hbs(b)[-1] == {"op": "hb", "steer": 0, "fd": 0}
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING
                and "flight director" in r.getMessage()]


def test_a_plugin_that_cannot_clear_the_flight_director_is_logged_once(database, caplog):
    """Plugin 0.2.0 watches only override_gps: a dead gateway would leave
    X-Plane flying the last pitch and bank (XPB-035)."""
    b = Bridge(database)
    b.xf.fd_override = lambda: True
    b.connect()
    b.xf.handle(WATCHDOG_HELLO)
    with caplog.at_level(logging.WARNING):
        b.run(dt=0.0, passes=1)
        b.heartbeat(3)
    assert hbs(b)[-1] == {"op": "hb", "steer": 0, "fd": 1}
    said = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING
            and "flight director" in r.getMessage()]
    assert len(said) == 1
    assert "plugin 0.2.0" in said[0] and "last pitch and bank" in said[0]


def test_by_default_the_heartbeat_asks_the_holder_of_the_inner_loop_keys(database):
    b = Bridge(database)
    assert b.xf.fd_override is crossfill._inner_loop_holds_fd
    assert crossfill._inner_loop_holds_fd() is False      # no inner loop at all


def test_an_older_plugin_is_sent_no_heartbeat(database):
    """Plugin 0.1 answers an op it does not know with unknown_op."""
    b = Bridge(database)
    b.xf.steering = lambda: True
    b.connect()
    b.heartbeat(5)
    assert hbs(b) == []


def test_no_heartbeat_once_the_link_is_lost(database):
    b = Bridge(database)
    b.xf.steering = lambda: True
    b.connect()
    b.xf.handle(WATCHDOG_HELLO)
    b.run(dt=0.0, passes=1)
    assert len(hbs(b)) == 1
    b.clock.t += crossfill.LINK_LOST_S + 0.5
    b.xf.tick()
    b.run(dt=1.0, passes=3)
    assert len(hbs(b)) == 1
    assert b.bus("XFSTAT") == (crossfill.NO_LINK, True)


def test_every_line_the_fplx3_bench_received_is_read(database):
    """The plugin's real messages go through the adapter's line reader."""
    b = Bridge(database)
    b.xf.link = True
    b.xf.last_rx = b.clock()
    raw = b"".join((json.dumps(m) + "\n").encode() for m in log_lines("in"))
    # Split across reads at an awkward place, as TCP may.
    b.xf.feed(raw[:37])
    b.xf.feed(raw[37:])
    assert b.xf.hello["plugin"] == "0.1.0"
    assert b.xf.gen_seen == 4
    assert b.xf.xp_plan["reason"] == "edit"


def test_the_alignment_table(database):
    commit(database, ROUTE + [(4, "R30.GVO", ["GVO", "NIRLE", "RW30"])], seq=3)
    plan = fpl.loaded_plan(database.read)[0]
    msg = from_log("pushed")
    table = crossfill.align(plan, msg)
    assert table[0] == ("KSBA", ("primary", 0))
    assert table[1] == ("RZS", None)
    assert ("NIRLE", ("approach", 1)) in table


# --------------------------------------------------------------------------
# Over a real socket
# --------------------------------------------------------------------------
class PluginServer:
    """The in-sim plugin on a loopback TCP port: hello and the connect plan
    from the FPLX3 log, a heartbeat, and the Sim's answers to requests."""

    def __init__(self, sim):
        self.sim = sim
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.received = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        self.srv.settimeout(0.2)
        while not self.stop.is_set():
            try:
                conn, _ = self.srv.accept()
            except socket.timeout:
                continue
            with conn:
                self.talk(conn)

    def talk(self, conn):
        def say(msg):
            conn.sendall((json.dumps(msg) + "\n").encode())
        say(HELLO)
        say(from_log("plan", "connect"))
        conn.settimeout(0.1)
        buf = b""
        seq = 0
        last_hb = time.monotonic()
        while not self.stop.is_set():
            if time.monotonic() - last_hb > 0.2:
                seq += 1
                say({"type": "hb", "seq": seq})
                last_hb = time.monotonic()
            try:
                data = conn.recv(65536)
            except socket.timeout:
                continue
            if not data:
                return
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                req = json.loads(line)
                self.received.append(req)
                for msg in self.sim.answer(req):
                    say(msg)

    def close(self):
        self.stop.set()
        self.thread.join(2.0)
        self.srv.close()


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def test_over_a_socket_send_then_lose_the_link(database, monkeypatch, tmp_path):
    monkeypatch.setattr(crossfill, "LINK_LOST_S", 0.6)
    sim = Sim()
    server = PluginServer(sim)
    airspeed(database)
    parent = plugin_base.PluginBase("xplane", {}, {})
    raw = tmp_path / "raw.jsonl"
    xf = crossfill.Crossfill(parent, {"host": "127.0.0.1", "port": server.port,
                                      "raw_log": str(raw)})
    try:
        xf.start()
        assert wait_for(lambda: xf.xp_plan is not None)
        commit(database, ROUTE, seq=3)
        assert wait_for(lambda: database.read("XFSTAT")[0] == crossfill.IN_STEP)
        assert [r["op"] for r in server.received] == ["push"]
        assert server.received[0]["plan"] == SENT_TEXT
        assert database.read("XFMSG")[0] == "XP SENT 4"
        assert database.read("XFSTAT")[2] is False
        server.close()
        assert wait_for(lambda: database.read("XFSTAT")[0] == crossfill.NO_LINK)
        assert database.read("XFSTAT")[2] is True
        assert database.read("XFMSG")[0] == "XP NO LINK"
        # The raw log holds both directions, in the plugin's bench-log format.
        rows = [json.loads(line) for line in raw.read_text().splitlines()]
        assert {r["dir"] for r in rows} == {"in", "out"}
        assert json.loads(rows[0]["line"])["type"] == "hello"
        assert any(json.loads(r["line"]).get("op") == "push" for r in rows if r["dir"] == "out")
    finally:
        xf.stop()
        xf.close()
        server.close()


def test_no_plugin_at_all_says_no_link(database):
    """Crossfill on, X-Plane not running: XFMSG says so, which an install with
    crossfill off (XFSTAT never written, so also 0 and old) never shows."""
    parent = plugin_base.PluginBase("xplane", {}, {})

    def refuse(address, timeout):
        raise ConnectionRefusedError(111, "refused")
    xf = crossfill.Crossfill(parent, {"host": "127.0.0.1"}, connect=refuse)
    try:
        xf.start()
        assert wait_for(lambda: database.read("XFMSG")[0] == "XP NO LINK")
        assert database.read("XFSTAT")[0] == crossfill.NO_LINK
        assert database.read("XFSTAT")[2] is True
    finally:
        xf.stop()
        xf.close()


# --------------------------------------------------------------------------
# FPLX5: the active leg (brief section 6, as ruled on AER-8026)
# --------------------------------------------------------------------------
# X-Plane's leg is read, never set: on the sim bench 5 of 29 set_dest and
# direct_to calls flew the leg asked for (doc/evidence/aer-8026-fplx5-bench/).
# With GPSSRC 1 our engine follows X-Plane through FPLCMD; with GPSSRC 0 a
# difference is said, never written.  ROUTE's slots are 1 KSBA, 2 RZS, 3 GVO,
# 4 KSMX, which X-Plane holds as primary entries 0 to 3.
def follow_bridge(database, gpssrc, route=ROUTE, places=PLACES):
    b = Bridge(database)
    b.connect()
    commit(database, route, seq=3, places=places)
    b.run()
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    for key, value in (("GPSSRC", gpssrc), ("MAGVAR", 0.0), ("FPLSTATE", 1), ("FPLSUSPMAP", 0)):
        database.write(key, value)
    return b


def xp_on(b, primary, approach=0, ident=None):
    """X-Plane's plugin reports its active entries, and its GPS ident over RREF."""
    b.xf.handle({"type": "active", "dest": [primary, -1, approach, -1],
                 "count": [len(b.sim.entries), 0, len(b.sim.approach), 0]})
    if ident is not None:
        for i, c in enumerate(ident.ljust(crossfill.IDENT_LEN, "\0")):
            assert b.xf.rref_feed(crossfill.IDENT_RREF_BASE + i, ord(c))


def flying(database, slot, lat=None, lon=None, crs=None):
    database.write("FPLACTLEG", slot)
    if lat is not None:
        database.write("LAT", lat)
        database.write("LONG", lon)
    if crs is not None:
        database.write("EXTCRS", round(crs % 360.0, 2))


def fplcmd(database):
    return database.read("FPLCMD")[0]


def early_switch(database, gpssrc):
    """XPB-001: X-Plane sequences about 6 s before our engine."""
    b = follow_bridge(database, gpssrc)
    flying(database, 2)
    xp_on(b, 1)
    b.heartbeat(5)
    xp_on(b, 2)
    b.heartbeat(6)
    flying(database, 3)
    b.heartbeat(40)
    assert fplcmd(database) == ""
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("XP SENT 4", False)


def test_an_early_switch_forces_nothing_with_x_plane_on_the_hsi(database):
    early_switch(database, 1)


def test_an_early_switch_says_nothing_with_our_engine_on_the_hsi(database):
    early_switch(database, 0)


def test_our_engine_follows_a_sequence_it_did_not_make(database):
    b = follow_bridge(database, 1)
    flying(database, 2)
    xp_on(b, 1)
    b.heartbeat(5)
    xp_on(b, 2)
    b.heartbeat(19)
    assert fplcmd(database) == ""
    b.heartbeat(2)
    assert fplcmd(database) == "1 ACT 3"
    database.write("FPLCMDACK", 1)
    flying(database, 3)
    b.heartbeat(1)
    assert b.bus("XFMSG") == ("XP LEG SET GVO", False)
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    b.heartbeat(40)
    assert fplcmd(database) == "1 ACT 3"


def test_with_our_engine_on_the_hsi_a_different_leg_is_said_not_written(database):
    b = follow_bridge(database, 0)
    flying(database, 2)
    xp_on(b, 1)
    b.heartbeat(5)
    xp_on(b, 2)
    b.heartbeat(19)
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    b.heartbeat(2)
    assert b.bus("XFMSG") == ("XP LEG DIFFERS", False)
    assert b.bus("XFSTAT") == (crossfill.PARTIAL, False)
    b.heartbeat(60)
    assert fplcmd(database) == ""
    # The pilot puts the two on one leg again.
    flying(database, 3)
    b.heartbeat(1)
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    # Our engine with no leg active has nothing to differ from.
    flying(database, 0)
    b.heartbeat(40)
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


def test_a_pilot_activate_leg_or_direct_to_on_x_plane_is_followed_at_once(database):
    b = follow_bridge(database, 1)
    ksba, rzs, gvo, ksmx = (PLACES[n][1:3] for n in ("KSBA", "RZS", "GVO", "KSMX"))
    flying(database, 2, *rzs)
    xp_on(b, 1)
    b.heartbeat(5)
    # Activate Leg GVO -> KSMX on the sim's G1000: X-Plane's course is the leg.
    flying(database, 2, lat=34.45, lon=-119.80, crs=geo.bearing_deg(*gvo, *ksmx))
    xp_on(b, 3)
    b.heartbeat(1)
    assert fplcmd(database) == ""
    b.heartbeat(2)
    assert fplcmd(database) == "1 ACT 4"
    database.write("FPLCMDACK", 1)
    flying(database, 4)
    b.heartbeat(1)
    assert b.bus("XFMSG") == ("XP LEG SET KSMX", False)
    # Direct-To RZS from well off the KSBA -> RZS leg: the bearing from here.
    here = (34.70, -120.00)
    flying(database, 4, *here, crs=geo.bearing_deg(*here, *rzs))
    assert crossfill._adiff(geo.bearing_deg(*here, *rzs), geo.bearing_deg(*ksba, *rzs)) > 30
    xp_on(b, 1)
    b.heartbeat(3)
    assert fplcmd(database) == "2 DTO 2"


def test_a_refused_follow_is_said_and_not_repeated(database):
    b = follow_bridge(database, 1)
    flying(database, 2)
    xp_on(b, 1)
    b.heartbeat(5)
    xp_on(b, 2)
    b.heartbeat(21)
    assert fplcmd(database) == "1 ACT 3"
    database.write("FPLCMDACK", -1)
    b.heartbeat(1)
    assert b.bus("XFMSG") == ("XP LEG REFUSED", False)
    assert b.bus("XFSTAT") == (crossfill.PARTIAL, False)
    b.heartbeat(60)
    assert fplcmd(database) == "1 ACT 3"


def test_a_pilot_susp_on_our_engine_is_not_overridden(database):
    b = follow_bridge(database, 1)
    flying(database, 2)
    database.write("FPLSTATE", 3)
    xp_on(b, 1)
    b.heartbeat(5)
    xp_on(b, 2)
    b.heartbeat(60)
    assert fplcmd(database) == ""


# T1's bus slots: FPLACTLEG counts every one, legs with no fix included.
T1_SLOTS_DOC = ("1 KSBA, 2 and 3 the SID's legs with no fix, 4 FLOUT, 5 RZS4, 6 RZS (the SID's), "
                "7 RZS (V12's), 8 GVO (V12's), 9 GVO (the approach's), 10 NIRLE to 15 RW30, 16 HANNU, "
                "17 and 18 WINCH, 19 KSMX")


def t1_slots_hold(database):
    """The points of T1 as loaded_plan gives them, each with its bus slots."""
    pts = fpl.loaded_plan(database.read)[0].points
    got = {p.ident: [s for s, _kind in p.slots] for p in pts}
    assert got["RZS"] == [6, 7] and got["GVO"] == [8, 9]
    assert got["RW30"] == [15] and got["HANNU"] == [16] and got["WINCH"] == [17, 18]
    assert got["KSMX"] == [19]


def test_approach_activation_and_the_missed_follow_x_plane(database):
    """On the bench (session aa4fbfe63134) X-Plane's primary plan stayed on
    the destination airport through the approach, and only its GPS ident
    showed the approach plan active.  FPLACTLEG counts every slot, legs with
    no fix included (T1_SLOTS_DOC): RZS en route is 7, GVO 8 en route and 9
    opening the approach, RW30 15, HANNU 16."""
    b = follow_bridge(database, 1, route=T1, places=PROC_PLACES)
    t1_slots_hold(database)
    here = (34.60, -120.00)
    gvo = PROC_PLACES["GVO"][1:3]
    flying(database, 7, *here, crs=geo.bearing_deg(*here, *gvo))
    xp_on(b, 6, ident="RZS")
    b.heartbeat(5)
    assert fplcmd(database) == ""
    # X-Plane on its destination airport, its approach plan not active: it
    # flies to KSMX, which our engine holds after the approach.  Not followed.
    xp_on(b, 9, approach=0, ident="KSMX")
    assert b.xf.follow.xp_slot() is None
    b.heartbeat(1)
    assert fplcmd(database) == ""
    # The pilot (here the driver) activates the approach: direct to its first
    # entry, GVO, with the primary plan still on KSMX.  Our engine goes direct
    # to the approach's own GVO, slot 9, not the en route one, slot 8.
    xp_on(b, 9, approach=0, ident="GVO")
    assert b.xf.follow.xp_slot() == 5
    b.heartbeat(3)
    assert fplcmd(database) == "1 DTO 9"
    database.write("FPLCMDACK", 1)
    flying(database, 9)
    b.heartbeat(1)
    assert b.bus("XFMSG") == ("XP LEG SET GVO", False)
    # At the MAP our engine suspends; X-Plane goes on to HANNU: RESUME, at once.
    xp_on(b, 9, approach=6, ident="RW30")
    flying(database, 15)
    database.write("FPLSTATE", 3)
    database.write("FPLSUSPMAP", 1)
    b.heartbeat(5)
    assert fplcmd(database) == "1 DTO 9"
    xp_on(b, 9, approach=7, ident="HANNU")
    b.heartbeat(1)
    assert fplcmd(database) == "2 RESUME"


def test_x_planes_gps_ident_rides_the_plugins_own_rref(database):
    b = follow_bridge(database, 0)
    wrapped = adapter.OwnThread(b.xf)
    subs = wrapped.subscriptions()
    assert subs[0] == (crossfill.IDENT_RREF_BASE, "sim/cockpit2/radios/indicators/gps_nav_id[0]")
    assert len(subs) == crossfill.IDENT_LEN
    assert wrapped.feed(crossfill.IDENT_RREF_BASE + 1, ord("V")) is True
    assert wrapped.feed(1000, 1.0) is False


def test_x_plane_flying_to_its_airport_before_the_approach_is_not_followed(database):
    """X-Plane keeps the approach in a plan of its own: past its last en
    route fix, with the approach not active, it flies to the airport, which
    our engine holds after the approach.  Our engine keeps its own leg."""
    b = follow_bridge(database, 1, route=T1, places=PROC_PLACES)
    flying(database, 8)
    xp_on(b, 8, ident="GVO")
    b.heartbeat(5)
    xp_on(b, 9, approach=0, ident="KSMX")
    b.heartbeat(19)
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    b.heartbeat(2)
    assert b.bus("XFMSG") == ("XP LEG OFF PLAN", False)
    assert b.bus("XFSTAT") == (crossfill.PARTIAL, False)
    b.heartbeat(30)
    assert fplcmd(database) == ""


def test_a_plan_held_in_flight_reads_in_step_once_x_plane_has_it(database):
    """The plan held in flight is loaded in the sim by other means (the
    pilot, or the sim bench's driver): an edit, and the echo test passes."""
    b = Bridge(database)
    b.connect()
    airspeed(database, 110.0)
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.bus("XFMSG") == ("XP HELD IN FLIGHT", False)
    b.sim.entries = b.sim.load(SENT_TEXT)
    b.xf.handle(b.sim.body("plan", b.sim.gen + 1, reason="edit"))
    b.run()
    assert b.ops() == []
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert not b.xf.held


def test_our_engines_slots_count_legs_with_no_fix(database):
    """FPLACTLEG counts the slots of legs with no fix (a SID's CA, a
    missed approach's climb), which the plan's points leave out: our engine
    on HANNU, slot 16, is on X-Plane's HANNU (2026-12-16 rehearsal, where
    the two were taken to differ)."""
    b = follow_bridge(database, 0, route=T1, places=PROC_PLACES)
    t1_slots_hold(database)
    flying(database, 16)
    xp_on(b, 9, approach=7, ident="HANNU")
    b.heartbeat(30)
    assert b.bus("XFMSG") == ("XP SENT 4", False)
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    # Short of it, suspended at RW30: different, and said after the window.
    flying(database, 15)
    b.heartbeat(21)
    assert b.bus("XFMSG") == ("XP LEG DIFFERS", False)
