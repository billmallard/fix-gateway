"""SITLBENCH1 (AER-8757): the pilot's side of an X-Plane session flown on the
standing service, run on the Beelink. There is no session SITL and no private
gateway: the bench gateway (netfix 127.0.0.1:3490) and ~/sitlbench fly it.

The pilot's side writes only what the glass and the panel write: the targets
over netfix, as the Tessera's knob sets HDG SEL and ALT SEL; AP, HDG, ALT and
NAV pressed on the Tessera itself (``AD_PRESS`` into the panel's own queue; the
AUTOPILOT page is first on the rail for the session, orchestrate.sh); the plan
as the pyEfis editor commits it (every slot and segment key, then FPLSEQ
last). The disconnect is AP pressed while engaged, the panel's own.

The sequence: AP, HDG, ALT at once (the SR22 is unattended at release); a
route laid out from where the airplane is, its first leg --offset-nm right;
HDG 30 deg toward it; NAV arms, then captures; the turn at B (90 deg right);
on the leg after it, a waypoint X added between C and D, so the turn at C
becomes 60 deg right, not 60 deg left; the turn at C flown to X; AP (the
disconnect). Frames of the kiosk are grabbed at the capture, after the edit
and after the disconnect.

    drive.py <tree> <out> --go-file GO [--tessera /dev/tessera]

Writes <out>/drive.log, keys.csv (5 Hz), route.json, summary.json and the
frames; READY when the bench is ready to fly, FAILED when it is not.
"""
import argparse
import csv
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("tree")
ap.add_argument("out")
ap.add_argument("--go-file", required=True)
ap.add_argument("--tessera", default="/dev/tessera")
ap.add_argument("--leg-nm", type=float, default=5.0)
ap.add_argument("--offset-nm", type=float, default=1.0)
ap.add_argument("--netfix-port", type=int, default=3490)
ap.add_argument("--base", default="~/sitlbench", help="the service's directory")
ap.add_argument("--xplane", default="10.110.10.167", help="the X-Plane machine")
ap.add_argument("--throttle", type=float, default=0.75,
                help="the pilot's throttle and the mixture's hand, ratio, from GO")
ap.add_argument("--no-panel", action="store_true",
                help="dry run: APCMD over netfix, as the panel writes it, no frames")
a = ap.parse_args()
OUT = os.path.abspath(a.out)
GO = os.path.abspath(a.go_file)
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.abspath(a.tree), "src"))
import fixgw.geo as geo  # noqa: E402
import fixgw.plugins.flightplan.engine as engine  # noqa: E402

BASE = os.path.expanduser(a.base)
STOP = os.path.join(OUT, "STOP")
T0 = time.time()
LOG = open(os.path.join(OUT, "drive.log"), "a", buffering=1)
PANEL_KEYS = {"AP": 5, "HDG": 7, "ALT": 8, "NAV": 13}     # tessera/autopilot.yaml


def say(*x):
    line = "%s %7.1f %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), time.time() - T0,
                            " ".join(str(v) for v in x))
    LOG.write(line + "\n")
    print(line, flush=True)


class Netfix:
    def __init__(self):
        self.lock = threading.Lock()
        # orchestrate.sh starts the driver straight after a fixgw restart, and
        # netfix listens some seconds after systemd calls fixgw active (xp1).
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
        with self.lock:
            for _ in range(3):
                try:
                    self.f.write((line + "\n").encode())
                    reply = self.f.readline().decode().strip()
                    if reply:
                        return reply
                except OSError:
                    pass
                time.sleep(1)
                self._open()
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
    return (r("APENG"), r("APLAT"), r("APLATARM"), r("APVERT"), r("APMSG"),
            jload("clutch.json").get("clutch"))


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        if pred():
            say("ok:", what, "|", fmode())
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what, "|", fmode())
    return False


def steady(pred, hold, limit, what):
    """pred true for hold seconds without a break, within limit."""
    end = time.time() + limit
    since = None
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        now = time.time()
        since = (since or now) if pred() else None
        if since is not None and now - since >= hold:
            say("ok:", what, "|", fmode())
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what, "|", fmode())
    return False


def dref(name, value):
    """X-Plane's DREF: "DREF", a pad byte, the float, the name in 500 bytes."""
    return struct.pack("<4sxf500s", b"DREF", float(value), name.encode("ascii"))


def hand_on_throttle():
    """Throttle and mixture to X-Plane once a second, as a pilot holds them."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    say("THROTTLE: %.2f, mixture 1.0, every second" % a.throttle)
    while True:
        sock.sendto(dref("sim/cockpit2/engine/actuators/throttle_ratio_all", a.throttle),
                    (a.xplane, 49000))
        sock.sendto(dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0),
                    (a.xplane, 49000))
        time.sleep(1.0)


summary = {"steps": [], "turns": [], "events": [], "frames": []}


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
    """A press on the Tessera: AD_PRESS into the panel's own queue; the bench
    gateway's tessera plugin writes the APCMD line."""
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


KEYS = ("APENG", "APLAT", "APLATARM", "APVERT", "APVERTARM", "APMSG", "APCAPS", "APDISCSRC",
        "ILENG", "ILLAT", "ILVERT", "ILMSG", "APHBEAT", "HEADBUG", "ALTSEL", "ROLL", "PITCH",
        "HEAD", "TRACK", "ALT", "VS", "IAS", "AOA", "LAT", "LONG", "GS", "GPSSRC", "GPSCRS",
        "XTRACK", "FPLSTATE", "FPLACTLEG", "FPLSEQ", "FPLLDSEQ", "WPNAME", "FPLMSG", "XFILL",
        "XFSTAT", "XFMSG", "APCMD")


def recorder():
    nf = Netfix()
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + list(KEYS) + ["clutch", "position"])
        while True:
            row = [round(time.time() - T0, 2)]
            for k in KEYS:
                parts = nf.q("@r" + k).split(";")
                row.append(parts[1] if len(parts) > 1 else "")
            row += [jload("clutch.json").get("clutch"), jload("status.json").get("position")]
            w.writerow(row)
            f.flush()
            time.sleep(0.2)


# ------------------------------------------------------------ the plan ----
PLAN = {"seq": int(num("FPLSEQ")) if r("FPLSEQ").lstrip("-").isdigit() else 0, "route": []}


def wp(ident, lat, lon):
    return engine.Waypoint(ident, round(lat, 6), round(lon, 6), engine.TYPE_FIX)


def commit(route, name="SITLBENCH1"):
    """The pyEfis editor's commit (fix-gateway doc/flightplan_keys.md)."""
    PLAN["seq"] += 1
    segs = engine.waypoint_segments(route)
    for i, w in enumerate(route, start=1):
        for field, value in (("ID", w.id), ("LAT", w.lat), ("LON", w.lon), ("TYPE", w.type),
                             ("PT", w.pt), ("CRS", w.crs), ("DST", w.dst), ("ALT", w.alt),
                             ("SPD", w.spd), ("SGI", w.sgi), ("FLAGS", w.flags),
                             ("CTRLAT", w.ctrlat), ("CTRLON", w.ctrlon), ("TURN", w.turn)):
            NF.q("@wFPL%d%s;%s" % (i, field, value))
    for k, sg in enumerate(segs, start=1):
        for field, value in (("KIND", sg.kind), ("ID", sg.id), ("ENT", sg.ent), ("EXT", sg.ext),
                             ("FIRST", sg.first), ("LAST", sg.last)):
            NF.q("@wFPLS%d%s;%s" % (k, field, value))
    NF.q("@wFPLSEGCNT;%d" % len(segs))
    NF.q("@wFPLCOUNT;%d" % len(route))
    NF.q("@wFPLNAME;%s" % name)
    NF.q("@wFPLSEQ;%d" % PLAN["seq"])
    with open(os.path.join(OUT, "route.json"), "a") as f:
        f.write(json.dumps({"t": round(time.time() - T0, 1), "seq": PLAN["seq"],
                            "slots": [[w.id, w.lat, w.lon] for w in route]}) + "\n")
    ok = until(lambda: r("FPLLDSEQ") == str(PLAN["seq"]), 10, "commit %d loaded" % PLAN["seq"])
    say("GLASS: commit", PLAN["seq"], [w.id for w in route], "| FPLMSG", r("FPLMSG"))
    return ok


def fplcmd(text):
    line = r("FPLCMD").split()
    n = (int(line[0]) if line and line[0].isdigit() else 0) + 1
    NF.q("@wFPLCMD;%d %s" % (n, text))
    ok = until(lambda: r("FPLCMDACK") in (str(n), str(-n)), 10, "FPLCMD %s answered" % text)
    return ok and r("FPLCMDACK") == str(n)


def point(lat, lon, brg, nm):
    return geo.destination_point(lat, lon, brg % 360.0, nm)


def watch_xtk(seconds, until_pred=None):
    worst, seen = 0.0, set()
    end = time.time() + seconds
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        x = num("XTRACK")
        if x == x:
            worst = max(worst, abs(x))
        seen.add(r("APLAT"))
        if until_pred and until_pred():
            break
        time.sleep(0.2)
    return round(worst, 3), sorted(seen)


# ------------------------------------------------------- the session ----
threading.Thread(target=recorder, daemon=True).start()
try:
    st, cl = jload("status.json"), jload("clutch.json")
    if st.get("position") != "ours" or st.get("bridge") != "open":
        fail("the standing service is not flying ours: %s" % st)
    if cl.get("data_age_s") is None or cl["data_age_s"] > 2:
        fail("no X-Plane DATA through the relay: %s" % cl.get("data_age_s"))
    if not until(lambda: "AP" in r("APCAPS").split(","), 60, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))
    if r("GPSSRC") != "0":
        fail("GPSSRC %s: NAV would fly X-Plane's navigator" % r("GPSSRC"))
    if not until(lambda: r("LAT") not in ("", "0.0") and r("GS") not in ("", "0.0"), 30, "position"):
        fail("no LAT/LONG/GS for the engine")
    if jload("clutch.json").get("clutch") != "out":
        fail("the clutch is in before AP")
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))
    open(os.path.join(OUT, "READY"), "w").write(json.dumps(
        {k: r(k) for k in ("APCAPS", "ILCAPS", "ALT", "HEAD", "IAS", "LAT", "LONG", "GPSSRC")}))
    say("READY: release the bench hold, then touch", GO)
    while not os.path.exists(GO):
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        time.sleep(0.2)
    say("GO")
    # The pilot's hand on the throttle: SITL never writes it (the pilot owns
    # it), and a throttle set in the hold does not survive the release (xp3:
    # 1.0 to 0.043, and TECS held 100 kt down from 7,800 ft to 470 ft).
    threading.Thread(target=hand_on_throttle, daemon=True).start()
    alt0 = num("ALT")
    # Nobody else flies the SR22 once it is released: AP within seconds.
    until(lambda: abs(num("ALT") - alt0) > 5 or abs(num("VS")) > 50, 15, "the sim runs")
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))

    # 1. AP, HDG, ALT on the Tessera, at once: nobody else flies the SR22.
    #    xp2: APCAPS dropped to DISC for about 1 s just after the release, and
    #    a press 0.3 s after GO was refused. Press on a steady offer, again on
    #    a refusal; with no AP, stop rather than press HDG, ALT and NAV into it.
    ok = False
    for attempt in range(3):
        if not steady(lambda: "AP" in r("APCAPS").split(","), 2.0, 6, "APCAPS offers AP, steady"):
            say("APCAPS %r, ILCAPS %r, ILMSG %r" % (r("APCAPS"), r("ILCAPS"), r("ILMSG")))
        press("AP")
        ok = until(lambda: r("APENG") == "True" and r("ILENG") == "True", 5, "AP engaged")
        if ok or not r("APMSG").startswith("AP "):
            break       # engaged, or not a refusal: a second press could toggle it
    clutch_in = until(lambda: jload("clutch.json").get("clutch") == "in", 3, "clutch in")
    step("AP on the Tessera: engaged, clutch in", ok and clutch_in, mode=fmode())
    if not (ok and clutch_in):
        fail("AP did not engage after %d presses: %s" % (attempt + 1, fmode()))
    press("HDG")
    step("HDG on the Tessera", until(lambda: r("APLAT") == "HDG", 5, "HDG"), mode=fmode())
    press("ALT")
    step("ALT on the Tessera", until(lambda: r("APVERT") == "ALT", 5, "ALT"), mode=fmode())
    time.sleep(10)

    # 2. the plan from here: A behind and B ahead on a line offset_nm right of
    #    the track; 90 right to C, 60 left to D, 90 right to E
    trk = num("TRACK")
    lat, lon = num("LAT"), num("LONG")
    L, off = a.leg_nm, a.offset_nm
    a0 = point(*point(lat, lon, trk + 90.0, off), trk + 180.0, 1.0)
    b0 = point(*point(lat, lon, trk + 90.0, off), trk, L)
    c0 = point(*b0, trk + 90.0, L)
    d0 = point(*c0, trk + 30.0, L)
    e0 = point(*d0, trk + 120.0, L)
    WA, WB, WC, WD, WE = (wp("A", *a0), wp("B", *b0), wp("C", *c0), wp("D", *d0), wp("E", *e0))
    step("plan committed", commit([WA, WB, WC, WD, WE]))
    step("ACT 2 (A -> B)", fplcmd("ACT 2"), state=r("FPLSTATE"), xtk=r("XTRACK"))

    # 3. HDG 30 deg toward the leg; NAV on the Tessera arms, then captures
    setting("HEADBUG", round(num("HEAD") + 30.0) % 360)
    press("NAV")
    armed = until(lambda: r("APLATARM") == "GPS", 5, "NAV armed")
    step("NAV on the Tessera arms over HDG", armed and r("APLAT") == "HDG", xtk=r("XTRACK"))
    cap = until(lambda: r("APLAT") == "GPS", 300, "NAV captures")
    event("capture", xtk=num("XTRACK"))
    worst, seen = watch_xtk(45.0)
    step("NAV captures", cap and r("APLATARM") == "", xtk_at_capture=summary["events"][-1]["xtk"],
         xtk_45s_after=num("XTRACK"), modes=seen)
    frame("nav_tracking")

    # 4. the turn at B, 90 deg right
    worst, seen = watch_xtk(900, lambda: r("FPLACTLEG") == "3")
    w2, seen2 = watch_xtk(40.0)
    summary["turns"].append(dict(fix="B", turn="90 R", worst_xtk_nm=max(worst, w2)))
    step("turn at B", r("FPLACTLEG") == "3" and seen == ["GPS"] and seen2 == ["GPS"],
         worst_xtk=max(worst, w2))

    # 5. the edit in flight: X between C and D, 60 deg right of the course
    #    into C, so the turn at C becomes 60 deg right
    x0 = point(*c0, trk + 150.0, L)
    event("edit: X added after C")
    ok = commit([WA, WB, WC, wp("X", *x0), WD, WE])
    step("edit in flight", ok and r("FPLACTLEG") == "3" and r("APLAT") == "GPS",
         actleg=r("FPLACTLEG"), msg=r("FPLMSG"), mode=r("APLAT"), xfmsg=r("XFMSG"))
    worst, seen = watch_xtk(900, lambda: r("FPLACTLEG") == "4")
    w2, seen2 = watch_xtk(30.0)
    summary["turns"].append(dict(fix="C", turn="60 R (was 60 L)", worst_xtk_nm=max(worst, w2)))
    step("the edit flown: C -> X", r("FPLACTLEG") == "4" and r("WPNAME") == "X"
         and seen == ["GPS"], wpname=r("WPNAME"), gpscrs=num("GPSCRS"), worst_xtk=max(worst, w2))
    frame("edit_flown")

    # 6. the disconnect: AP pressed while engaged
    press("AP")
    off_ = until(lambda: r("APENG") == "False", 5, "disconnected")
    out_ = until(lambda: jload("clutch.json").get("clutch") == "out", 3, "clutch out")
    step("AP on the Tessera disconnects, clutch out", off_ and out_
         and r("APDISCSRC") == "PILOT", src=r("APDISCSRC"))
    time.sleep(2)
    frame("after_disconnect")
finally:
    summary["clutch"] = jload("clutch.json")
    summary["status"] = jload("status.json")
    say("summary:", json.dumps(summary))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    os._exit(0)
