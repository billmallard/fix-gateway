#!/usr/bin/env python3
"""MISSHDG1 (fix-gateway#899, AER-9630): the KHKY ILS RWY 24 missed approach
flown in X-Plane, coupled from Fly the missed to the BZM hold with no leg
activated by hand, on the Beelink, by the bench's own gateway on the MISSHDG1
branch. GOMISS3's kit (AER-9472), with its approach table widened.

    python misshdg1_flight.py --mode k1 --out DIR --pyefis PYEFIS_TREE --fgw FGW_TREE

- ``k1``: KHKY ILS RWY 24, flown on the GPS (the LOC MDA taken as 1,600 ft for
  the flight). Its missed climbs on 241 to 1,700 ft, turns right heading 340,
  joins 094 to BZM and holds: the heading leg this branch flies.

GOMISS3's modes, kept:

Modes, GOMISS1's two "climb leg already behind" shapes, flown coupled:

- ``m1``: KTRI RNAV (GPS) RWY 9, LNAV MDA 2,120. Its missed is a CA 096 to
  2,000 ft (below the MDA, so it ends at Fly the missed), then a right turn
  direct BOYVA and the hold.
- ``t1``: KTRI RNAV (GPS) RWY 5, LNAV MDA 1,998. A CA 049 to 1,698 ft, then
  direct BUYBA, straight ahead, and the hold.

The presses are option 1's (pyEfis docs/going_missed_spike.md section 5), at
the MAP's suspend, at a pilot's pace: power, VS rate +700, VS, ALT SEL to the
missed's altitude, Fly the missed. LVL and NAV are not pressed: NAV was
engaged on final and is expected to stay on. Nothing recovers if it does
not; the run records what happened.

Two halves in one process, as GOMISS1's kit:

- The page (Qt main thread, offscreen): the FlightPlan widget on the live
  bus. It loads the approach through its own PROC page, goes Direct-To the
  FAF through its own Direct-To page, answers the course reversal question
  Cleared Straight In if it is asked, presses Fly the missed when the flight
  asks, and grabs a frame every 10 s and at each event.
- The flight (a thread): fix-gateway's attx1/attexit1 kit flies the SR22
  through the bench's guidance computer, commanded only as the panel commands
  it (APCMD, ALTSEL, VSSEL, HEADBUG over netfix); the throttle is the
  pilot's, written to X-Plane.

``legs.jsonl`` holds the engine's leg and the autopilot's modes at each
change from the start of the approach. It ends 60 s into the hold, or at the
limit.
"""
import argparse
import json
import math
import os
import queue
import sys
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

GRAB_S = 10.0
LIMIT_S = 1500.0       # the flight's own limit, inside the profile's max_s 1680
NAV = "GPS"
REACT_S = 2.0          # the decision to the first action
STEP_S = 3.0           # one action to the next, a pilot's pace
THR_APPROACH = 0.45
THR_GO = 1.0

APPROACHES = {
    # proc ident, transition, FAF, step-down fix (or None), MDA, the chart's
    # first climb altitude, the missed's top altitude, its hold fix
    "I24": dict(airport="KHKY", ident="I24", trans="BZM", faf="TAWBA", step=None, mda=1600, first=1700,
                top=4000, hold="BZM", rwy="RW24"),
    "R09": dict(airport="KTRI", ident="R09", trans="BOYVA", faf="CODAM", step=None, mda=2120, first=2000,
                top=4600, hold="BOYVA", rwy="RW09"),
    "R05": dict(airport="KTRI", ident="R05", trans="HOSEM", faf="AYABU", step=("YETPO", 2200), mda=2000, first=5200,
                top=5200, hold="BUYBA", rwy="RW05"),
}
MODE_APPROACH = {"k1": "I24", "m1": "R09", "t1": "R05"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=sorted(MODE_APPROACH), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pyefis", required=True)
    ap.add_argument("--fgw", required=True, help="fix-gateway tree with doc/evidence/attx1 and attexit1")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--netfix-port", type=int, default=3490)
    ap.add_argument("--data", default="/data/makerplane-data")
    ap.add_argument("--dry", action="store_true", help="no bus writes, no X-Plane: load the approach, grab once")
    a = ap.parse_args()
    apr = APPROACHES[MODE_APPROACH[a.mode]]
    out = os.path.abspath(a.out)
    shots = os.path.join(out, "shots")
    os.makedirs(shots, exist_ok=True)

    sys.path.insert(0, os.path.join(os.path.abspath(a.pyefis), "src"))
    for sub in ("doc/evidence/attx1", "doc/evidence/attexit1", "src"):
        sys.path.insert(1, os.path.join(os.path.abspath(a.fgw), sub))

    def mark(name, text=""):
        with open(os.path.join(out, name), "w") as f:
            f.write(text + "\n")

    def present(name):
        return os.path.exists(os.path.join(out, name))

    import pyavtools.fix as pfix                           # noqa: E402
    from PyQt6.QtCore import QTimer                        # noqa: E402
    from PyQt6.QtWidgets import QApplication               # noqa: E402

    def make_page(app):
        from pyefis import fix_watchdog
        fix_watchdog.use_spec_flag_order()
        pfix.initialize({"main": {"FixServer": "127.0.0.1", "FixPort": a.netfix_port}}, timeout=60)
        from pyefis.instruments import flight_plan
        w = flight_plan.FlightPlan(None)
        w.parent = SimpleNamespace(parent=SimpleNamespace(screenWidth=1920, screenHeight=1080,
                                                          screenDiagonalInches=21.5))
        w.procedures_db_path = os.path.join(a.data, "procedures/current/procedures.sqlite")
        w.navaid_db_path = os.path.join(a.data, "navaids/current/navaids.sqlite")
        w.nasr_db_path = os.path.join(a.data, "navdata/current/airports.sqlite")
        w.font_family = "B612"
        w.resize(649, 993)
        return w

    def pick(w):
        w._open_proc_page("approach")
        w._proc_set_airport(apr["airport"])
        procs = [pr for _lb, pr in w._proc_choices("proc") if pr.ident == apr["ident"]]
        if not procs:
            return "no %s at %s: %s" % (apr["ident"], apr["airport"], [lb for lb, _ in w._proc_choices("proc")])
        w._proc_pick("proc", procs[0])
        w._proc_pick("transition", apr["trans"])
        return None

    if a.dry:
        app = QApplication(sys.argv)
        w = make_page(app)
        why = pick(w)
        print("pick", why)
        segs, err = w._proc_preview()
        print("preview error", err)
        for seg in segs or []:
            print(seg.kind, seg.ident, [(x.id, x.pt, x.crs, x.alt, x.role) for x in seg.legs])
        w.grab().save(os.path.join(shots, "dry_proc_page.png"))
        sys.stdout.flush()
        os._exit(0 if segs else 1)

    # ---- the flight half ---------------------------------------------------------
    import attprobe                                        # noqa: E402
    import attx1_flight                                    # noqa: E402
    import attexit1_flight                                 # noqa: E402
    from attx1_flight import Abort, Flight                 # noqa: E402
    from fixgw import netfix                               # noqa: E402

    attx1_flight.KEYS = attx1_flight.KEYS + (
        "FPLSTATE", "FPLACTLEG", "FPLCRS", "FPLXTK", "FPLPHASE", "WPNAME", "WPDIS", "FPLMSG",
        "FPLSUSPMAP", "FPLSEQ", "FPLLDSEQ", "GPSSRC", "LAT", "LONG", "GS", "TRACK", "ALT", "ALTSEL",
        "VSSEL", "HEADBUG", "MAGVAR", "GPSTF", "FPLTURN", "APMSG")

    stop = threading.Event()
    fix = None
    for _ in range(90):
        try:
            fix = netfix.Client("127.0.0.1", a.netfix_port)
            fix.connect()
            break
        except Exception:
            fix = None
            time.sleep(1.0)
    if fix is None:
        mark("FAILED", "no netfix on 127.0.0.1:%d" % a.netfix_port)
        return 1
    sim = attprobe.Sim(a.xp, a.xp_port, os.path.join(out, "truth.jsonl"))
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()

    page_dto = threading.Event()      # the Direct-To to the FAF is active
    page_fail = []
    page_q = queue.Queue()            # (name, callable, done Event, result list) for the Qt thread
    t_go = [None]

    def actions_row(what, **kw):
        row = {"t": round(time.time(), 2), "since_decision_s": None, "action": what, **kw}
        if flight_state.get("t_decide") is not None:
            row["since_decision_s"] = round(time.time() - flight_state["t_decide"], 1)
        with open(os.path.join(out, "actions.jsonl"), "a") as f:
            f.write(json.dumps(row) + "\n")
        return row

    flight_state = {"t_decide": None}

    class Gomiss(attexit1_flight.Exit):
        reengaged = 0

        def preflight(self):
            Flight.preflight(self)
            if a.netfix_port != 3490:
                # A private gateway (MISSHDG1): no pyEfis HSI writes GPSSRC
                # there, and compute's GPS selects need it written.
                self.set("GPSSRC", 0)
                time.sleep(1.0)
            self.log("preflight: GPSSRC", self.bus.get("GPSSRC"), "FPLSTATE", self.bus.get("FPLSTATE"))

        def reengage(self, where):
            if self.reengaged >= 3:
                raise Abort("%s: the autopilot disconnected a fourth time: %s" % (where, self.state()))
            self.reengaged += 1
            self.record("disconnected", where=where, apmsg=self.bus.get("APMSG"), n=self.reengaged)
            time.sleep(2.0)
            self.press("LVL")
            if self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by LVL") is None:
                raise Abort("%s: LVL did not engage again: %s" % (where, self.state()))
            self.wait(lambda: abs(self.vs()) < 300 and abs(self.v().get("roll", 99)) < 5, 60.0, "level")
            self.press("ALT")
            self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
            if page_dto.is_set() and flight_state["t_decide"] is None:
                self.intercept()
                self.wait(lambda: self.bus.get("APLAT") == NAV, 240.0, "NAV captured")

        def intercept(self):
            """NOPT1's: HDG 30 deg toward the course, NAV armed at once."""
            self.tag("intercept")
            crs, xtk = self.fnum("FPLCRS"), self.fnum("FPLXTK")
            if crs is None or xtk is None:
                raise Abort("no FPLCRS/FPLXTK for the intercept")
            cut = 0.0 if abs(xtk) < 0.05 else (-30.0 if xtk > 0 else 30.0)
            bug = round((crs + cut) % 360.0)
            self.set("HEADBUG", bug)
            time.sleep(0.5)
            if self.bus.get("APLAT") not in ("HDG", NAV):
                self.press("HDG")
                self.wait(lambda: self.bus.get("APLAT") == "HDG", 5.0, "HDG taken")
            if self.bus.get("APLAT") != NAV:
                self.press("NAV")
            armed = self.wait(lambda: self.bus.get("APLATARM") == NAV or self.bus.get("APLAT") == NAV,
                              5.0, "NAV armed")
            self.record("intercept", course=crs, xtk_nm=xtk, bug=bug, armed_after_s=armed)

        def flying(self, where):
            if self.bus.get("APENG") != "True":
                self.reengage(where)

        def wp(self):
            return str(self.bus.get("WPNAME") or "")

        def idle(self, secs, where):
            end = time.time() + secs
            while time.time() < end:
                self.v()
                self.flying(where)
                time.sleep(0.2)

        def page(self, name, fn, limit=10.0):
            done, res = threading.Event(), []
            page_q.put((name, fn, done, res))
            if not done.wait(limit):
                raise Abort("the page did not do %s" % name)
            return res[0] if res else None

        def act(self, what, fn, **kw):
            """One pilot action, timed, then the pilot's pace."""
            fn()
            row = actions_row(what, **kw, state=self.state(),
                              alt=round(self.v().get("alt", 0)), vs=round(self.vs()))
            self.log("ACTION", json.dumps(row))
            self.idle(STEP_S, what)

        def descend(self, rate):
            """VS at `rate`. A VS press while in VS re-syncs VS to the
            current rate (m1: the descent went back to -100), so in VS only
            the rate is set."""
            self.set("VSSEL", rate)
            time.sleep(0.5)
            if self.bus.get("APVERT") != "VS":
                self.press("VS")

        # ---- the approach ------------------------------------------------------
        def approach(self):
            self.tag("approach")
            threading.Thread(target=self.record_legs, daemon=True).start()
            t0 = time.time()
            descending = None
            while time.time() - t0 < LIMIT_S:
                self.v()
                self.flying("approach")
                wp = self.wp()
                if descending is None and wp in (apr["rwy"], (apr["step"] or ("",))[0]):
                    # past the FAF: approach power, down to the step-down or the MDA
                    tgt = apr["step"][1] if apr["step"] and wp == apr["step"][0] else apr["mda"]
                    attexit1_flight.THROTTLE = THR_APPROACH
                    self.set("ALTSEL", tgt)
                    time.sleep(0.5)
                    self.descend(-700)
                    descending = tgt
                    self.record("descent", to_ft=tgt, wp=wp)
                if apr["step"] and descending == apr["step"][1] and wp == apr["rwy"]:
                    self.wait(lambda: self.bus.get("APVERT") == "ALT", 120.0, "level at the step-down")
                    self.set("ALTSEL", apr["mda"])
                    time.sleep(0.5)
                    self.descend(-500)
                    descending = apr["mda"]
                    self.record("descent", to_ft=apr["mda"], wp=wp)
                if str(self.bus.get("FPLSUSPMAP")) in ("1", "1.0", "True"):
                    return "the MAP's suspend"
                time.sleep(0.2)
            raise Abort("no decision point within the limit: %s" % self.state())

        # ---- the missed, NAV kept on -----------------------------------------------
        def record_legs(self):
            """The engine's leg and the autopilot's modes at each change,
            from the approach to the end of the flight."""
            last = None
            while not self.stop.is_set():
                v = self.sim.get() or {}      # never Abort here: the flight thread judges the sim
                key = (self.bus.get("FPLACTLEG"), self.bus.get("FPLPHASE"), self.wp(), self.bus.get("FPLSTATE"),
                       self.bus.get("FPLSUSPMAP"), self.bus.get("APLAT"), self.bus.get("APLATARM"),
                       self.bus.get("APVERT"), self.bus.get("APMSG"))
                if key != last:
                    row = {"t": round(time.time(), 1), "leg": key[0], "phase": key[1], "wp": key[2],
                           "state": key[3], "suspmap": key[4], "lat": key[5], "latarm": key[6], "vert": key[7],
                           "msg": key[8], "fplmsg": self.bus.get("FPLMSG"), "wpdis": self.fnum("WPDIS"),
                           "alt": round(v.get("alt", 0)), "hdg": round(v.get("hdg_mag", 0)),
                           "roll": round(v.get("roll", 0), 1)}
                    with open(os.path.join(out, "legs.jsonl"), "a") as f:
                        f.write(json.dumps(row) + "\n")
                    self.log("engine", json.dumps(row))
                    last = key
                time.sleep(0.2)

        def missed(self, why):
            self.tag("decision")
            self.record("decision", why=why, wp=self.wp(), wpdis=self.fnum("WPDIS"),
                        lat=self.bus.get("APLAT"), msg=self.bus.get("APMSG"))
            flight_state["t_decide"] = time.time()
            actions_row("decision", why=why, state=self.state(), alt=round(self.v().get("alt", 0)))
            self.page("grab", lambda w: grab(w, "decision"))
            self.idle(REACT_S, "decision")
            self.tag("go-around")

            def power():
                attexit1_flight.THROTTLE = THR_GO
            self.act("power: throttle full", power)
            self.act("VS rate +700", lambda: self.set("VSSEL", 700))
            self.act("VS", lambda: self.press("VS"))
            self.act("ALT SEL %d (the missed's altitude)" % apr["top"], lambda: self.set("ALTSEL", apr["top"]))
            self.act("Fly the missed", lambda: self.page(
                "Fly the missed", lambda w: (grab(w, "before_fly_missed"), w._menu_suspend_resume())))
            self.page("grab", lambda w: grab(w, "after_presses"))
            self.watch_missed()

        def watch_missed(self):
            """Fly on until 60 s into the hold. Nothing is pressed: NAV is
            not pressed again, whatever it does."""
            self.tag("missed")
            t0, hold_at = time.time(), None
            while time.time() - t0 < LIMIT_S:
                v = self.v()
                self.flying("missed")
                if self.bus.get("FPLPHASE") == "HOLD" and hold_at is None:
                    hold_at = time.time()
                    actions_row("in the hold", state=self.state(), alt=round(v.get("alt", 0)))
                    self.page("grab", lambda w: grab(w, "hold"))
                if hold_at is not None and time.time() - hold_at > 60:
                    break
                time.sleep(0.2)
            self.record("missed", hold=hold_at is not None, lat=self.bus.get("APLAT"))

        def run(self):
            try:
                self.preflight()
                try:
                    self.lvl()
                except Abort:
                    pass
                self.flying("lvl")
                self.tag("alt")
                if self.bus.get("APVERT") != "ALT":
                    # A second ALT press in ALT re-syncs to VS at the current
                    # rate (m1 descended at -100 from here).
                    self.press("ALT")
                self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
                t0 = time.time()
                while not page_dto.is_set():
                    self.v()
                    self.flying("alt")
                    if page_fail or time.time() - t0 > 240:
                        raise Abort("the page did not go Direct-To the FAF: %s" % (page_fail or "timeout"))
                    time.sleep(0.2)
                self.idle(20.0, "alt")
                if self.bus.get("APLAT") != NAV:
                    self.intercept()
                took = self.wait(lambda: self.bus.get("APLAT") == NAV and self.bus.get("APENG") == "True",
                                 420.0, "NAV captured")
                self.flying("nav")
                if took is None:
                    raise Abort("NAV did not capture: %s" % self.state())
                self.record("nav", captured_after_s=took, xtk=self.bus.get("FPLXTK"))
                why = self.approach()
                self.missed(why)
                self.disconnect("disc", "DISC")
                self.record("end", result="FINISHED")
            except Abort as e:
                self.record("abort", result="ABORTED", why=str(e))
            except Exception as e:
                self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
            finally:
                try:
                    if self.bus.get("APENG") == "True":
                        self.press("DISC")
                except Exception:
                    pass

    flight = Gomiss(sim, fix, out)
    threading.Thread(target=flight.poll_bus, daemon=True).start()

    # ---- the page half -------------------------------------------------------------
    app = QApplication(sys.argv)
    w = make_page(app)
    st = {"step": "wait_go", "t": time.time(), "last_grab": 0.0}

    def grab(widget, name):
        path = os.path.join(shots, "%s_%s.png" % (time.strftime("%H%M%S", time.gmtime()), name))
        widget.grab().save(path)
        return os.path.basename(path)

    def ev(name, **kw):
        row = {"t": round(time.time(), 1), "event": name, **kw}
        with open(os.path.join(out, "page.jsonl"), "a") as f:
            f.write(json.dumps(row) + "\n")
        flight.log("page", json.dumps(row))

    def fail(why):
        page_fail.append(why)
        ev("fail", why=why, shot=grab(w, "fail"))

    quit_now = threading.Event()

    def tick():
        if quit_now.is_set():
            app.quit()
            return
        try:
            while True:
                try:
                    name, fn, done, res = page_q.get_nowait()
                except queue.Empty:
                    break
                try:
                    r = fn(w)
                    res.append(r)
                    ev("page action", action=name, result=repr(r)[:200])
                finally:
                    done.set()
            step, now = st["step"], time.time()
            if now - st["last_grab"] >= GRAB_S and step not in ("wait_go",):
                st["last_grab"] = now
                grab(w, "t")
            if step == "wait_go":
                if present("GO"):
                    st.update(step="load", t=now)
            elif step == "load":
                if not w._bridge.available:
                    if now - st["t"] > 60:
                        fail("the flight plan keys are not on the bus")
                    return
                from pyefis.flightplan import model as fp_model
                w._plan = fp_model.FlightPlan(name=apr["airport"])
                why = pick(w)
                if why:
                    fail(why)
                    return
                w._proc_load()
                ev("approach loaded", slots=[(x.id, x.pt, x.alt) for x in w._plan.waypoints],
                   message=w._message, shot=grab(w, "loaded"))
                st.update(step="dto", t=now)
            elif step == "dto":
                seq, ld = pfix.db.get_item("FPLSEQ").value, pfix.db.get_item("FPLLDSEQ").value
                if w._plan.waypoints and seq is not None and seq == ld and now - st["t"] > 2:
                    ids = [x.id for x in w._plan.waypoints]
                    if apr["faf"] not in ids:
                        fail("no %s in the plan: %s" % (apr["faf"], ids))
                        return
                    w._open_dto_page()
                    w._select_dto_tab("FPL")
                    # The FAF's own slot: a transition can name the fix more
                    # than once (KHKY via BZM: TAWBA TF, PI, then the FAF's CF).
                    faf_at = [i for i, x in enumerate(w._plan.waypoints)
                              if x.id == apr["faf"] and getattr(x, "role", "") == "faf"]
                    w._dto_select_fpl(faf_at[0] if faf_at else ids.index(apr["faf"]))
                    grab(w, "dto_page")
                    w._dto_activate()
                    ev("direct-to the FAF sent", faf=apr["faf"])
                    st.update(step="active", t=now)
                elif now - st["t"] > 60:
                    fail("the engine did not load the plan (FPLSEQ %s, FPLLDSEQ %s)" % (seq, ld))
            elif step == "active":
                if str(w._engine_value("WPNAME", "") or "") == apr["faf"]:
                    if w._course_reversal_prompt() is not None:
                        w._cleared_straight_in_active()
                        ev("course reversal answered: Cleared Straight In")
                    page_dto.set()
                    ev("direct-to active", shot=grab(w, "dto_active"))
                    st.update(step="flying", t=now)
                elif now - st["t"] > 60:
                    fail("the Direct-To did not go active: WPNAME %s" % w._engine_value("WPNAME"))
            if present("STOP"):
                page_fail.append("STOP")
        except Exception as e:
            page_fail.append("%s: %s" % (type(e).__name__, e))
            flight.log("page error", repr(e))

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(250)

    def fly():
        t0 = time.time()
        while time.time() - t0 < 600:
            if present("STOP"):
                mark("FAILED", "stopped before READY")
                quit_now.set()
                return
            v = sim.get()
            if v and sim.age() < 2.0 and "APCAPS" in flight.bus and "PATT" not in (flight.bus.get("ILCAPS") or ""):
                if time.time() - t0 > 60:
                    mark("FAILED", "the inner loop offers no attitude level (ILCAPS %r)" % flight.bus.get("ILCAPS"))
                    quit_now.set()
                    return
            elif v and sim.age() < 2.0 and flight.bus.get("FPLSTATE") is not None:
                mark("READY", json.dumps({"apcaps": flight.bus.get("APCAPS"), "ilcaps": flight.bus.get("ILCAPS"),
                                          "fplstate": flight.bus.get("FPLSTATE"), "gpssrc": flight.bus.get("GPSSRC"),
                                          "mode": a.mode}))
                break
            time.sleep(0.5)
        else:
            mark("FAILED", "no READY in 600 s")
            quit_now.set()
            return
        while not present("GO"):
            if present("STOP"):
                mark("FAILED", "stopped before GO")
                quit_now.set()
                return
            time.sleep(0.2)
        t_go[0] = time.time()
        end = time.time() + 60
        while time.time() < end:
            v = sim.get()
            if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
                break
            time.sleep(0.1)
        hand = threading.Event()
        thr = threading.Thread(target=attexit1_flight.hand_on_throttle, args=(sim, hand), daemon=True)
        thr.start()
        flight.log("GO", "mode", a.mode)
        try:
            flight.run()
        finally:
            flight.stop.set()
            hand.set()
            thr.join(3.0)
            time.sleep(2.0)
            stop.set()
            mark("DONE", json.dumps({"mode": a.mode, "page_fail": page_fail,
                                     "result": flight.results[-1] if flight.results else {}}))
            quit_now.set()

    threading.Thread(target=fly, daemon=True).start()
    app.exec()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
