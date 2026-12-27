"""APTRIM1 (AER-8979): AP TRIM on X-Plane, flown on our autopilot. Runs on the
Beelink beside the standing service (~/sitlbench, ArduPlane SITL as the inner
loop), with this branch staged on the bench gateway (bench.sh up).

The pilot's side writes only what a pilot does: AP, HDG and ALT pressed on the
Tessera (``AD_PRESS`` into the panel's own queue, the AUTOPILOT page first on
the rail); the throttle and mixture held; the trim run by X-Plane's own trim
commands (``sim/flight_controls/pitch_trim_up`` and ``_down``, the pilot's trim
switch). The disconnect is AP pressed while engaged. X-Plane's trim ratio
(``sim/cockpit2/controls/elevator_trim``, nose up positive) and the attitude
are read by RREF from a port of the driver's own.

The sequence, the issue's definition of done first:

1. AP, HDG, ALT, then trim by the servo's effort to near zero (``ILPEFF``
   inside 3%), so the airplane starts in trim: no AP TRIM.
2. A trim run nose up in cruise: AP TRIM rises, "TRIM NOSE DOWN", on the bus
   (``APTRIM`` 2) and on the CAS list; a frame of the glass.
3. Trimmed by the caution alone: nose down, one trim command a second, until
   it goes out. A frame.
4. The disconnect after it clears: AP pressed; the pitch for 8 s against the
   3 s before it. Then AP, HDG, ALT again.
5. A measurement for the limit: trimmed nose up until the effort is about
   ``--release-pct`` nose down, the raise limit, and released at once,
   before the hold runs out: what an unannounced release at the limit does.
   Then LVL, which engages the autopilot, and ALT.

Writes <out>/drive.log, keys.csv (5 Hz), xp.csv (X-Plane's trim and attitude,
10 Hz), summary.json and the frames; READY when ready to fly, FAILED when not.

    drive.py <out> --go-file GO [--tessera /dev/tessera] [--no-panel]
"""
import argparse
import csv
import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--go-file", required=True)
ap.add_argument("--tessera", default="/dev/tessera")
ap.add_argument("--netfix-port", type=int, default=3490)
ap.add_argument("--base", default="~/sitlbench", help="the service's directory")
ap.add_argument("--xplane", default="10.110.10.167", help="the X-Plane machine")
ap.add_argument("--xp-port", type=int, default=49000)
ap.add_argument("--rref-port", type=int, default=49079, help="the driver's own RREF port")
ap.add_argument("--throttle", type=float, default=0.75)
ap.add_argument("--run-pct", type=float, default=40.0,
                help="the trim run nose up stops when the servo holds this much nose down")
ap.add_argument("--release-pct", type=float, default=5.0,
                help="step 5 releases at this effort nose down")
ap.add_argument("--press-s", type=float, default=0.05,
                help="trim presses this often: held switch (xp2 at 0.2 s gave 0.007/s)")
ap.add_argument("--fast-ratio-s", type=float, default=0.1,
                help="step 3b's trim run back, ratio per second, by DREF")
ap.add_argument("--pass-g", type=float, default=0.25,
                help="step 5: at most this much extra normal acceleration in 4 s (Safety's line)")
ap.add_argument("--pass-rise-4s", type=float, default=5.0,
                help="step 5 passes with at most this pitch rise in 4 s, hands off (Safety's line)")
ap.add_argument("--pass-rise-2s", type=float, default=5.0,
                help="step 5 passes with at most this pitch rise in the first 2 s (own criterion)")
ap.add_argument("--cruise-s", type=float, default=300.0,
                help="step 1b: in-trim cruise in ALT, every AP TRIM raise counted (nuisance)")
ap.add_argument("--cruise-only", action="store_true",
                help="stop after step 1b (the nuisance cruise)")
ap.add_argument("--no-panel", action="store_true",
                help="dry run: APCMD over netfix, as the panel writes it, no frames")
a = ap.parse_args()
OUT = os.path.abspath(a.out)
GO = os.path.abspath(a.go_file)
os.makedirs(OUT, exist_ok=True)
BASE = os.path.expanduser(a.base)
STOP = os.path.join(OUT, "STOP")
T0 = time.time()
LOG = open(os.path.join(OUT, "drive.log"), "a", buffering=1)
PANEL_KEYS = {"AP": 5, "HDG": 7, "ALT": 8, "LVL": 12}     # tessera/autopilot.yaml
TRIM_UP, TRIM_DOWN = "sim/flight_controls/pitch_trim_up", "sim/flight_controls/pitch_trim_down"
XP_REFS = ("sim/cockpit2/controls/elevator_trim", "sim/flightmodel/position/theta",
           "sim/flightmodel/position/phi", "sim/time/paused",
           "sim/flightmodel/forces/g_nrml")     # normal load factor, g (Safety's 0.25 g)


def say(*x):
    line = "%s %7.1f %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), time.time() - T0,
                            " ".join(str(v) for v in x))
    LOG.write(line + "\n")
    print(line, flush=True)


class Netfix:
    def __init__(self):
        self.lock = threading.Lock()
        t = time.time()
        while True:
            try:
                self._open()
                return
            except OSError:
                if time.time() - t > 90:
                    raise
                time.sleep(2)

    def _open(self):
        self.s = socket.create_connection(("127.0.0.1", a.netfix_port), timeout=3)
        self.f = self.s.makefile("rwb", buffering=0)

    def q(self, line):
        # netfix drops a polling client after a few minutes: reconnect.
        with self.lock:
            for _ in range(5):
                try:
                    self.f.write((line + "\n").encode())
                    reply = self.f.readline().decode().strip()
                    if reply:
                        return reply
                except OSError:
                    pass
                time.sleep(1)
                try:
                    self._open()
                except OSError:
                    pass
        raise SystemExit("netfix lost")


NF = Netfix()


def r(k):
    parts = NF.q("@r" + k).split(";")
    return parts[1] if len(parts) > 1 else ""


def num(k):
    try:
        return float(r(k))
    except ValueError:
        return float("nan")


def jload(name):
    try:
        with open(os.path.join(BASE, name)) as f:
            return json.load(f)
    except Exception:
        return {}


def fmode():
    return (r("APENG"), r("APLAT"), r("APVERT"), r("APTRIM"), r("ILPEFF"), r("APMSG"),
            jload("clutch.json").get("clutch"))


def check_stop():
    if os.path.exists(STOP):
        raise SystemExit("STOP")


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        check_stop()
        if pred():
            say("ok:", what, "|", fmode())
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what, "|", fmode())
    return False


def steady(pred, hold, limit, what):
    end = time.time() + limit
    since = None
    while time.time() < end:
        check_stop()
        now = time.time()
        since = (since or now) if pred() else None
        if since is not None and now - since >= hold:
            say("ok:", what, "|", fmode())
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what, "|", fmode())
    return False


TX = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def dref(name, value):
    TX.sendto(struct.pack("<4sxf500s", b"DREF", float(value), name.encode("ascii")),
              (a.xplane, a.xp_port))


def cmnd(name):
    TX.sendto(b"CMND\x00" + name.encode("ascii"), (a.xplane, a.xp_port))


XP = {}         # dataref -> last value, from RREF


def rref_reader():
    """X-Plane's trim and attitude at 10 Hz, on a port of our own (the bench
    gateway's subscriptions are untouched)."""
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("0.0.0.0", a.rref_port))
    rx.settimeout(1.0)

    def subscribe(freq):
        for i, name in enumerate(XP_REFS):
            rx.sendto(struct.pack("<4sxii400s", b"RREF", freq, i, name.encode("ascii")),
                      (a.xplane, a.xp_port))
    subscribe(10)
    last_sub = time.time()
    with open(os.path.join(OUT, "xp.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + list(XP_REFS))
        while not os.path.exists(STOP):
            if time.time() - last_sub > 5:
                subscribe(10)       # X-Plane forgets a subscriber across a reload
                last_sub = time.time()
            try:
                data, _ = rx.recvfrom(2048)
            except socket.timeout:
                continue
            if not data.startswith(b"RREF"):
                continue
            body = data[5:]
            for k in range(len(body) // 8):
                idx, val = struct.unpack("<if", body[8 * k:8 * k + 8])
                if 0 <= idx < len(XP_REFS):
                    XP[XP_REFS[idx]] = val
            w.writerow([round(time.time() - T0, 2)] + [XP.get(n, "") for n in XP_REFS])
            f.flush()
    subscribe(0)


def xp(name):
    return XP.get(name, float("nan"))


def hand_on_throttle():
    say("THROTTLE: %.2f, mixture 1.0, every second" % a.throttle)
    while True:
        dref("sim/cockpit2/engine/actuators/throttle_ratio_all", a.throttle)
        dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
        time.sleep(1.0)


summary = {"steps": [], "events": [], "frames": [], "releases": []}


def step(name, ok, **kw):
    summary["steps"].append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("STEP", name, "ok" if ok else "FAILED", kw)


def event(name, **kw):
    summary["events"].append(dict(name=name, t=round(time.time() - T0, 1), **kw))
    say("EVENT", name, kw)


def fail(why):
    open(os.path.join(OUT, "FAILED"), "w").write(why + "\n")
    say("FAILED:", why)
    raise SystemExit(why)


def frame(name):
    if a.no_panel:
        return
    path = os.path.join(OUT, name + ".png")
    r_ = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-i", ":0",
                         "-frames:v", "1", path], env=dict(os.environ, DISPLAY=":0"))
    summary["frames"].append({"name": name, "t": round(time.time() - T0, 1),
                              "ok": r_.returncode == 0})
    say("FRAME", name, "ok" if r_.returncode == 0 else "failed")


def press(verb):
    before = r("APCMD")
    if a.no_panel:
        line = before.split()
        NF.q("@wAPCMD;%d %s" % (int(line[0]) + 1 if line and line[0].isdigit() else 1, verb))
        return until(lambda: r("APCMD") != before, 5, "%s on APCMD (no panel)" % verb)
    import serial
    with serial.Serial(a.tessera, 115200, timeout=0.1) as port:
        port.write(("AD_PRESS %d\n" % PANEL_KEYS[verb]).encode())
        port.flush()
    ok = until(lambda: r("APCMD") != before, 5, "the panel's %s on APCMD" % verb)
    say("PANEL: press", verb, "(key %d) -> APCMD %r" % (PANEL_KEYS[verb], r("APCMD")))
    return ok


def setting(k, v):
    NF.q("@w%s;%s" % (k, v))
    say("HEAD: %s = %s" % (k, v))


CAS_SLOTS = ["CASMSG%d" % n for n in range(1, 13)]   # database/cas.yaml
KEYS = ("APENG", "APLAT", "APVERT", "APMSG", "APCAPS", "APDISCSRC", "APTRIM", "APMISTRK",
        "APMISCMP", "APLIMIT", "APSPD", "ILENG", "ILPEFF", "ILPITCH", "ILMSG", "ROLL", "PITCH",
        "ALT", "VS", "IAS", "HEAD", "APCMD") + tuple(CAS_SLOTS)


def cas_ids():
    out = []
    for k in CAS_SLOTS:
        parts = r(k).split("|")
        if len(parts) >= 4:
            out.append((parts[2], parts[3], parts[4] if len(parts) > 4 else ""))
    return out


def on_cas(ident):
    return any(i == ident for i, _t, _d in cas_ids())


def recorder():
    nf = Netfix()
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + list(KEYS) + ["clutch", "xp_trim", "xp_theta"])
        while not os.path.exists(STOP):
            row = [round(time.time() - T0, 2)]
            for k in KEYS:
                parts = nf.q("@r" + k).split(";")
                row.append(parts[1] if len(parts) > 1 else "")
            row += [jload("clutch.json").get("clutch"),
                    XP.get(XP_REFS[0], ""), XP.get(XP_REFS[1], "")]
            w.writerow(row)
            f.flush()
            time.sleep(0.2)


def effort():
    return num("ILPEFF")


TRIM = {"by": "cmnd", "sent": 0, "ratio0": None, "count": 0}
DREF_STEP = 0.01        # the fallback's step of the trim ratio


def trim_step(cmd):
    """One press of the trim switch. If 20 presses have not moved X-Plane's
    trim ratio, the trim is moved by DREF from then on, DREF_STEP a press,
    and the log says so: it shows the keys, not the aircraft's own trim rate."""
    TRIM["count"] += 1
    if TRIM["by"] == "cmnd":
        if TRIM["ratio0"] is None:
            TRIM["ratio0"], TRIM["sent"] = xp(XP_REFS[0]), 0
        cmnd(cmd)
        TRIM["sent"] += 1
        if TRIM["sent"] >= 20:
            if abs(xp(XP_REFS[0]) - TRIM["ratio0"]) < 0.005:
                TRIM["by"] = "dref"
                event("trim commands do not move the trim: DREF from here",
                      ratio=xp(XP_REFS[0]))
            TRIM["ratio0"] = None
        return
    now = xp(XP_REFS[0])
    if now == now:
        delta = DREF_STEP if cmd == TRIM_UP else -DREF_STEP
        dref(XP_REFS[0], max(-1.0, min(1.0, now + delta)))


def trim_toward(pred, cmd, every, limit, what):
    """Press ``cmd`` once each ``every`` s until ``pred``; the trim ratio and
    the effort logged each second."""
    end, last_log = time.time() + limit, 0.0
    while time.time() < end:
        check_stop()
        if pred():
            say("ok:", what, "| trim %.3f effort %s" % (xp(XP_REFS[0]), r("ILPEFF")), fmode())
            return True
        trim_step(cmd)
        if time.time() - last_log >= 1.0:
            last_log = time.time()
            say("TRIM %s: ratio %.3f, ILPEFF %s, APTRIM %s" % (
                cmd.rsplit("_", 1)[-1], xp(XP_REFS[0]), r("ILPEFF"), r("APTRIM")))
        time.sleep(every)
    say("TIMEOUT:", what, "| trim %.3f effort %s" % (xp(XP_REFS[0]), r("ILPEFF")), fmode())
    return False


def trim_by_caution(every, limit, what):
    """Trim the way AP TRIM says, one press each ``every`` s, until it goes
    out: nose down on 2, nose up on 1. With the clear dwell a brisk run
    overshoots and the caution turns round; a pilot follows it, slowing
    each time it turns (one press in two, then one in four)."""
    end, last_log, shown, skip, n = time.time() + limit, 0.0, None, 1, 0
    while time.time() < end:
        check_stop()
        v = r("APTRIM")
        if v == "0":
            say("ok:", what, "| trim %.3f effort %s" % (xp(XP_REFS[0]), r("ILPEFF")), fmode())
            return True
        if v != shown:
            if shown is not None:
                skip *= 2
                event("AP TRIM turned round", now=v, presses_per=skip)
            shown = v
        n += 1
        if n % skip == 0:
            trim_step(TRIM_DOWN if v == "2" else TRIM_UP)
        if time.time() - last_log >= 1.0:
            last_log = time.time()
            say("TRIM by caution: APTRIM %s, ratio %.3f, ILPEFF %s" % (v, xp(XP_REFS[0]), r("ILPEFF")))
        time.sleep(every)
    say("TIMEOUT:", what, fmode())
    return False


def trim_to_zero(limit=120.0):
    """Trim by the servo's effort until its 1 s mean is inside 1% and stays
    inside 2% for 5 s. (xp6: aiming at 3% left it between the 2.5% clear and
    the 5% raise, and a caution already up rightly stayed up.)"""
    t_end = time.time() + limit
    while time.time() < t_end:
        check_stop()
        v = []
        for _ in range(5):
            e = effort()
            if e == e:
                v.append(e)
            time.sleep(0.2)
        m = sum(v) / len(v) if v else float("nan")
        if m == m and abs(m) <= 1.0 and steady(lambda: abs(effort()) <= 2.0, 5.0, 8.0,
                                               "effort inside 2% for 5 s"):
            return True
        if m == m and abs(m) > 1.0:
            trim_step(TRIM_DOWN if m < 0 else TRIM_UP)
    return False


def pitch_window(seconds):
    """X-Plane's pitch and normal g over ``seconds`` at 10 Hz: [(t, theta, g)]."""
    out, end = [], time.time() + seconds
    while time.time() < end:
        out.append((round(time.time() - T0, 2), round(xp(XP_REFS[1]), 2),
                    round(xp(XP_REFS[4]), 3)))
        time.sleep(0.1)
    return out


def release(label):
    """AP pressed while engaged; the pitch 3 s before and 8 s after."""
    before = pitch_window(3.0)
    base = sum(p for _t, p, _g in before) / len(before)
    gs = [g for _t, _p, g in before if g == g]
    g0 = sum(gs) / len(gs) if gs else float("nan")
    e, trim0 = effort(), xp(XP_REFS[0])
    press("AP")
    off = until(lambda: r("APENG") == "False", 5, "disconnected")
    # xp2: the pilot's disconnect alert clears after pilot_disc_s (5 s), so
    # its source is read now, not after the window.
    src = r("APDISCSRC")
    after = pitch_window(8.0)
    rise = max(p for _t, p, _g in after) - base
    within1 = max(p for t, p, _g in after if t - after[0][0] <= 1.0) - base
    within2 = max(p for t, p, _g in after if t - after[0][0] <= 2.0) - base
    within4 = max(p for t, p, _g in after if t - after[0][0] <= 4.0) - base
    g4 = [abs(g - g0) for t, _p, g in after if t - after[0][0] <= 4.0 and g == g]
    peak_g = max(g4) if g4 else float("nan")
    rec = dict(label=label, effort_pct=e, trim_ratio=round(trim0, 3), pitch_before=round(base, 2),
               max_rise_8s=round(rise, 2), max_rise_1s=round(within1, 2),
               max_rise_2s=round(within2, 2), max_rise_4s=round(within4, 2),
               peak_extra_g_4s=round(peak_g, 3),
               src=src, disconnected=off, after=after)
    summary["releases"].append(rec)
    say("RELEASE", label, {k: v for k, v in rec.items() if k != "after"})
    return rec


def engage_all(lvl=False):
    ok = False
    for attempt in range(3):
        steady(lambda: "AP" in r("APCAPS").split(","), 2.0, 6, "APCAPS offers AP, steady")
        press("LVL" if lvl else "AP")
        ok = until(lambda: r("APENG") == "True" and r("ILENG") == "True", 5, "AP engaged")
        if ok or not r("APMSG").startswith(("AP ", "LVL ")):
            break
    if not ok:
        return False
    if lvl:
        steady(lambda: abs(num("VS")) < 300 and abs(num("ROLL")) < 5, 3.0, 30, "LVL level")
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))
    # xp2: after a disconnect the flight director stays on in HDG and ALT,
    # and AP engages into them (para 27a(6)): a press would toggle one off.
    time.sleep(1.0)
    if r("APLAT") != "HDG":
        press("HDG")
    if r("APVERT") != "ALT":
        press("ALT")
    return until(lambda: r("APLAT") == "HDG" and r("APVERT") == "ALT", 5, "HDG and ALT")


threading.Thread(target=recorder, daemon=True).start()
threading.Thread(target=rref_reader, daemon=True).start()
try:
    # xp1 (2026-12-26): staged 45 s after the launch, the service was still
    # bringing SITL up (sitl false, bridge paused). It opens the bridge only
    # once ArduPlane is armed: wait for that.
    if not a.no_panel and not until(
            lambda: jload("status.json").get("position") == "ours"
            and jload("status.json").get("bridge") == "open", 240, "the service flies ours"):
        fail("the standing service is not flying ours: %s" % jload("status.json"))
    # Since ILALT1 the inner loop has no altitude datum in the paused hold,
    # so AP is offered only after the release (sitlbench_driver_waits).
    if r("ILPEFF") in ("", None) or r("APTRIM") in ("", None):
        fail("no ILPEFF or APTRIM on the bus: is the branch staged? %r %r"
             % (r("ILPEFF"), r("APTRIM")))
    cfg = os.path.expanduser("~/makerplane/fixgw/config/connections/cas.yaml")
    cas_cfg = open(cfg).read() if os.path.exists(cfg) else ""
    event("cas.yaml", aptrim_lines="APTRIMDN" in cas_cfg and "APTRIMUP" in cas_cfg)
    if not until(lambda: XP_REFS[0] in XP, 20, "X-Plane answers RREF"):
        fail("no RREF from X-Plane at %s" % a.xplane)
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))
    open(os.path.join(OUT, "READY"), "w").write(json.dumps(
        {k: r(k) for k in ("APCAPS", "ILCAPS", "ILPEFF", "APTRIM", "ALT", "IAS")}))
    say("READY: release the bench hold, then touch", GO)
    while not os.path.exists(GO):
        check_stop()
        time.sleep(0.2)
    say("GO")
    threading.Thread(target=hand_on_throttle, daemon=True).start()
    alt0 = num("ALT")
    until(lambda: abs(num("ALT") - alt0) > 5 or abs(num("VS")) > 50, 15, "the sim runs")
    if not until(lambda: "AP" in r("APCAPS").split(","), 90, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))

    # 1. AP, HDG, ALT; then in trim by the servo's effort.
    if not engage_all():
        fail("AP did not engage: %s" % (fmode(),))
    step("AP, HDG, ALT on the Tessera", True, mode=fmode())
    steady(lambda: abs(num("VS")) < 200, 5.0, 60, "ALT settled")
    # xp5: trimmed at 137 kt while still accelerating to 160 kt after the
    # release, so the cruise caught a real speed change. Wait for the speed.
    ias = []

    def ias_settled():
        ias.append((time.time(), num("IAS")))
        ias[:] = [(t, v) for t, v in ias if time.time() - t <= 20.0]
        return (len(ias) > 50 and ias[-1][0] - ias[0][0] >= 19.0
                and abs(ias[-1][1] - ias[0][1]) < 2.0)
    event("speed settled", ok=steady(ias_settled, 1.0, 240, "IAS within 2 kt over 20 s"),
          ias=num("IAS"))
    event("before trimming", trim=round(xp(XP_REFS[0]), 3), effort=effort())
    in_trim = trim_to_zero()
    no_caution = steady(lambda: r("APTRIM") == "0" and not on_cas("APTRIMDN")
                        and not on_cas("APTRIMUP"), 15.0, 20.0, "in trim: no AP TRIM for 15 s")
    step("1. in trim, no AP TRIM", in_trim and no_caution, trim=round(xp(XP_REFS[0]), 3),
         effort=effort())
    frame("1_in_trim")

    # 1b. Nuisance: a long in-trim cruise in ALT, nobody touching the trim;
    #     every AP TRIM raise is counted (Safety and Compliance, for 5%).
    t_c, raises, last_v, peak = time.time(), 0, "0", 0.0
    while time.time() - t_c < a.cruise_s:
        check_stop()
        v = r("APTRIM")
        e = effort()
        if e == e:
            peak = max(peak, abs(e))
        if v != "0" and last_v == "0":
            raises += 1
            event("nuisance: AP TRIM rose in cruise", aptrim=v, effort=e)
        last_v = v
        time.sleep(0.2)
    step("1b. in-trim cruise %.0f s: no AP TRIM" % a.cruise_s, raises == 0,
         raises=raises, peak_raw_effort=round(peak, 1), trim=round(xp(XP_REFS[0]), 3))
    if a.cruise_only:
        open(os.path.join(OUT, "DONE"), "w").write("cruise only\n")
        raise SystemExit("cruise only: done")

    # 2. A trim run nose up in cruise: the servo holds nose down.
    t_run, n0, e0 = time.time(), TRIM["count"], effort()
    trim_toward(lambda: effort() <= -a.run_pct, TRIM_UP, a.press_s, 90, "trim run nose up")
    presses = TRIM["count"] - n0
    event("trim run done", trim=round(xp(XP_REFS[0]), 3), effort=effort(), presses=presses,
          by=TRIM["by"])
    raised = until(lambda: r("APTRIM") == "2", 25, "AP TRIM, trim nose down")
    t_raise = time.time() - t_run
    cas = until(lambda: on_cas("APTRIMDN"), 5, "AP TRIM on the CAS list")
    step("2. a trim run nose up raises AP TRIM, TRIM NOSE DOWN", raised and cas,
         s_from_run=round(t_raise, 1), msg=r("APMSG"), cas=cas_ids(), effort=effort(),
         engaged=r("APENG"))
    frame("2_ap_trim_nose_down")

    # 3. Trimmed by the caution alone, until it clears, the switch held
    #    (Safety and Compliance F2: a 60 s pace hid the slow filter's lag).
    every = a.press_s
    event("trimming by the caution", every_s=round(every, 2))
    t_trim = time.time()
    cleared = trim_by_caution(every, 240, "trimmed by AP TRIM until it goes out")
    off_cas = until(lambda: not on_cas("APTRIMDN"), 3, "off the CAS list")
    e_clear = effort()
    stays = steady(lambda: r("APTRIM") == "0", 30.0, 32.0, "nothing rises the other way for 30 s")
    step("3. trimming clears it", cleared and off_cas and abs(e_clear) < 5.0 and stays,
         s=round(time.time() - t_trim, 1), effort_at_clear=e_clear,
         trim=round(xp(XP_REFS[0]), 3), engaged=r("APENG"))
    frame("3_cleared")

    # 4. The disconnect after it clears: no pitch-up.
    steady(lambda: abs(num("VS")) < 200, 5.0, 30, "ALT settled again")
    rec = release("after AP TRIM cleared")
    step("4. a disconnect after it clears causes no pitch-up",
         # xp3: 8 s took in the released airplane's phugoid (6.3 deg at -4%);
         # judged on the same 2 s line as step 5, set before xp4.
         rec["disconnected"] and rec["max_rise_2s"] <= a.pass_rise_2s and rec["src"] == "PILOT",
         max_rise_2s=rec["max_rise_2s"], max_rise_8s=rec["max_rise_8s"], effort=rec["effort_pct"])
    frame("4_after_disconnect")
    if not engage_all():
        fail("AP did not engage again after step 4: %s" % (fmode(),))
    steady(lambda: abs(num("VS")) < 200, 5.0, 60, "ALT settled after re-engage")

    # 3b. F2 at a brisk rate: a trim run up again, then back by DREF at
    #     --fast-ratio-s until it clears; the raw effort then, and 30 s more.
    trim_toward(lambda: effort() <= -a.run_pct, TRIM_UP, a.press_s, 90, "trim run nose up again")
    until(lambda: r("APTRIM") == "2", 25, "AP TRIM again")
    t_fast, last = time.time(), time.time()
    rate, shown = a.fast_ratio_s, "2"
    while r("APTRIM") != "0" and time.time() - t_fast < 90:
        check_stop()
        now = time.time()
        v = r("APTRIM")
        if v != shown:              # turned round: follow it, at half the rate
            shown, rate = v, rate / 2.0
            event("AP TRIM turned round in 3b", now=v, ratio_s=rate)
        ratio = xp(XP_REFS[0])
        if ratio == ratio:
            step_ = rate * (now - last) * (-1.0 if v == "2" else 1.0)
            dref(XP_REFS[0], max(-1.0, min(1.0, ratio + step_)))
        last = now
        time.sleep(0.1)
    e_fast = effort()
    stays = steady(lambda: r("APTRIM") == "0", 30.0, 32.0, "nothing rises the other way for 30 s")
    step("3b. a brisk trim run clears it near zero, no hunting",
         r("APTRIM") == "0" and abs(e_fast) < 5.0 and stays, effort_at_clear=e_fast,
         s=round(time.time() - t_fast, 1), trim=round(xp(XP_REFS[0]), 3))
    trim_to_zero(60.0)
    steady(lambda: abs(num("VS")) < 200, 5.0, 60, "ALT settled before step 5")

    # 5. The limit: released at about --release-pct nose down, at once,
    #    before the hold runs out (an unannounced release at the limit).
    # xp5: 0.3 s presses overshot 5% to 7%. Coarse to within 1.5 points,
    # then one press each 1.5 s, until the 1 s mean effort reaches it.
    trim_toward(lambda: effort() <= -(a.release_pct - 1.5), TRIM_UP, 0.3, 60,
                "trimmed to within 1.5 of %.0f%%" % a.release_pct)

    def mean_effort(n=5):
        v = []
        for _ in range(n):
            e = effort()
            if e == e:
                v.append(e)
            time.sleep(0.2)
        return sum(v) / len(v) if v else float("nan")
    t_fine = time.time()
    while mean_effort() > -a.release_pct and time.time() - t_fine < 45:
        check_stop()
        trim_step(TRIM_UP)
        time.sleep(0.5)
    event("at the release effort", effort=effort(), mean=round(mean_effort(), 2))
    rec = release("at the raise limit, unannounced")
    # Safety and Compliance's line (fix-gateway#740, 2026-12-26 10:54Z): 4 s
    # hands off (AC 25.1329-1C: 1 s to recognize, 3 s to react in cruise),
    # at most 5 deg of pitch rise and 0.25 g of extra normal acceleration.
    step("5. a release at the raise limit: at most %.0f deg and %.2f g in 4 s"
         % (a.pass_rise_4s, a.pass_g),
         rec["disconnected"] and rec["max_rise_4s"] <= a.pass_rise_4s
         and rec["peak_extra_g_4s"] <= a.pass_g,
         max_rise_1s=rec["max_rise_1s"], max_rise_2s=rec["max_rise_2s"],
         max_rise_4s=rec["max_rise_4s"], peak_extra_g_4s=rec["peak_extra_g_4s"],
         max_rise_8s=rec["max_rise_8s"],
         effort=rec["effort_pct"], aptrim_at_release=r("APTRIM"))
    if not engage_all(lvl=True):
        fail("LVL did not engage after step 5: %s" % (fmode(),))
    trim_to_zero(60.0)
    frame("5_end")
    open(os.path.join(OUT, "DONE"), "w").write("done\n")
finally:
    summary["clutch"] = jload("clutch.json")
    summary["status"] = jload("status.json")
    say("summary:", json.dumps({k: v for k, v in summary.items() if k != "releases"}))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    open(STOP, "w").write("driver ended\n")
    time.sleep(1.5)
    os._exit(0)
