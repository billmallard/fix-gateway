"""XPSYNC1 (AER-8975, fix-gateway#713): the pilot's side of an X-Plane session
flown on the standing service in ``ours``, run on the Beelink.

Two checks, on the bench gateway (netfix 127.0.0.1:3490) with the xplane
autopilot adapter targets only (``commands: false``):

1. **The settings reach X-Plane, and come back.** In the hold (the sim
   paused): both NAV radios tuned to RZS, then NAV1CRS 088, NAV2CRS 094 and
   HEADBUG 114 (Bill's table, fix-gateway#713), ALTSEL, VSSEL and IASSEL
   written over netfix as the glass writes them. Each is read back from
   X-Plane's own dataref over this script's RREF socket, not from the bus.
   Then each X-Plane dial is moved by DREF, as the sim's knob would, and the
   bus must follow. X-Plane's ``servos_on`` and ``flight_director_mode`` must
   stay 0 throughout. In flight: BARO + 0.10 inHg must move ALT about
   +94 ft within 2 s while the geometric height does not.
2. **VOR tracking**, RZS (CIFP 2611: N34 30 34.32, W119 46 15.56, 14 E), on
   NAV1 and on NAV2: the course turned through 360 degrees in 10-degree
   steps, each sample's needle, side and TO/FROM compared with the values
   computed from LAT/LONG, the station and its declination; the station
   crossed; one radial flown outbound and its reciprocal inbound, the pilot
   flying HDG on our autopilot (not VOR NAV, out of scope).

    drive.py <tree> <out> --go-file GO [--dry]

Writes <out>/drive.log, keys.csv (5 Hz, the bus), xp.csv (5 Hz, X-Plane's
datarefs), sync.json, sweep.csv, summary.json and frames of the kiosk; READY
when the bench is ready to fly, FAILED when it is not. ``--dry`` is the
sandbox rehearsal against fake_xplane.py and a private gateway: no service
checks, no autopilot, no frames, no throttle.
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
ap.add_argument("tree")
ap.add_argument("out")
ap.add_argument("--go-file", required=True)
ap.add_argument("--netfix-port", type=int, default=3490)
ap.add_argument("--base", default="~/sitlbench", help="the service's directory")
ap.add_argument("--xplane", default="10.110.10.167", help="the X-Plane machine")
ap.add_argument("--xport", type=int, default=49000, help="X-Plane's UDP port")
ap.add_argument("--throttle", type=float, default=0.75)
ap.add_argument("--step-s", type=float, default=1.5, help="each sweep course held this long")
ap.add_argument("--radial-s", type=float, default=240.0, help="each radial flown this long")
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()
OUT = os.path.abspath(a.out)
GO = os.path.abspath(a.go_file)
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.abspath(a.tree), "src"))
import fixgw.geo as geo  # noqa: E402

BASE = os.path.expanduser(a.base)
STOP = os.path.join(OUT, "STOP")
T0 = time.time()
LOG = open(os.path.join(OUT, "drive.log"), "a", buffering=1)

# RZS, San Marcus VORTAC: FAA CIFP 2611 VHF navaid record (SUSAD RZS),
# 114.90 MHz, station declination E014.0.
STATION = {"id": "RZS", "khz": 114900, "lat": 34 + 30 / 60 + 34.32 / 3600,
           "lon": -(119 + 46 / 60 + 15.56 / 3600), "decl": 14.0}
FULL_SCALE_DEG = 10.0       # a VOR CDI's full scale (AC 00-31A / TSO-C40c)
NEAR_ABEAM = 5.0            # within this of 90 deg off, TO/FROM is not judged
NEAR_STATION_NM = 1.0       # inside this the needle is not judged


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


def r(k, nf=None):
    parts = (nf or NF).q("@r" + k).split(";")
    return parts[1] if len(parts) > 1 else ""


def num(k, nf=None):
    try:
        return float(r(k, nf))
    except ValueError:
        return float("nan")


def w(k, v):
    NF.q("@w%s;%s" % (k, v))
    say("HEAD: %s = %s" % (k, v))


# ------------------------------------------------- X-Plane, side capture ----
# Our own RREF subscriptions, from our own port: X-Plane's value, not the bus.
XREFS = [
    ("nav1_obs", "sim/cockpit2/radios/actuators/nav1_obs_deg_mag_pilot"),
    ("nav2_obs", "sim/cockpit2/radios/actuators/nav2_obs_deg_mag_pilot"),
    ("hdg_dial", "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot"),
    ("alt_dial", "sim/cockpit2/autopilot/altitude_dial_ft"),
    ("vvi_dial", "sim/cockpit2/autopilot/vvi_dial_fpm"),
    ("ias_dial", "sim/cockpit2/autopilot/airspeed_dial_kts"),
    ("baro", "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot"),
    ("servos_on", "sim/cockpit2/autopilot/servos_on"),
    ("fd_mode", "sim/cockpit2/autopilot/flight_director_mode"),
    ("nav1_hdef", "sim/cockpit/radios/nav1_hdef_dot"),
    ("nav2_hdef", "sim/cockpit/radios/nav2_hdef_dot"),
    ("nav1_fromto", "sim/cockpit/radios/nav1_fromto"),
    ("nav2_fromto", "sim/cockpit/radios/nav2_fromto"),
    ("nav1_dme", "sim/cockpit/radios/nav1_dme_dist_m"),
    ("alt_pilot", "sim/cockpit2/gauges/indicators/altitude_ft_pilot"),
    ("elev_m", "sim/flightmodel/position/elevation"),
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
]
XBASE = 7300
XP = {}
XP_T = {}
XSOCK = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
XSOCK.bind(("0.0.0.0", 0))
XSOCK.settimeout(0.5)


def rref(freq):
    for i, (_n, dref) in enumerate(XREFS):
        XSOCK.sendto(struct.pack("<4sxii400s", b"RREF", freq, XBASE + i, dref.encode()),
                     (a.xplane, a.xport))


def dref_packet(name, value):
    return struct.pack("<4sxf500s", b"DREF", float(value), name.encode("ascii"))


def xset(name, value):
    """A dial moved in X-Plane, as its own knob would: a DREF to the sim."""
    dref = dict(XREFS)[name]
    XSOCK.sendto(dref_packet(dref, value), (a.xplane, a.xport))
    say("SIM: %s = %s" % (name, value))


def xlisten():
    last = 0.0
    while True:
        if time.time() - last > 5.0:
            rref(5)                 # re-sent, as the gateway does
            last = time.time()
        try:
            data, _ = XSOCK.recvfrom(4096)
        except socket.timeout:
            continue
        if data[:5] != b"RREF,":
            continue
        for off in range(5, len(data) - 7, 8):
            idx, val = struct.unpack("<if", data[off:off + 8])
            if XBASE <= idx < XBASE + len(XREFS):
                XP[XREFS[idx - XBASE][0]] = val
                XP_T[XREFS[idx - XBASE][0]] = time.time()


def x(name):
    return XP.get(name, float("nan"))


def adiff(p, q):
    return (p - q + 540.0) % 360.0 - 180.0


# ------------------------------------------------------------- helpers ----
def jload(name):
    try:
        with open(os.path.join(BASE, name)) as f:
            return json.load(f)
    except Exception:
        return {}


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        if pred():
            say("ok:", what)
            return True
        time.sleep(0.1)
    say("TIMEOUT:", what)
    return False


summary = {"station": STATION, "sync": [], "steps": [], "sweeps": {}, "radials": [],
           "crossing": {}, "frames": [], "ap_never_on": True}


def step(name, ok, **kw):
    summary["steps"].append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("STEP", name, "ok" if ok else "FAILED", kw)


def fail(why):
    open(os.path.join(OUT, "FAILED"), "w").write(why + "\n")
    say("FAILED:", why)
    raise SystemExit(why)


def frame(name):
    if a.dry:
        return
    path = os.path.join(OUT, name + ".png")
    r_ = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-i", ":0",
                         "-frames:v", "1", path], env=dict(os.environ, DISPLAY=":0"))
    summary["frames"].append({"name": name, "t": round(time.time() - T0, 1),
                              "ok": r_.returncode == 0})
    say("FRAME", name, "ok" if r_.returncode == 0 else "failed")


def hand_on_throttle():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while True:
        sock.sendto(dref_packet("sim/cockpit2/engine/actuators/throttle_ratio_all", a.throttle),
                    (a.xplane, a.xport))
        sock.sendto(dref_packet("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0),
                    (a.xplane, a.xport))
        time.sleep(1.0)


def watch_servos():
    """X-Plane's own autopilot must never come on: the adapter sends it no
    command, and moving its dials must not fly the airplane."""
    while True:
        if x("servos_on") > 0.5 or x("fd_mode") > 0.5:
            if summary["ap_never_on"]:
                say("X-PLANE AUTOPILOT ON: servos_on %s fd_mode %s" % (x("servos_on"),
                                                                       x("fd_mode")))
            summary["ap_never_on"] = False
        time.sleep(0.2)


BUS = ("LAT", "LONG", "HEAD", "TRACK", "ALT", "BARO", "GPS1TALT", "IAS", "VS", "NAVSRC",
       "NAV1FREQ", "NAV1ID", "NAV1CRS", "NAV1CDI", "NAV1TF", "NAV2FREQ", "NAV2ID", "NAV2CRS",
       "NAV2CDI", "NAV2TF", "VOR1BRG", "VOR2BRG", "COURSE", "CDI", "HEADBUG", "ALTSEL", "VSSEL",
       "IASSEL", "APENG", "APLAT", "APVERT", "ILENG", "APMSG")


def recorder():
    nf = Netfix()
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f, \
            open(os.path.join(OUT, "xp.csv"), "w", newline="") as g:
        wk, wx = csv.writer(f), csv.writer(g)
        wk.writerow(["t"] + list(BUS))
        wx.writerow(["t"] + [n for n, _d in XREFS])
        while True:
            t = round(time.time() - T0, 2)
            wk.writerow([t] + [r(k, nf) for k in BUS])
            wx.writerow([t] + [XP.get(n, "") for n, _d in XREFS])
            f.flush()
            g.flush()
            time.sleep(0.2)


# ---------------------------------------------------- the VOR, computed ----
def expect(lat, lon, course):
    """(radial, needle deg (+ right), TO/FROM 1/2, distance nm, abeam?) from
    the airplane's position, the station and its declination."""
    true_from = geo.bearing_deg(STATION["lat"], STATION["lon"], lat, lon)
    radial = (true_from - STATION["decl"]) % 360.0
    off = adiff(radial, course)          # 0: on the course's FROM side
    tf = 2 if abs(off) < 90.0 else 1
    dev = adiff(course, radial) if tf == 2 else adiff((radial + 180.0) % 360.0, course)
    nm = geo.distance_nm(STATION["lat"], STATION["lon"], lat, lon)
    return radial, dev, tf, nm, abs(abs(off) - 90.0) < NEAR_ABEAM


def sample(n, course):
    lat, lon = num("LAT"), num("LONG")
    radial, dev, tf, nm, abeam = expect(lat, lon, course)
    cdi, got_tf = num("NAV%dCDI" % n), num("NAV%dTF" % n)
    want_cdi = max(-1.0, min(1.0, dev / FULL_SCALE_DEG))
    side_ok = (abs(want_cdi) < 0.1 or abs(cdi) < 0.05
               or (cdi > 0) == (want_cdi > 0))
    tf_ok = abeam or got_tf == tf
    judged = nm >= NEAR_STATION_NM
    return {"t": round(time.time() - T0, 1), "radio": n, "course": course,
            "lat": lat, "lon": lon, "nm": round(nm, 2), "radial": round(radial, 1),
            "want_dev_deg": round(dev, 1), "want_cdi": round(want_cdi, 3),
            "cdi": cdi, "xp_hdef": x("nav%d_hdef" % n), "want_tf": tf, "tf": got_tf,
            "xp_obs": round(x("nav%d_obs" % n), 1), "abeam": abeam, "judged": judged,
            "side_ok": side_ok, "tf_ok": tf_ok,
            "cdi_err": round(cdi - want_cdi, 3) if abs(dev) < FULL_SCALE_DEG else None}


SWEEP = open(os.path.join(OUT, "sweep.csv"), "w", newline="")
SWEEP_W = None


def log_sample(s, phase):
    global SWEEP_W
    s = dict(s, phase=phase)
    if SWEEP_W is None:
        SWEEP_W = csv.DictWriter(SWEEP, fieldnames=list(s))
        SWEEP_W.writeheader()
    SWEEP_W.writerow(s)
    SWEEP.flush()
    return s


def set_course(n, course):
    w("NAV%dCRS" % n, course)
    return until(lambda: abs(adiff(x("nav%d_obs" % n), course)) < 0.5, 3,
                 "X-Plane's NAV%d OBS at %03d" % (n, course))


def sweep(n):
    """The course through 360 degrees on radio n, the HSI on it."""
    w("NAVSRC", n - 1)
    rows = []
    for course in range(0, 360, 10):
        reached = set_course(n, course)
        time.sleep(a.step_s)
        s = log_sample(sample(n, course), "sweep")
        s["obs_reached"] = reached
        rows.append(s)
        if course in (0, 90, 180, 270):
            frame("sweep_nav%d_%03d" % (n, course))
    judged = [s for s in rows if s["judged"]]
    lin = [s for s in judged if s["cdi_err"] is not None]
    res = {"n": len(rows), "obs_reached": sum(s["obs_reached"] for s in rows),
           "side_ok": sum(s["side_ok"] for s in judged),
           "tf_ok": sum(s["tf_ok"] for s in judged), "judged": len(judged),
           "linear": len(lin),
           "worst_cdi_err": max((abs(s["cdi_err"]) for s in lin), default=None)}
    summary["sweeps"]["NAV%d" % n] = res
    step("NAV%d course sweep" % n, res["obs_reached"] == res["n"]
         and res["side_ok"] == res["judged"] and res["tf_ok"] == res["judged"], **res)


def fly_heading(bug):
    w("HEADBUG", round(bug) % 360)


def track(n, course, seconds, phase):
    """HDG on our autopilot, the bug steered by the needle as a pilot would:
    30 deg of intercept at full scale, less as it centres."""
    end = time.time() + seconds
    rows = []
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        cdi = num("NAV%dCDI" % n)
        if cdi == cdi:
            fly_heading(course + max(-30.0, min(30.0, 30.0 * cdi)))
        s = log_sample(sample(n, course), phase)
        rows.append(s)
        time.sleep(2.0)
    tail = [s for s in rows[len(rows) // 2:] if s["judged"]]
    res = {"phase": phase, "course": course, "samples": len(tail),
           "tf_ok": sum(s["tf_ok"] for s in tail),
           "side_ok": sum(s["side_ok"] for s in tail),
           "worst_cdi": max((abs(s["cdi"]) for s in tail), default=None),
           "worst_cdi_err": max((abs(s["cdi_err"]) for s in tail
                                 if s["cdi_err"] is not None), default=None)}
    summary["radials"].append(res)
    return res


# ------------------------------------------------------- the session ----
threading.Thread(target=xlisten, daemon=True).start()
threading.Thread(target=recorder, daemon=True).start()
threading.Thread(target=watch_servos, daemon=True).start()
try:
    if not a.dry:
        st, cl = jload("status.json"), jload("clutch.json")
        if st.get("position") != "ours" or st.get("bridge") != "open":
            fail("the standing service is not flying ours: %s" % st)
        if cl.get("data_age_s") is None or cl["data_age_s"] > 2:
            fail("no X-Plane DATA through the relay: %s" % cl.get("data_age_s"))
    if not until(lambda: all(n in XP for n, _d in XREFS), 30, "X-Plane answers our RREF"):
        fail("X-Plane did not answer: %s" % sorted(set(n for n, _d in XREFS) - set(XP)))
    if not until(lambda: r("LAT") not in ("", "0.0"), 30, "position on the bus"):
        fail("no LAT/LONG on the bus")

    # 1. the settings, in the hold. Both radios on the station first.
    for n in (1, 2):
        w("NAV%dFREQSET" % n, STATION["khz"])
    def on_rzs(n):          # NAVnFREQ is MHz on the bus, NAVnFREQSET kHz
        return abs(num("NAV%dFREQ" % n) * 1000.0 - STATION["khz"]) < 1.0
    tuned = until(lambda: on_rzs(1) and on_rzs(2), 10, "both radios on RZS")
    step("both radios tuned to RZS", tuned, nav1=r("NAV1FREQ"), nav2=r("NAV2FREQ"),
         id1=r("NAV1ID"), id2=r("NAV2ID"))
    before = {n: x(n) for n, _d in XREFS[:7]}
    sync = [  # key, X-Plane's name, the panel's value, the sim's knob value, tolerance
        ("NAV1CRS", "nav1_obs", 88, 120, 0.5),
        ("NAV2CRS", "nav2_obs", 94, 130, 0.5),
        ("HEADBUG", "hdg_dial", 114, 140, 0.6),
        ("ALTSEL", "alt_dial", 9000, 7000, 1.0),
        ("VSSEL", "vvi_dial", 500, -300, 1.0),
        ("IASSEL", "ias_dial", 120, 105, 0.1),
        ("BARO", "baro", 30.12, 29.82, 0.006),
    ]
    for key, name, panel, knob, tol in sync:
        w(key, panel)
        to_sim = until(lambda: abs(adiff(x(name), panel) if "obs" in name or name == "hdg_dial"
                                   else x(name) - panel) <= tol, 30 if key == "HEADBUG" else 5,
                       "%s %s in X-Plane" % (key, panel))
        sim_to = x(name)
        time.sleep(1.0)
        held = abs(num(key) - panel) <= tol
        xset(name, knob)
        back = until(lambda: abs(num(key) - knob) <= tol, 5, "X-Plane's %s %s on the bus"
                     % (name, knob))
        row = {"key": key, "panel": panel, "xplane_after_panel": round(sim_to, 3),
               "to_sim": to_sim, "bus_held": held, "sim_knob": knob,
               "bus_after_knob": num(key), "from_sim": back}
        summary["sync"].append(row)
        say("SYNC", json.dumps(row))
    # The table's values back on, for the flight's start.
    for key, name, panel, _knob, _tol in sync:
        w(key, panel if key != "BARO" else round(before["baro"], 2))
    time.sleep(3.0)
    step("each setting reaches X-Plane and comes back, X-Plane's autopilot off",
         all(s["to_sim"] and s["bus_held"] and s["from_sim"] for s in summary["sync"])
         and summary["ap_never_on"], table={s["key"]: (s["panel"], s["xplane_after_panel"])
                                             for s in summary["sync"]})
    json.dump(summary["sync"], open(os.path.join(OUT, "sync.json"), "w"), indent=1)
    w("NAVSRC", 0)
    time.sleep(1.0)
    frame("hold_table")

    open(os.path.join(OUT, "READY"), "w").write(json.dumps(
        {k: r(k) for k in ("APCAPS", "ALT", "HEAD", "IAS", "LAT", "LONG", "NAV1CRS",
                           "NAV2CRS", "HEADBUG")}))
    say("READY: release the bench hold, then touch", GO)
    while not os.path.exists(GO):
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        time.sleep(0.2)
    say("GO")

    # 2. our autopilot flies: AP, HDG toward the station, ALT
    if not a.dry:
        threading.Thread(target=hand_on_throttle, daemon=True).start()
        until(lambda: abs(num("VS")) > 50 or num("IAS") > 0, 15, "the sim runs")
        fly_heading(num("VOR1BRG") if num("VOR1BRG") == num("VOR1BRG") else num("HEAD"))
        w("ALTSEL", int(round(num("ALT") / 100.0) * 100))
        ok = False
        for attempt in range(3):
            until(lambda: "AP" in r("APCAPS").split(","), 6, "AP offered")
            time.sleep(2.0)
            seq = r("APCMD").split()
            NF.q("@wAPCMD;%d AP" % ((int(seq[0]) if seq and seq[0].isdigit() else 0) + 1))
            ok = until(lambda: r("APENG") == "True", 5, "AP engaged")
            if ok or not r("APMSG").startswith("AP "):
                break
        if not ok:
            fail("AP did not engage: %s %s" % (r("APMSG"), r("APCAPS")))
        for verb, key, want in (("HDG", "APLAT", "HDG"), ("ALT", "APVERT", "ALT")):
            seq = r("APCMD").split()
            NF.q("@wAPCMD;%d %s" % (int(seq[0]) + 1, verb))
            until(lambda: r(key) == want, 5, verb)
        step("our autopilot flies HDG and ALT", r("APLAT") == "HDG" and r("APVERT") == "ALT",
             aplat=r("APLAT"), apvert=r("APVERT"))
        time.sleep(5.0)

    # The heading bug again, the sim running: X-Plane's knob steps may not
    # be taken in the pause.
    bug = round(num("HEADBUG")) % 360
    walked = until(lambda: abs(adiff(x("hdg_dial"), bug)) < 0.6, 30,
                   "X-Plane's heading bug at %03d" % bug)
    step("HEADBUG reaches X-Plane in flight", walked, bug=bug, xplane=round(x("hdg_dial"), 1))

    # 3. BARO moves ALT; the geometric height does not
    b0, alt0, talt0 = num("BARO"), num("ALT"), num("GPS1TALT")
    w("BARO", round(b0 + 0.10, 2))
    moved = until(lambda: num("ALT") - alt0 > 70.0, 3, "ALT moved up with BARO")
    alt1, talt1, xb = num("ALT"), num("GPS1TALT"), x("baro")
    step("BARO + 0.10 moves ALT", moved and abs(talt1 - talt0) < 30.0,
         baro=(b0, num("BARO")), xplane_baro=xb, alt=(alt0, alt1), d_alt=round(alt1 - alt0, 1),
         d_talt=round(talt1 - talt0, 1))
    w("BARO", round(b0, 2))
    until(lambda: abs(num("ALT") - alt0) < 40.0, 5, "ALT back")

    # 4. the course through 360 on NAV1, then NAV2, flying at the station
    sweep(1)
    fly_heading(num("VOR1BRG"))
    sweep(2)
    w("NAVSRC", 0)

    # 5. the station crossed: NAV1 on the course in, heading at it
    inbound = int(round(num("VOR1BRG"))) % 360
    set_course(1, inbound)
    set_course(2, inbound)
    flipped, nm_min, t_flip = None, 99.0, None
    end = time.time() + 600
    while time.time() < end and flipped is None:
        fly_heading(num("VOR1BRG") if expect(num("LAT"), num("LONG"), inbound)[3] > 1.0
                    else inbound)
        s = log_sample(sample(1, inbound), "crossing")
        nm_min = min(nm_min, s["nm"])
        if s["tf"] == 2:
            flipped, t_flip = s, s["t"]
        time.sleep(0.5)
    frame("after_crossing")
    summary["crossing"] = {"course": inbound, "min_nm": nm_min, "flip": flipped}
    step("the station crossed: TO goes FROM", flipped is not None and flipped["nm"] < 2.0,
         course=inbound, min_nm=nm_min, flip_nm=flipped and flipped["nm"],
         flip_radial=flipped and flipped["radial"])

    # 6. one radial out (FROM), then its reciprocal back in (TO)
    out = track(1, inbound, a.radial_s, "outbound")
    frame("outbound")
    step("radial %03d outbound: FROM, the needle centred" % inbound,
         out["tf_ok"] == out["samples"] and out["samples"] > 0
         and (out["worst_cdi"] or 1) < 0.5, **out)
    back = (inbound + 180) % 360
    set_course(1, back)
    fly_heading(back)
    if not a.dry:
        until(lambda: abs(adiff(num("HEAD"), back)) < 10.0, 120, "turned inbound")
    inb = track(1, back, a.radial_s, "inbound")
    frame("inbound")
    step("radial %03d inbound (course %03d): TO, the needle centred" % (inbound, back),
         inb["tf_ok"] == inb["samples"] and inb["samples"] > 0
         and (inb["worst_cdi"] or 1) < 0.5, **inb)
    step("X-Plane's autopilot never came on", summary["ap_never_on"])
finally:
    rref(0)
    summary["status"] = jload("status.json")
    say("summary:", json.dumps(summary))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    os._exit(0)
