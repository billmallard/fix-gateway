"""ATTSRC2 (AER-9061, fix-gateway#724): mavlink's HEAD is magnetic, ArduPilot
SITL's true heading plus MAGVAR. Run on the Beelink, in an external-controller
session flown on the standing service (doc/sitl_bench.md, the ``ours``
position), with this branch staged as the bench gateway. XPAPOFF1's driver
(doc/evidence/aer-8977-xpapoff1/drive.py), cut down to a heading read.

The sequence, after GO:

1. Ours engaged: AP, HDG on the current heading, ALT, over netfix, as the
   panel writes APCMD.
2. Three legs, the bug 90 deg right each time after the first. On each, once
   the heading has held within 3 deg of the bug and the wings within 2 deg of
   level for 10 s, 15 s of samples at 5 Hz: the bus's HEAD (with its flags)
   and MAGVAR, and X-Plane's own true heading (psi), magnetic heading
   (mag_psi) and variation, from fresh RREF replies.
3. Ours disconnected.

A leg passes when the median of HEAD - mag_psi is within 2 deg and HEAD's
flags read good at every sample. The median of HEAD - psi is logged beside it:
on dev it was the variation, about -12 deg here (ATTSRC1's xp3).

    drive.py <out> --go-file GO

Writes <out>/drive.log, rref.csv (X-Plane's side, every reply), samples.csv
(the legs' samples) and summary.json; READY when the bench is ready to fly,
FAILED when it is not.
"""
import argparse
import csv
import json
import os
import socket
import statistics
import struct
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--go-file", required=True)
ap.add_argument("--netfix-port", type=int, default=3490)
ap.add_argument("--base", default="~/sitlbench", help="the service's directory")
ap.add_argument("--xplane", default="10.110.10.167", help="the X-Plane machine")
ap.add_argument("--xplane-port", type=int, default=49000)
ap.add_argument("--throttle", type=float, default=0.75,
                help="the pilot's throttle and the mixture's hand, ratio, from GO")
ap.add_argument("--no-service", action="store_true",
                help="dry run: no standing service to check (no clutch, no status)")
ap.add_argument("--tol", type=float, default=2.0,
                help="deg: the most HEAD's median may differ from X-Plane's magnetic heading")
a = ap.parse_args()
OUT = os.path.abspath(a.out)
GO = os.path.abspath(a.go_file)
os.makedirs(OUT, exist_ok=True)
BASE = os.path.expanduser(a.base)
STOP = os.path.join(OUT, "STOP")
T0 = time.time()
LOG = open(os.path.join(OUT, "drive.log"), "a", buffering=1)
XP = (a.xplane, a.xplane_port)


def say(*x):
    line = "%s %7.1f %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), time.time() - T0,
                            " ".join(str(v) for v in x))
    LOG.write(line + "\n")
    print(line, flush=True)


def wrap180(d):
    return ((d + 540.0) % 360.0) - 180.0


# ------------------------------------------------------------- netfix ----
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
            for _ in range(3):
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


def rf(k):
    """(value, flags) as netfix gives them: flags "00000" when all are clear."""
    parts = NF.q("@r" + k).split(";")
    return (parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else "")


def r(k):
    return rf(k)[0]


def num(k):
    try:
        return float(r(k))
    except ValueError:
        return float("nan")


def setting(k, v):
    NF.q("@w%s;%s" % (k, v))
    say("SET: %s = %s" % (k, v))


def press(verb):
    """APCMD as the panel writes it: "<seq> VERB", the seq one past the line."""
    line = r("APCMD").split()
    seq = int(line[0]) + 1 if line and line[0].isdigit() else 1
    NF.q("@wAPCMD;%d %s" % (seq, verb))
    say("PRESS: APCMD %d %s" % (seq, verb))


def jload(name):
    try:
        with open(os.path.join(BASE, name)) as f:
            return json.load(f)
    except Exception:
        return {}


def clutch():
    return None if a.no_service else jload("clutch.json").get("clutch")


# ------------------------------------------------------ X-Plane's side ----
RREF = (
    ("servos_on", "sim/cockpit2/autopilot/servos_on"),
    ("override", "sim/operation/override/override_joystick"),
    ("phi", "sim/flightmodel/position/phi"),
    ("psi", "sim/flightmodel/position/psi"),
    ("psi_mag", "sim/flightmodel/position/mag_psi"),
    ("magvar", "sim/flightmodel/position/magnetic_variation"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("alt", "sim/cockpit2/gauges/indicators/altitude_ft_pilot"),
)
RREF_BASE = 960
XS = {}
XS_T = {}
UDP = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
UDP.bind(("0.0.0.0", 0))
UDP.settimeout(0.2)


def subscribe(freq):
    for i, (_n, d) in enumerate(RREF):
        UDP.sendto(b"RREF\x00" + struct.pack("<ii", freq, RREF_BASE + i)
                   + d.encode().ljust(400, b"\x00"), XP)


def dref(path, value):
    UDP.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode("ascii")), XP)
    say("XPLANE: DREF", path, value)


def rref_reader():
    names = [n for n, _d in RREF]
    with open(os.path.join(OUT, "rref.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + names)
        last_sub = time.time()
        while True:
            if time.time() - last_sub > 5:
                subscribe(10)               # survives a lost subscribe packet
                last_sub = time.time()
            try:
                data, _ = UDP.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if data[:4] != b"RREF":
                continue
            p = data[5:]
            for o in range(0, len(p) - 7, 8):
                i, v = struct.unpack_from("<if", p, o)
                if RREF_BASE <= i < RREF_BASE + len(RREF):
                    XS[names[i - RREF_BASE]] = v
                    XS_T[names[i - RREF_BASE]] = time.time()
            w.writerow([round(time.time() - T0, 2)] + [XS.get(n, "") for n in names])
            f.flush()


def xs(name):
    if time.time() - XS_T.get(name, 0) > 1.0:
        return float("nan")
    return XS[name]


def hand_on_throttle():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    say("THROTTLE: %.2f, mixture 1.0, every second" % a.throttle)
    while True:
        s.sendto(struct.pack("<4sxf500s", b"DREF", a.throttle,
                             b"sim/cockpit2/engine/actuators/throttle_ratio_all"), XP)
        s.sendto(struct.pack("<4sxf500s", b"DREF", 1.0,
                             b"sim/cockpit2/engine/actuators/mixture_ratio_all"), XP)
        time.sleep(1.0)


def state():
    return dict(APENG=r("APENG"), APLAT=r("APLAT"), APVERT=r("APVERT"), APMSG=r("APMSG"),
                HEAD=rf("HEAD"), MAGVAR=rf("MAGVAR"), psi=xs("psi"), psi_mag=xs("psi_mag"),
                phi=xs("phi"), clutch=clutch())


def until(pred, limit, what):
    end = time.time() + limit
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        if pred():
            say("ok:", what, "|", state())
            return True
        time.sleep(0.1)
    say("TIMEOUT:", what, "|", state())
    return False


def steady(pred, hold, limit, what):
    end = time.time() + limit
    since = None
    while time.time() < end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        now = time.time()
        since = (since or now) if pred() else None
        if since is not None and now - since >= hold:
            say("ok:", what, "|", state())
            return True
        time.sleep(0.2)
    say("TIMEOUT:", what, "|", state())
    return False


summary = {"steps": [], "legs": []}


def step(name, ok, **kw):
    summary["steps"].append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("STEP", name, "ok" if ok else "FAILED", kw)
    return ok


def fail(why):
    open(os.path.join(OUT, "FAILED"), "w").write(why + "\n")
    say("FAILED:", why)
    raise SystemExit(why)


SAMPLES = open(os.path.join(OUT, "samples.csv"), "w", newline="")
SW = csv.writer(SAMPLES)
SW.writerow(["leg", "t", "HEAD", "HEAD_flags", "MAGVAR", "MAGVAR_flags",
             "xp_psi", "xp_psi_mag", "xp_magvar", "xp_phi", "head_minus_mag", "head_minus_true"])


def leg(n, bug):
    setting("HEADBUG", bug)
    settled = steady(lambda: abs(wrap180(num("HEAD") - bug)) < 3 and abs(xs("phi")) < 2,
                     10.0, 150, "leg %d: on the bug %d, wings level, 10 s" % (n, bug))
    rows = []
    end = time.time() + 15.0
    while time.time() < end:
        head, hf = rf("HEAD")
        var, vf = rf("MAGVAR")
        psi, mag, xvar, phi = xs("psi"), xs("psi_mag"), xs("magvar"), xs("phi")
        try:
            h = float(head)
        except ValueError:
            h = float("nan")
        row = [n, round(time.time() - T0, 2), head, hf, var, vf, round(psi, 2), round(mag, 2),
               round(xvar, 2), round(phi, 2), round(wrap180(h - mag), 2), round(wrap180(h - psi), 2)]
        SW.writerow(row)
        rows.append(row)
        time.sleep(0.2)
    SAMPLES.flush()
    d_mag = [x[10] for x in rows if x[10] == x[10]]
    d_true = [x[11] for x in rows if x[11] == x[11]]
    flags = sorted({x[3] for x in rows})
    out = dict(leg=n, bug=bug, settled=settled, samples=len(rows),
               head_minus_mag_median=statistics.median(d_mag) if d_mag else None,
               head_minus_mag_max=max((abs(d) for d in d_mag), default=None),
               head_minus_true_median=statistics.median(d_true) if d_true else None,
               head_flags=flags, magvar=sorted({x[4] for x in rows}),
               xp_magvar=sorted({x[8] for x in rows}))
    summary["legs"].append(out)
    ok = (settled and out["head_minus_mag_median"] is not None
          and abs(out["head_minus_mag_median"]) <= a.tol and flags == ["00000"])
    step("leg %d: HEAD is X-Plane's magnetic heading" % n, ok,
         **{k: v for k, v in out.items() if k not in ("leg",)})
    return ok


def ours_off():
    if r("APENG") == "True":
        press("AP")
        until(lambda: r("APENG") == "False", 5, "ours disconnected (cleanup)")


# ------------------------------------------------------- the session ----
threading.Thread(target=rref_reader, daemon=True).start()
subscribe(10)
try:
    if not a.no_service:
        # Right after another session the service is still in its return
        # delay, on the xplane position with SITL down (XPAPOFF1's xp2).
        until(lambda: jload("status.json").get("position") == "ours"
              and jload("status.json").get("bridge") == "open", 240,
              "the standing service flies ours")
        st, cl = jload("status.json"), jload("clutch.json")
        if st.get("position") != "ours" or st.get("bridge") != "open":
            fail("the standing service is not flying ours: %s" % st)
        if cl.get("data_age_s") is None or cl["data_age_s"] > 2:
            fail("no X-Plane DATA through the relay: %s" % cl.get("data_age_s"))
        if clutch() != "out":
            fail("the clutch is in before AP")
    if not until(lambda: xs("psi_mag") == xs("psi_mag"), 60, "X-Plane answers RREF"):
        fail("no RREF replies from X-Plane")
    if r("APENG") == "True":
        fail("ours is engaged before the session")
    open(os.path.join(OUT, "READY"), "w").write(json.dumps(
        dict({k: rf(k) for k in ("APCAPS", "HEAD", "MAGVAR", "ALT", "IAS")},
             psi=xs("psi"), psi_mag=xs("psi_mag"))))
    say("READY: release the bench hold, then touch", GO)
    while not os.path.exists(GO):
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        time.sleep(0.2)
    say("GO")
    threading.Thread(target=hand_on_throttle, daemon=True).start()
    summary["override_at_go"] = xs("override")
    if xs("override") == 1.0:
        dref("sim/operation/override/override_joystick", 0)
    summary["at_go"] = state()

    # 1. Ours engaged, HDG on the current heading, ALT. AP is offered only
    #    once the sim runs (XPAPOFF1's xp1: no altitude datum in the hold).
    if not until(lambda: r("HEAD") != "" and rf("HEAD")[1] == "00000", 30, "HEAD written, good"):
        fail("HEAD is not written good: %s" % (rf("HEAD"),))
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))
    if not until(lambda: "AP" in r("APCAPS").split(","), 60, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))
    ok = False
    for attempt in range(3):
        steady(lambda: "AP" in r("APCAPS").split(","), 2.0, 6, "APCAPS offers AP, steady")
        press("AP")
        ok = until(lambda: r("APENG") == "True", 5, "ours engaged")
        if ok or not r("APMSG").startswith("AP "):
            break
    if not ok:
        fail("ours did not engage: %s" % state())
    press("HDG")
    step("HDG on ours", until(lambda: r("APLAT") == "HDG", 5, "HDG"))
    press("ALT")
    step("ALT on ours", until(lambda: r("APVERT") == "ALT", 5, "ALT"))

    # 2. Three headings, 90 deg apart.
    bug = round(num("HEAD")) % 360
    for n in range(3):
        leg(n + 1, bug)
        bug = (bug + 90) % 360

    # 3. Ours disconnected.
    press("AP")
    step("ours disconnected", until(lambda: r("APENG") == "False", 5, "ours disconnected"),
         src=r("APDISCSRC"))
finally:
    try:
        ours_off()
    except BaseException:
        pass
    subscribe(0)
    SAMPLES.flush()
    summary["passed"] = bool(summary["steps"]) and all(s["ok"] for s in summary["steps"])
    say("summary:", json.dumps({k: v for k, v in summary.items() if k != "at_go"}))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    os._exit(0)
