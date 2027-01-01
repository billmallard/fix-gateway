"""XPAPOFF1 (AER-8977, fix-gateway#715): X-Plane's own autopilot and flight
director stay off while ours flies. Run on the Beelink, in an
external-controller session flown on the standing service (doc/sitl_bench.md,
the ``ours`` position), with this branch staged as the bench gateway.

The sequence, after GO:

1. X-Plane's own autopilot on, in HDG and ALT, servos and flight director on,
   ours disengaged: the clutch is out and X-Plane's autopilot flies.
2. The question for XPLANE_BEHAVIORS.md: does X-Plane's autopilot move the
   controls while ``override_joystick`` is 1? The override is written here,
   straight to X-Plane, with the yoke held where it is; X-Plane's bug is
   walked 40 deg right, and for 15 s the bank, X-Plane's own flight director
   roll and the yoke ratio X-Plane reads are logged. Then the override is
   cleared, and the same 15 s are logged with X-Plane's autopilot free to
   fly (the control: it banks).
3. Ours engaged: AP, HDG, ALT over netfix, as the panel writes APCMD.
   X-Plane's servos and flight director read off within 3 s.
4. A heading change on ours, HEADBUG 30 deg right: X-Plane's stay off at
   every sample until the heading is within 5 deg of the bug.
5. A sim-side engage while ours flies: X-Plane's ``fdir_on``, then its
   ``servos_on``, pressed here. Each reads off again within 3 s, APMSG says
   so, and ours stays engaged.
6. Ours disconnected (AP while engaged): the clutch out.

    drive.py <out> --go-file GO

Writes <out>/drive.log, rref.csv (X-Plane's side, every reply), keys.csv
(the bus, 5 Hz) and summary.json; READY when the bench is ready to fly,
FAILED when it is not.
"""
import argparse
import csv
import json
import os
import socket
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


def r(k):
    parts = NF.q("@r" + k).split(";")
    return parts[1] if len(parts) > 1 else ""


def num(k):
    try:
        return float(r(k))
    except ValueError:
        return float("nan")


def setting(k, v):
    NF.q("@w%s;%s" % (k, v))
    say("HEAD: %s = %s" % (k, v))


def press(verb):
    """APCMD as the panel writes it: "<seq> VERB", the seq one past the line."""
    before = r("APCMD")
    line = before.split()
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
    ("fd_mode", "sim/cockpit2/autopilot/flight_director_mode"),
    ("hdg_mode", "sim/cockpit2/autopilot/heading_mode"),
    ("hdg_dial", "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot"),
    ("fd_roll", "sim/cockpit2/autopilot/flight_director_roll_deg"),
    ("override", "sim/operation/override/override_joystick"),
    ("yoke_roll", "sim/joystick/yoke_roll_ratio"),
    ("yoke_pitch", "sim/joystick/yoke_pitch_ratio"),
    ("phi", "sim/flightmodel/position/phi"),
    ("psi_mag", "sim/flightmodel/position/mag_psi"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("alt", "sim/cockpit2/gauges/indicators/altitude_ft_pilot"),
)
RREF_BASE = 870
XS = {}
XS_T = {}
UDP = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
UDP.bind(("0.0.0.0", 0))
UDP.settimeout(0.2)


def subscribe(freq):
    for i, (_n, d) in enumerate(RREF):
        UDP.sendto(b"RREF\x00" + struct.pack("<ii", freq, RREF_BASE + i)
                   + d.encode().ljust(400, b"\x00"), XP)


def cmnd(path):
    UDP.sendto(b"CMND\x00" + path.encode("ascii"), XP)
    say("XPLANE: CMND", path)


def dref(path, value, quiet=False):
    UDP.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode("ascii")), XP)
    if not quiet:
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


def xp_on():
    """X-Plane's own: (servos on, flight director on), from fresh replies."""
    return (int(round(xs("servos_on"))) == 1 if xs("servos_on") == xs("servos_on") else None,
            xs("fd_mode") >= 1 if xs("fd_mode") == xs("fd_mode") else None)


def hand_on_throttle():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    say("THROTTLE: %.2f, mixture 1.0, every second" % a.throttle)
    while True:
        s.sendto(struct.pack("<4sxf500s", b"DREF", a.throttle,
                             b"sim/cockpit2/engine/actuators/throttle_ratio_all"), XP)
        s.sendto(struct.pack("<4sxf500s", b"DREF", 1.0,
                             b"sim/cockpit2/engine/actuators/mixture_ratio_all"), XP)
        time.sleep(1.0)


# ----------------------------------------------------------- the bus ----
KEYS = ("APENG", "FDENG", "APLAT", "APVERT", "APMSG", "APCAPS", "APDISCSRC", "ILENG",
        "ILMSG", "HEADBUG", "ALTSEL", "ROLL", "PITCH", "HEAD", "ALT", "VS", "IAS", "APCMD")


def recorder():
    nf = Netfix()
    with open(os.path.join(OUT, "keys.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + list(KEYS) + ["clutch"])
        while True:
            row = [round(time.time() - T0, 2)]
            for k in KEYS:
                parts = nf.q("@r" + k).split(";")
                row.append(parts[1] if len(parts) > 1 else "")
            row.append(clutch())
            w.writerow(row)
            f.flush()
            time.sleep(0.2)


def state():
    return dict(APENG=r("APENG"), APLAT=r("APLAT"), APVERT=r("APVERT"), APMSG=r("APMSG"),
                xp=xp_on(), override=xs("override"), clutch=clutch())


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
        time.sleep(0.1)
    say("TIMEOUT:", what, "|", state())
    return False


summary = {"steps": [], "probe": {}}


def step(name, ok, **kw):
    summary["steps"].append(dict(name=name, ok=bool(ok), t=round(time.time() - T0, 1), **kw))
    say("STEP", name, "ok" if ok else "FAILED", kw)
    return ok


def fail(why):
    open(os.path.join(OUT, "FAILED"), "w").write(why + "\n")
    say("FAILED:", why)
    raise SystemExit(why)


def walk_bug(deg):
    """X-Plane's bug, one knob step per reply (XPB-018, XPB-024)."""
    cmd = "sim/autopilot/heading_up" if deg > 0 else "sim/autopilot/heading_down"
    for _ in range(int(abs(deg))):
        UDP.sendto(b"CMND\x00" + cmd.encode(), XP)
        time.sleep(0.15)
    say("XPLANE: bug walked %+d to %.1f" % (deg, xs("hdg_dial")))


def watch(seconds, label):
    """Bank, X-Plane's FD roll and the yoke X-Plane reads, every 0.5 s."""
    rows = []
    end = time.time() + seconds
    while time.time() < end:
        rows.append(dict(t=round(time.time() - T0, 1), phi=round(xs("phi"), 2),
                         fd_roll=round(xs("fd_roll"), 2), yoke_roll=round(xs("yoke_roll"), 3),
                         override=xs("override"), servos=xs("servos_on"),
                         hdg=round(xs("psi_mag"), 1)))
        time.sleep(0.5)
    phis = [x["phi"] for x in rows if x["phi"] == x["phi"]]
    out = dict(rows=rows, max_abs_phi=max((abs(p) for p in phis), default=None),
               phi_start=phis[0] if phis else None, phi_end=phis[-1] if phis else None)
    say("WATCH", label, {k: v for k, v in out.items() if k != "rows"})
    return out


def ours_off_then_stop():
    if r("APENG") == "True":
        press("AP")
        until(lambda: r("APENG") == "False", 5, "ours disconnected (cleanup)")


# ------------------------------------------------------- the session ----
threading.Thread(target=rref_reader, daemon=True).start()
subscribe(10)
threading.Thread(target=recorder, daemon=True).start()
try:
    if not a.no_service:
        # Right after another session the service is still in its return
        # delay, on the xplane position with SITL down (xp2): wait for it.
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
    if not until(lambda: None not in xp_on(), 60, "X-Plane answers RREF"):
        fail("no RREF replies from X-Plane")
    # AP is not waited for here: in the paused hold the inner loop has no
    # altitude datum yet (ILMSG "No altitude datum yet", xp1), so AP is
    # offered only once the sim runs. It is waited for before step 3.
    if r("APENG") == "True":
        fail("ours is engaged before the session")
    open(os.path.join(OUT, "READY"), "w").write(json.dumps(
        dict({k: r(k) for k in ("APCAPS", "ILCAPS", "ALT", "HEAD", "IAS")}, xp=xp_on())))
    say("READY: release the bench hold, then touch", GO)
    while not os.path.exists(GO):
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        time.sleep(0.2)
    say("GO")
    threading.Thread(target=hand_on_throttle, daemon=True).start()
    # xp1 found override_joystick at 1 with the clutch out: logged, then
    # cleared, so X-Plane's own autopilot starts from the pilot's yoke.
    summary["override_at_go"] = xs("override")
    say("override_joystick at GO:", xs("override"))
    dref("sim/operation/override/override_joystick", 0)
    until(lambda: xs("override") == 0.0, 3, "override_joystick reads 0 at GO")

    # 1. X-Plane's own autopilot flies: bug on the heading, HDG and ALT, FD on.
    #    Nobody else flies the SR22 at the release, so at once.
    walk_bug(((xs("psi_mag") - xs("hdg_dial") + 540.0) % 360.0) - 180.0)
    cmnd("sim/autopilot/fdir_on")
    cmnd("sim/autopilot/servos_on")
    time.sleep(0.5)
    cmnd("sim/autopilot/heading")
    cmnd("sim/autopilot/altitude_hold")
    on = steady(lambda: xp_on() == (True, True), 3.0, 15, "X-Plane's servos and FD on")
    step("X-Plane's own autopilot and FD on, ours off", on and r("APENG") == "False",
         hdg_mode=xs("hdg_mode"), clutch=clutch())
    if not on:
        fail("X-Plane's own autopilot did not come on")
    time.sleep(5)

    # 2. The override probe. The yoke X-Plane reads is held where it is.
    held = (xs("yoke_roll"), xs("yoke_pitch"))
    hold = {"on": True}

    def override_hand():
        while hold["on"]:
            dref("sim/operation/override/override_joystick", 1, quiet=True)
            dref("sim/joystick/yoke_roll_ratio", 0.0, quiet=True)
            dref("sim/joystick/yoke_pitch_ratio", held[1], quiet=True)
            time.sleep(0.1)
        dref("sim/operation/override/override_joystick", 0)

    threading.Thread(target=override_hand, daemon=True).start()
    until(lambda: xs("override") == 1.0, 3, "override_joystick reads 1")
    walk_bug(40)
    summary["probe"]["override_1"] = watch(15.0, "override 1, bug 40 right")
    hold["on"] = False
    until(lambda: xs("override") == 0.0, 3, "override_joystick reads 0")
    summary["probe"]["override_0"] = watch(15.0, "override 0, X-Plane's free to fly")
    summary["probe"]["held_yoke"] = held
    step("override probe logged", True,
         o1_max_phi=summary["probe"]["override_1"]["max_abs_phi"],
         o0_max_phi=summary["probe"]["override_0"]["max_abs_phi"])
    # Level the wings on X-Plane's own before ours takes over.
    walk_bug(((xs("psi_mag") - xs("hdg_dial") + 540.0) % 360.0) - 180.0)
    until(lambda: abs(xs("phi")) < 5, 30, "wings near level")
    if xp_on() != (True, True):
        cmnd("sim/autopilot/fdir_on")
        cmnd("sim/autopilot/servos_on")
        until(lambda: xp_on() == (True, True), 5, "X-Plane's on again")

    # 3. Ours engaged, X-Plane's on: both go off within 3 s.
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))
    if not until(lambda: "AP" in r("APCAPS").split(","), 60, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))
    xp_before = xp_on()
    ok = False
    for attempt in range(3):
        steady(lambda: "AP" in r("APCAPS").split(","), 2.0, 6, "APCAPS offers AP, steady")
        press("AP")
        ok = until(lambda: r("APENG") == "True", 5, "ours engaged")
        if ok or not r("APMSG").startswith("AP "):
            break
    if not ok:
        fail("ours did not engage: %s" % state())
    t_eng = time.time()
    off = until(lambda: xp_on() == (False, False), 3, "X-Plane's servos and FD off")
    step("engaging ours puts X-Plane's servos and FD off", off, before=xp_before,
         after=xp_on(), s=round(time.time() - t_eng, 2), apmsg=r("APMSG"))
    press("HDG")
    step("HDG on ours", until(lambda: r("APLAT") == "HDG", 5, "HDG"))
    press("ALT")
    step("ALT on ours", until(lambda: r("APVERT") == "ALT", 5, "ALT"))
    time.sleep(5)

    # 4. A heading change on ours: X-Plane's stay off at every sample.
    bug = round(num("HEAD") + 30.0) % 360
    setting("HEADBUG", bug)
    seen_on, n = [], 0
    end = time.time() + 120
    while time.time() < end:
        n += 1
        if xp_on() != (False, False):
            seen_on.append((round(time.time() - T0, 1), xp_on()))
        d = abs(((num("HEAD") - bug + 540.0) % 360.0) - 180.0)
        if d < 5:
            break
        time.sleep(0.2)
    step("X-Plane's stay off through a heading change", not seen_on and d < 5,
         samples=n, on=seen_on[:10], head=num("HEAD"), bug=bug, aplat=r("APLAT"))
    time.sleep(5)

    # 5. A sim-side engage while ours flies.
    for cmd, what in (("sim/autopilot/fdir_on", "FD"), ("sim/autopilot/servos_on", "AP")):
        cmnd(cmd)
        came = until(lambda: xp_on() != (False, False), 2, "X-Plane's %s came on" % what)
        t = time.time()
        back = until(lambda: xp_on() == (False, False), 3, "X-Plane's off again")
        # Each its own text: the FD's message is still on APMSG for the AP's.
        said = until(lambda: r("APMSG").startswith("X-Plane's own %s" % what), 3,
                     "APMSG says so")
        step("sim-side %s while ours flies: off again, said" % what,
             came and back and said and r("APENG") == "True",
             s=round(time.time() - t, 2), apmsg=r("APMSG"), apeng=r("APENG"))
        time.sleep(5)

    # 6. Ours disconnected.
    press("AP")
    dis = until(lambda: r("APENG") == "False", 5, "ours disconnected")
    out = a.no_service or until(lambda: clutch() == "out", 3, "clutch out")
    step("ours disconnected, clutch out", dis and out, src=r("APDISCSRC"))
finally:
    try:
        ours_off_then_stop()
    except BaseException:
        pass
    subscribe(0)
    summary["xp_final"] = xp_on()
    say("summary:", json.dumps({k: v for k, v in summary.items() if k != "probe"}))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    os._exit(0)
