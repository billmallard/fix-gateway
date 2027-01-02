#!/usr/bin/env python3
"""ILOOP4: the lateral steps flown by ArduPlane and then by our own core, in
one xplane-bench session, run from the Beelink.

Side A is ArduPlane SITL on the standing service's ``ours`` position: the
bench's own gateway (netfix 3490), its guidance computer sending ArduPlane
the lateral target at the target level, shaped by ROLLIN1's roll command.
Side B is our own core: a private gateway of this tree (``gateway.sh``,
netfix 3492) and the box (``fixgw.ilbox``) on ILOOP3's t3 gains, at the
attitude level, the guidance computer's turn-rate law on ``ILRCMD``. The
same steps on each side, commanded only as the panel commands them
(``APCMD``, ``HEADBUG``, ``ALTSEL``, the flight plan block and ``FPLCMD``):

1. ``engage``: the yoke held ``SETTLE_S`` (VSLIM1's settle), then let go and
   AP pressed in the same pass; ALT.
2. ``turn_right_60``, ``turn_left_90``, ``turn_right_90``: section 11's
   three turns, as ILOOP2 flew them, at the guidance computer's bank limit.
3. ``reversal``: the bug 90 deg right, and once banked to the limit, 60 deg
   left of the heading: the bank comes back through level at the roll rate
   (ROLLIN1's ``test_a_reversal_unwinds_through_level_with_no_jump``).
4. ``lvl_from_turn``: the bug 90 deg right, and once banked to the limit,
   LVL: the full roll rate (``test_lvl_keeps_the_inner_loops_full_rate``).
5. ``nav``: a four-fix plan written round the airplane, the leg ahead
   active, NAV pressed, flown through the 60 deg right fly-by turn at its
   second fix and on for ``NAV_AFTER_S``.
6. ALT ``ALT_END_S``; on side A, DISC, and the yoke held until side B's AP
   (the hand-over); on side B, DISC.

Truth is one RREF socket at 20 Hz (``attprobe.Sim``), each row tagged
``A:<step>`` or ``B:<step>``; each side's bus goes to its own ``fix.jsonl``
at 5 Hz. The throttle is held at ``THROTTLE`` for both sides unless the
pilot's axis reads 0.55 to 0.62 at GO.

    python iloop4_flight.py --out DIR --src TREE/src [--sides AB] [--no-service]

READY once side B offers AP with X-Plane's data fresh and (unless
``--no-service``) the standing service is in ``ours``; then it waits for
DIR/GO (the session released), flies, and writes DONE. DIR/STOP ends it.
Side A is offered AP only after the release (no altitude datum in the
paused hold, XPAPOFF1), so its offer is waited for after GO.
"""
import argparse
import collections
import json
import math
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "iloop2"))
sys.path.insert(0, os.path.join(HERE, "..", "attx1"))
import attprobe                                         # noqa: E402
import attx1_flight                                     # noqa: E402
import iloop2_flight                                    # noqa: E402
from attx1_flight import Abort                          # noqa: E402
from iloop2_flight import AXIS_OK, connect, hand_on_throttle  # noqa: E402

attx1_flight.KEYS = tuple(dict.fromkeys(attx1_flight.KEYS + (
    "ILPCMD", "ILRCMD", "ILPEFF", "ILAPITCH", "ILAROLL", "GS", "LAT", "LONG",
    "FPLACTLEG", "FPLMSG", "FPLSTATE", "FPLCRS", "FPLXTK", "FPLTURN", "FPLPHASE", "FPLSEQ",
    "FPLLDSEQ", "FPLCMDACK", "GPSSRC", "GPSCRS", "XTRACK")))

THROTTLE = 0.60             # both sides (0.75 took SITL's ALT into the overspeed guard in a turn, AER-9061)
iloop2_flight.THROTTLE = THROTTLE
PORTS = (("A", "ardupilot", 3490), ("B", "core", 3492))
SETTLE_S = 10.0
STEADY_S, STEADY_FPM = 2.0, 150.0   # the hand-over waits for the VS to hold within this
RAMP_S = 1.5                        # the hand ramps out over this once the box has the servos
HANDOVER_MAX_S = 45.0
OV_JOY = "sim/operation/override/override_joystick"
YOKE_P = "sim/joystick/yoke_pitch_ratio"
YOKE_R = "sim/joystick/yoke_roll_ratio"
G = 9.80665
KT = 0.514444
NM_DEG = 1.0 / 60.0
ALT_END_S = 20.0
NAV_AFTER_S = 60.0
NAV_LIMIT_S = 300.0
# The plan flown by NAV: from BEHIND_NM behind the airplane to AHEAD_NM ahead
# on its track, then LEG_NM on at TURN_DEG right, twice.
BEHIND_NM, AHEAD_NM, LEG_NM, TURN_DEG = 2.0, 5.0, 6.0, 60.0


def bank_limit(tas_kt):
    """The guidance computer's: the lesser of 25 deg and standard rate."""
    return min(25.0, math.degrees(math.atan(tas_kt * KT * math.radians(3.0) / G)))


def moved(lat, lon, brg_deg, nm):
    """A point ``nm`` from (lat, lon) on the true bearing, flat earth: the
    plan's fixes are a few miles apart."""
    b = math.radians(brg_deg)
    dlat = nm * NM_DEG * math.cos(b)
    dlon = nm * NM_DEG * math.sin(b) / math.cos(math.radians(lat))
    return lat + dlat, lon + dlon


class Side(iloop2_flight.Side):
    """One side's steps. ``hand``, for side A: it holds the yoke after its
    DISC until side B has pressed AP."""

    def __init__(self, sim, fix, outdir, name, private):
        super().__init__(sim, fix, outdir, name)
        self.private = private      # a private gateway
        self.gpssrc_before = None

    # ---- helpers -----------------------------------------------------------
    def num(self, key):
        try:
            return float(self.bus.get(key))
        except (TypeError, ValueError):
            return None

    def yoke(self, seconds, until=None, pitch_to=None):
        """The hand on the yoke: pitch to ``pitch_to`` (the pitch now if None)
        and wings level by a P-D loop (VSLIM1's settle), for ``seconds`` or
        until ``until()``. It lets go as it returns."""
        s = self.sim
        v = self.v()
        target = v.get("pitch", 0.0) if pitch_to is None else pitch_to
        prev, t_prev = None, None
        end = time.time() + seconds
        try:
            while time.time() < end and not (until and until()):
                v = self.v()
                now = time.time()
                p, r = v.get("pitch", 0.0), v.get("roll", 0.0)
                if prev is None:
                    q = pr = 0.0
                else:
                    dt = max(now - t_prev, 1e-3)
                    q, pr = (p - prev[0]) / dt, (r - prev[1]) / dt
                prev, t_prev = (p, r), now
                s.dref(OV_JOY, 1)
                s.dref(YOKE_P, max(-0.5, min(0.5, -0.03 * (p - target) - 0.03 * q)))
                s.dref(YOKE_R, max(-0.3, min(0.3, -0.015 * r - 0.01 * pr)))
                time.sleep(0.05)
        finally:
            for _ in range(3):
                s.dref(YOKE_P, 0.0)
                s.dref(YOKE_R, 0.0)
                s.dref(OV_JOY, 0)
        return target

    def handover(self, pitch_to, yoke0, ready, taken, settle_s=SETTLE_S):
        """The no-gap hand-over to the box (l2: a 2 s gap between letting go
        and the servo entry dropped the nose to -6.7 deg, and the core let
        go "Air data lost" in the transient). The yoke starts where the last
        controller left it (``yoke0``) and holds ``pitch_to`` by a P-I-D loop,
        so a standing force does not droop it. After ``settle_s``, once the
        vertical speed has been steady for ``STEADY_S`` and ``ready()`` holds,
        AP is pressed while the hand still holds; once ``taken()`` (the
        box's servo entry on), the yoke is ramped out over ``RAMP_S``.
        Returns (pressed_after_s, taken_after_s)."""
        s = self.sim
        t0 = time.time()
        trim_p, prev, t_prev = float(yoke0), None, None
        vs_hist = collections.deque()
        pressed = got = None
        ramp_at = None
        try:
            while True:
                v = self.v()
                now = time.time()
                p, r = v.get("pitch", 0.0), v.get("roll", 0.0)
                dt = 0.0 if prev is None else max(now - t_prev, 1e-3)
                q, pr = (0.0, 0.0) if prev is None else ((p - prev[0]) / dt, (r - prev[1]) / dt)
                prev, t_prev = (p, r), now
                err = p - pitch_to
                if ramp_at is None:
                    trim_p = max(-0.4, min(0.4, trim_p - 0.01 * err * dt))
                scale = 1.0 if ramp_at is None else max(0.0, 1.0 - (now - ramp_at) / RAMP_S)
                s.dref(OV_JOY, 1)
                s.dref(YOKE_P, scale * max(-0.5, min(0.5, trim_p - 0.03 * err - 0.03 * q)))
                s.dref(YOKE_R, scale * max(-0.3, min(0.3, -0.015 * r - 0.01 * pr)))
                vs_hist.append((now, self.vs(v)))
                while vs_hist[0][0] < now - STEADY_S:
                    vs_hist.popleft()
                steady = (now - t0 >= settle_s and vs_hist[-1][0] - vs_hist[0][0] >= STEADY_S - 0.2
                          and max(x for _t, x in vs_hist) - min(x for _t, x in vs_hist) < STEADY_FPM)
                if pressed is None and steady and ready():
                    self.press("AP")
                    pressed = round(now - t0, 1)
                if pressed is not None and got is None and taken():
                    got = round(now - t0, 1)
                    ramp_at = now
                if ramp_at is not None and scale <= 0.0:
                    break
                if now - t0 > HANDOVER_MAX_S:
                    raise Abort("no hand-over in %.0f s (pressed %s, taken %s)" % (HANDOVER_MAX_S, pressed, got))
                time.sleep(0.05)
        finally:
            for _ in range(3):
                s.dref(YOKE_P, 0.0)
                s.dref(YOKE_R, 0.0)
                s.dref(OV_JOY, 0)
        return pressed, got

    def limit(self):
        tas = self.num("TAS")
        return bank_limit(tas if tas else 140.0)

    def to_the_limit(self, what, limit_s=20.0):
        lim = self.limit()
        return self.wait(lambda: abs(self.v().get("roll", 0.0)) >= lim - 1.0, limit_s, what)

    # ---- the steps ---------------------------------------------------------
    def engage_box(self, pitch_to, yoke0):
        """Side B: AP onto the box with no gap (``handover``)."""
        self.tag("engage")
        if self.wait(lambda: "AP" in (self.bus.get("APCAPS") or "").split(","), 90.0,
                     "AP offered") is None:
            raise Abort("AP never offered: %s" % self.state())
        pressed, got = self.handover(
            pitch_to, yoke0,
            ready=lambda: "AP" in (self.bus.get("APCAPS") or "").split(","),
            taken=lambda: self.v().get("ov_ap", 0) > 0.5 and self.bus.get("APENG") == "True")
        self.record("engage", pressed_after_s=pressed, taken_after_s=got, yoke_pitch=round(pitch_to, 1),
                    yoke0=round(yoke0, 3), apcaps=self.bus.get("APCAPS"), ilcaps=self.bus.get("ILCAPS"))
        if self.bus.get("APENG") != "True":
            raise Abort("AP did not stay engaged: %s" % self.state())
        self.hold(3.0)
        self.press("ALT")
        self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
        self.hold(10.0)

    def engage(self, pitch_to=None):
        """The yoke held, then let go and AP pressed in the same pass, once
        AP has been offered for 2 s without a break (SITLBENCH1's xp4). Side
        A's, at the air start: ArduPlane takes the clutch within a cycle."""
        self.tag("engage")
        if self.wait(lambda: "AP" in (self.bus.get("APCAPS") or "").split(","), 90.0,
                     "AP offered") is None:
            raise Abort("AP never offered: %s" % self.state())
        since = [None]

        def steady():
            if "AP" in (self.bus.get("APCAPS") or "").split(","):
                since[0] = since[0] or time.time()
            else:
                since[0] = None
            return since[0] is not None and time.time() - since[0] >= 2.0
        held_at = self.yoke(SETTLE_S, pitch_to=pitch_to)
        self.wait(steady, 10.0, "AP offered for 2 s")
        self.press("AP")
        took = self.wait(lambda: self.bus.get("APENG") == "True", 5.0, "engaged by AP")
        self.record("engage", engaged_after_s=took, yoke_pitch=round(held_at, 1),
                    apcaps=self.bus.get("APCAPS"), ilcaps=self.bus.get("ILCAPS"))
        if took is None:
            raise Abort("AP did not engage: %s" % self.state())
        self.hold(3.0)
        self.press("ALT")
        self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")
        self.hold(10.0)

    def reversal(self):
        self.tag("reversal")
        h0 = self.num("HEAD")
        self.set("HEADBUG", round((h0 + 90.0) % 360.0))
        time.sleep(0.5)
        if self.bus.get("APLAT") != "HDG":
            self.press("HDG")
        banked = self.to_the_limit("banked to the limit")
        self.hold(2.0)
        h1 = self.num("HEAD")
        bug = round((h1 - 60.0) % 360.0)
        self.tag("reversal_back", bug=bug)
        self.set("HEADBUG", bug)

        def there():
            h = self.num("HEAD")
            return h is not None and abs((h - bug + 180) % 360 - 180) < 2.0 \
                and abs(self.v().get("roll", 99)) < 3.0
        on = self.wait(there, 100.0, "on the bug")
        self.hold(4.0)
        self.record("reversal", from_hdg=round(h0, 1), banked_after_s=banked, bug=bug, on_bug_after_s=on)

    def lvl_from_turn(self):
        self.tag("lvl_turn")
        h0 = self.num("HEAD")
        self.set("HEADBUG", round((h0 + 90.0) % 360.0))
        time.sleep(0.5)
        if self.bus.get("APLAT") != "HDG":
            self.press("HDG")
        banked = self.to_the_limit("banked to the limit")
        self.hold(2.0)
        self.tag("lvl_turn_lvl", bank_at_press=round(self.v().get("roll", 0.0), 1))
        self.press("LVL")
        level = self.wait(lambda: abs(self.v().get("roll", 99)) < 2.0, 20.0, "wings level")
        self.hold(8.0)
        self.record("lvl_turn", banked_after_s=banked, level_after_s=level, apvert=self.bus.get("APVERT"))
        if self.bus.get("APVERT") != "ALT":
            self.press("ALT")
            self.wait(lambda: self.bus.get("APVERT") == "ALT", 5.0, "ALT taken")

    def write_plan(self):
        """Four user fixes round the airplane, as the editor commits them:
        every slot and the segment table, FPLCOUNT, then FPLSEQ; then ACT on
        the leg ahead."""
        lat, lon, trk = self.num("LAT"), self.num("LONG"), self.num("TRACK")
        if None in (lat, lon, trk):
            raise Abort("no position for the plan: %s %s %s" % (lat, lon, trk))
        fixes = [moved(lat, lon, trk + 180.0, BEHIND_NM), moved(lat, lon, trk, AHEAD_NM)]
        fixes.append(moved(*fixes[1], trk + TURN_DEG, LEG_NM))
        fixes.append(moved(*fixes[2], trk + TURN_DEG, LEG_NM))
        ids = ["IL4%s%s" % (self.name, c) for c in "ABCD"]
        w = self.fix.writeValue
        for i, ((la, lo), ident) in enumerate(zip(fixes, ids), start=1):
            for k, v in (("ID", ident), ("LAT", round(la, 6)), ("LON", round(lo, 6)), ("TYPE", 5),
                         ("PT", "TF"), ("CRS", 0.0), ("DST", 0.0), ("ALT", ""), ("SPD", 0), ("SGI", i),
                         ("FLAGS", 0), ("CTRLAT", 0.0), ("CTRLON", 0.0), ("TURN", "")):
                w("FPL%d%s" % (i, k), v)
            for k, v in (("KIND", 0), ("ID", ""), ("ENT", ident), ("EXT", ident), ("FIRST", i),
                         ("LAST", i), ("PID", ""), ("TRN", ""), ("RWY", "")):
                w("FPLS%d%s" % (i, k), v)
        w("FPLSEGCNT", len(fixes))
        w("FPLCOUNT", len(fixes))
        w("FPLNAME", "ILOOP4 %s" % self.name)
        w("FPLAPRTYPE", "")
        w("FPLDBCYC", "")
        seq = int(self.num("FPLSEQ") or 0) + 1
        w("FPLSEQ", seq)
        if self.wait(lambda: int(self.num("FPLLDSEQ") or -1) == seq, 10.0, "plan loaded") is None:
            raise Abort("the plan was not loaded: FPLMSG %r" % self.bus.get("FPLMSG"))
        w("FPLCMD", "%d ACT 2" % (int(time.time()) % 100000))
        if self.wait(lambda: int(self.num("FPLACTLEG") or 0) == 2, 10.0, "leg 2 active") is None:
            raise Abort("ACT 2 not taken: FPLMSG %r" % self.bus.get("FPLMSG"))
        return {"fixes": [[round(a, 6), round(b, 6)] for a, b in fixes], "ids": ids, "seq": seq,
                "track": round(trk, 1)}

    def nav(self):
        self.tag("nav")
        plan = self.write_plan()
        # The internal plan as the GPS source. A private gateway has no
        # state_persist, and its select never routes until GPSSRC is written
        # (CALEG1); the bench's persisted value is put back after the flight.
        self.gpssrc_before = self.bus.get("GPSSRC")
        self.set("GPSSRC", 0)
        self.hold(2.0)
        self.press("NAV")
        took = self.wait(lambda: self.bus.get("APLAT") in ("NAV", "GPS"), 20.0, "NAV engaged")
        if took is None:
            self.record("nav", plan=plan, result="NOT_ENGAGED", apmsg=self.bus.get("APMSG"),
                        aplatarm=self.bus.get("APLATARM"))
            raise Abort("NAV did not engage: %s" % self.state())
        self.tag("nav_leg2")
        seq = self.wait(lambda: int(self.num("FPLACTLEG") or 0) == 3, NAV_LIMIT_S, "sequenced to leg 3")
        self.tag("nav_leg3")
        self.hold(NAV_AFTER_S)
        self.record("nav", plan=plan, engaged_after_s=took, sequenced_after_s=seq,
                    aplat=self.bus.get("APLAT"), apmsg=self.bus.get("APMSG"))

    def disconnect(self, step, verb):
        """Side A: ArduPlane lets go through the clutch (override_joystick 0
        from the relay); side B, the box lets go of the servo entry."""
        if self.name == "B":
            return super().disconnect(step, verb)
        self.tag(step)
        self.press(verb)
        off = self.wait(lambda: self.bus.get("APENG") == "False", 5.0, "disengaged")
        # Not waiting for the clutch: side B's hand starts at once, and its
        # 20 Hz override_joystick writes outlast the relay's one release
        # write (l2: the nose fell fastest in the clutch's 0.5 s).
        self.record(step, verb=verb, disengaged_after_s=off)

    def steps(self, short=False):
        if short:
            self.hdg("turn_right_60", +60)
            return
        self.hdg("turn_right_60", +60)
        self.hdg("turn_left_90", -90)
        self.hdg("turn_right_90", +90)
        self.reversal()
        self.lvl_from_turn()
        self.nav()
        self.alt_hold(ALT_END_S)

    def fly_side(self, short=False, pitch_to=None, yoke0=None):
        try:
            if self.name == "B":
                self.engage_box(-3.0 if pitch_to is None else pitch_to, yoke0 or 0.0)
            else:
                self.engage(pitch_to)
            self.steps(short)
            self.record("end", result="FINISHED")
            return True
        except Abort as e:
            self.record("abort", result="ABORTED", why=str(e))
        except Exception as e:
            self.record("error", result="ERROR", error="%s: %s" % (type(e).__name__, e))
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--src", required=True, help="the fix-gateway tree's src")
    ap.add_argument("--sides", default="AB", help="AB, or B alone for a rehearsal")
    ap.add_argument("--base", default="~/sitlbench")
    ap.add_argument("--no-service", action="store_true", help="a rehearsal: no standing service")
    ap.add_argument("--short", action="store_true")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    base = os.path.expanduser(a.base)
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.abspath(a.src))
    from fixgw import netfix

    def mark(name, text=""):
        with open(os.path.join(out, name), "w") as f:
            f.write(text + "\n")

    def stopped():
        return os.path.exists(os.path.join(out, "STOP"))

    def status():
        try:
            return json.load(open(os.path.join(base, "status.json")))
        except (OSError, ValueError):
            return {}

    stop = threading.Event()
    sim = attprobe.Sim(a.xp, a.xp_port, os.path.join(out, "truth.jsonl"))
    threading.Thread(target=sim.run, args=(stop,), daemon=True).start()
    sides = {}
    for name, label, port in PORTS:
        if name not in a.sides:
            continue
        fix = connect(netfix, port)
        if fix is None:
            mark("FAILED", "no netfix for side %s on 127.0.0.1:%d" % (name, port))
            return 1
        sides[name] = Side(sim, fix, os.path.join(out, label), name, private=(name == "B"))
        threading.Thread(target=sides[name].poll_bus, daemon=True).start()
    A, B = sides.get("A"), sides.get("B")

    t0 = time.time()
    while time.time() - t0 < 600:
        if stopped():
            mark("FAILED", "stopped before READY")
            return 1
        v = sim.get()
        st = status()
        svc = a.no_service or A is None or st.get("position") == "ours"
        b_ok = B is None or ("AP" in (B.bus.get("APCAPS") or "").split(",")
                             and "RATT" in (B.bus.get("ILCAPS") or ""))
        if v and sim.age() < 2.0 and svc and b_ok:
            mark("READY", json.dumps({"service": st, "paused": v.get("paused"),
                                      **({"B": {"apcaps": B.bus.get("APCAPS"), "ilcaps": B.bus.get("ILCAPS")}}
                                         if B else {})}))
            break
        time.sleep(0.5)
    else:
        mark("FAILED", "no READY in 600 s: service %s, sides %s" % (
            status(), json.dumps({n: s.state() for n, s in sides.items()})))
        return 1
    while not os.path.exists(os.path.join(out, "GO")):
        if stopped():
            mark("FAILED", "stopped before GO")
            return 1
        time.sleep(0.2)
    end = time.time() + 60
    while time.time() < end:
        v = sim.get()
        if v and sim.age() < 1.0 and v.get("paused", 1) < 0.5 and "pitch" in v:
            break
        time.sleep(0.1)
    v = sim.get()
    thr0 = v.get("thr", 0.0)
    held = not AXIS_OK[0] <= thr0 <= AXIS_OK[1]
    hand = threading.Event()
    thr = threading.Thread(target=hand_on_throttle, args=(sim, hand), daemon=True)
    if held:
        thr.start()
    first = A or B
    first.log("GO", "throttle axis %.3f: %s; override_joystick %s" % (
        thr0, "held at %.3f" % THROTTLE if held else "the pilot's", v.get("ov_joy")))
    if v.get("ov_joy", 0) > 0.5:
        sim.dref(OV_JOY, 0)     # it can read 1 in the hold with the clutch out (XPAPOFF1)
    result = {"throttle_axis": round(thr0, 3), "held": held}
    pitch_at_handover = yoke_at_handover = None
    try:
        if A is not None and not stopped():
            if not a.no_service:
                ok = A.wait(lambda: status().get("bridge") == "open", 240.0, "the service's bridge open")
                result["bridge_open_after_s"] = ok
            result["A"] = A.fly_side(a.short, pitch_to=-3.0)
            if A.bus.get("APENG") == "True":
                v = A.v()
                pitch_at_handover, yoke_at_handover = v.get("pitch", 0.0), v.get("yoke_p", 0.0)
                A.disconnect("disc", "DISC")
        if B is not None and not stopped():
            result["B"] = B.fly_side(a.short, pitch_to=pitch_at_handover if A is not None else -3.0,
                                     yoke0=yoke_at_handover)
            if B.bus.get("APENG") == "True":
                B.disconnect("disc", "DISC")
    except Abort as e:
        result["abort"] = str(e)
        first.log("abort", e)
    except Exception as e:
        result["error"] = "%s: %s" % (type(e).__name__, e)
        first.log("error", result["error"])
    finally:
        for s in sides.values():
            try:
                if s.bus.get("APENG") == "True":
                    s.press("DISC")
            except Exception:
                pass
        if A is not None and A.gpssrc_before not in (None, "", "0"):
            try:
                A.set("GPSSRC", int(float(A.gpssrc_before)))
                result["gpssrc_put_back"] = A.gpssrc_before
            except Exception as e:
                result["gpssrc_put_back"] = "failed: %s" % e
        time.sleep(2.0)
        for s in sides.values():
            s.stop.set()
        hand.set()
        if held:
            thr.join(3.0)
            first.log("throttle handed back")
        time.sleep(1.0)
        stop.set()
        mark("DONE", json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
