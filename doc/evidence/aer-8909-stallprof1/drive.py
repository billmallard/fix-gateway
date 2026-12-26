"""STALLPROF1 (AER-8909, fix-gateway#693): a coupled climb short of power on
the Beelink's X-Plane SR22, flown on the standing service (SITLBENCH1), with
the bench's installed aircraft profile (aircraft.ini: IAS.Vs 65, Vs0 60, Vne
205) and no stall_vs_kias in guidance.yaml. The underspeed side should arm from
the profile alone: the minimum is 1.3 x 65 = 84.5 KIAS wings level, and
"Min speed: holding 85 kt" should show on APMSG and the glass.

Before GO it checks what the gateway has: the IAS aux as loaded, and that
connections/guidance.yaml states no stall_vs_kias. The pilot's side writes
only what the glass and the panel write, as drive.py of aer-8757-sitlbench1:
AP, HDG, ALT, then ALT SEL 3,000 ft up and VS SEL --vs, and VS on the Tessera;
the throttle to --short. It waits for the hold, grabs the kiosk, watches the
hold for --hold-s, then the throttle back and ALT. Then the idle cut in ALT
(FHA AP-7's Cat cell asks for both): the throttle to 0, the hold watched and
grabbed again as ALT gives up altitude, power back, and AP (the disconnect).

    drive.py <tree> <out> --go-file GO [--short 0.40] [--vs 700]

Writes <out>/drive.log, keys.csv (5 Hz), summary.json and the frames; READY
when the bench is ready to fly, FAILED when it is not.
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
ap.add_argument("--netfix-port", type=int, default=3490)
ap.add_argument("--base", default="~/sitlbench", help="the service's directory")
ap.add_argument("--xplane", default="10.110.10.167", help="the X-Plane machine")
ap.add_argument("--throttle", type=float, default=0.75,
                help="the pilot's throttle in ALT before the climb, ratio")
ap.add_argument("--short", type=float, default=0.25,
                help="the throttle short of power for the climb, ratio")
ap.add_argument("--vs", type=int, default=700, help="the climb, fpm")
ap.add_argument("--hold-s", type=float, default=120.0, help="seconds to watch the hold")
ap.add_argument("--no-panel", action="store_true",
                help="dry run: APCMD over netfix, as the panel writes it, no frames")
a = ap.parse_args()
OUT = os.path.abspath(a.out)
GO = os.path.abspath(a.go_file)
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.abspath(a.tree), "src"))

BASE = os.path.expanduser(a.base)
STOP = os.path.join(OUT, "STOP")
T0 = time.time()
LOG = open(os.path.join(OUT, "drive.log"), "a", buffering=1)
PANEL_KEYS = {"AP": 5, "HDG": 7, "ALT": 8, "VS": 9}      # tessera/autopilot.yaml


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


HAND = {"throttle": a.throttle}


# sp1 (2026-12-26): a hardware throttle axis on the X-Plane machine wrote 0.586
# every frame, and each throttle_ratio_all write held for one truth sample
# (0.2 s). With override_throttles set, X-Plane takes the engine's throttle
# from ENGN_thro_use and ignores the axis; it is cleared at the end.
OVERRIDE = "sim/operation/override/override_throttles"


def hand_on_throttle():
    """Throttle and mixture to X-Plane once a second, as a pilot holds them;
    HAND["throttle"] is where the hand is."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    say("THROTTLE: %.2f, mixture 1.0, every second, %s 1" % (HAND["throttle"], OVERRIDE))
    while not HAND.get("stop"):
        sock.sendto(dref(OVERRIDE, 1), (a.xplane, 49000))
        sock.sendto(dref("sim/flightmodel/engine/ENGN_thro_use[0]", HAND["throttle"]),
                    (a.xplane, 49000))
        sock.sendto(dref("sim/cockpit2/engine/actuators/throttle_ratio_all", HAND["throttle"]),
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


TABS = {"Map": 1283, "Autopilot": 1558}     # the right panel's tab row, y 13, 1920x1080


def tab(name):
    """The kiosk's right panel to a tab, by a click: APMSG shows on the
    autopilot panel, not on the map. Back to Map after the frame."""
    if a.no_panel:
        return
    env = dict(os.environ, DISPLAY=":0")
    subprocess.run(["xdotool", "mousemove", str(TABS[name]), "13", "click", "1",
                    "mousemove", "960", "540"], env=env)
    say("KIOSK: %s tab" % name)
    time.sleep(1.5)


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


KEYS = ("APENG", "APLAT", "APVERT", "APVERTARM", "APMSG", "APSPD", "APCAPS", "APDISCSRC",
        "ILENG", "ILLAT", "ILVERT", "ILMSG", "APHBEAT", "HEADBUG", "ALTSEL", "VSSEL", "ROLL",
        "PITCH", "HEAD", "TRACK", "ALT", "VS", "IAS", "TAS", "GS", "AOA", "WINDSPD", "WINDDIR",
        "APCMD", "IAS.Vs", "IAS.Vs0", "IAS.Vne")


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


CFG = os.path.expanduser("~/makerplane/fixgw/config")


def stated_stall_speed():
    """Any uncommented stall_vs_kias or nav_floor_vs_kias in the served
    guidance.yaml (and its .custom overlay)."""
    found = []
    for name in ("connections/guidance.yaml", "connections/guidance.yaml.custom"):
        try:
            for line in open(os.path.join(CFG, name)):
                s = line.split("#", 1)[0].strip()
                if s.startswith(("stall_vs_kias", "nav_floor_vs_kias")) and s.split(":", 1)[1].strip():
                    found.append("%s: %s" % (name, s))
        except OSError:
            pass
    return found


# ------------------------------------------------------- the session ----
threading.Thread(target=recorder, daemon=True).start()
try:
    st, cl = jload("status.json"), jload("clutch.json")
    if st.get("position") != "ours" or st.get("bridge") != "open":
        fail("the standing service is not flying ours: %s" % st)
    if cl.get("data_age_s") is None or cl["data_age_s"] > 2:
        fail("no X-Plane DATA through the relay: %s" % cl.get("data_age_s"))
    stated = stated_stall_speed()
    profile = {k: r(k) for k in ("IAS.Vs", "IAS.Vs0", "IAS.Vne")}
    summary["profile"] = dict(profile, stated=stated)
    say("PROFILE:", profile, "| stated in guidance.yaml:", stated or "none")
    if stated:
        fail("guidance.yaml states a stall speed: %s" % stated)
    if not until(lambda: "AP" in r("APCAPS").split(","), 60, "APCAPS offers AP"):
        fail("APCAPS never offered AP (ILCAPS %r, ILMSG %r)" % (r("ILCAPS"), r("ILMSG")))
    if jload("clutch.json").get("clutch") != "out":
        fail("the clutch is in before AP")
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))
    open(os.path.join(OUT, "READY"), "w").write(json.dumps(
        dict({k: r(k) for k in ("APCAPS", "ILCAPS", "ALT", "HEAD", "IAS")}, **profile)))
    say("READY: release the bench hold, then touch", GO)
    while not os.path.exists(GO):
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        time.sleep(0.2)
    say("GO")
    threading.Thread(target=hand_on_throttle, daemon=True).start()
    alt0 = num("ALT")
    until(lambda: abs(num("ALT") - alt0) > 5 or abs(num("VS")) > 50, 15, "the sim runs")
    setting("HEADBUG", round(num("HEAD")) % 360)
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100))

    # 1. AP, HDG, ALT on the Tessera at once (aer-8757-sitlbench1 drive.py, step 1)
    ok = False
    for attempt in range(3):
        if not steady(lambda: "AP" in r("APCAPS").split(","), 2.0, 6, "APCAPS offers AP, steady"):
            say("APCAPS %r, ILCAPS %r, ILMSG %r" % (r("APCAPS"), r("ILCAPS"), r("ILMSG")))
        press("AP")
        ok = until(lambda: r("APENG") == "True" and r("ILENG") == "True", 5, "AP engaged")
        if ok or not r("APMSG").startswith("AP "):
            break
    clutch_in = until(lambda: jload("clutch.json").get("clutch") == "in", 3, "clutch in")
    step("AP on the Tessera: engaged, clutch in", ok and clutch_in, mode=fmode())
    if not (ok and clutch_in):
        fail("AP did not engage after %d presses: %s" % (attempt + 1, fmode()))
    press("HDG")
    step("HDG on the Tessera", until(lambda: r("APLAT") == "HDG", 5, "HDG"), mode=fmode())
    press("ALT")
    step("ALT on the Tessera", until(lambda: r("APVERT") == "ALT", 5, "ALT"), mode=fmode())
    steady(lambda: abs(num("VS")) < 200, 10.0, 60, "level in ALT")
    event("level", ias=num("IAS"), alt=num("ALT"), apspd=r("APSPD"), msg=r("APMSG"))

    # 2. the climb short of power: ALT SEL up, VS SEL, VS on the Tessera, the
    #    throttle back
    setting("ALTSEL", int(round(num("ALT") / 100.0) * 100) + 3000)
    setting("VSSEL", a.vs)
    press("VS")
    step("VS on the Tessera", until(lambda: r("APVERT") == "VS", 5, "VS"), mode=fmode(),
         vssel=r("VSSEL"))
    HAND["throttle"] = a.short
    event("throttle short", throttle=a.short, ias=num("IAS"))
    low = until(lambda: r("APSPD") == "1", 300, "AP MIN SPEED caution (APSPD 1)")
    event("caution", ias=num("IAS"), msg=r("APMSG"))
    held = until(lambda: r("APMSG").startswith("Min speed: holding"), 120, "Min speed on APMSG")
    step("the profile arms the minimum speed", low and held, msg=r("APMSG"), apspd=r("APSPD"),
         ias=num("IAS"), vs=num("VS"), vssel=r("VSSEL"), mode=fmode())
    time.sleep(3)
    frame("min_speed_holding")
    tab("Autopilot")
    frame("min_speed_holding_autopilot_tab")
    tab("Map")
    worst, t_end = num("IAS"), time.time() + a.hold_s
    while time.time() < t_end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        v = num("IAS")
        if v == v:
            worst = min(worst, v)
        time.sleep(0.2)
    step("the hold", True, worst_ias=round(worst, 1), ias=num("IAS"), vs=num("VS"),
         msg=r("APMSG"), mode=r("APVERT"))
    frame("min_speed_after_hold")

    # 3. power back and ALT; then the idle cut in ALT
    HAND["throttle"] = a.throttle
    press("ALT")
    until(lambda: r("APVERT") == "ALT", 5, "ALT")
    until(lambda: r("APSPD") == "0", 120, "the caution clears")
    steady(lambda: abs(num("VS")) < 200, 10.0, 90, "level in ALT")
    alt_idle = num("ALT")
    HAND["throttle"] = 0.0
    event("idle cut in ALT", ias=num("IAS"), alt=alt_idle)
    held = until(lambda: r("APMSG").startswith("Min speed: holding"), 180, "Min speed in ALT")
    step("idle in ALT: the minimum speed held", held, msg=r("APMSG"), apspd=r("APSPD"),
         ias=num("IAS"), mode=r("APVERT"))
    time.sleep(3)
    frame("idle_alt_min_speed")
    tab("Autopilot")
    frame("idle_alt_min_speed_autopilot_tab")
    tab("Map")
    worst, t_end = num("IAS"), time.time() + a.hold_s
    while time.time() < t_end:
        if os.path.exists(STOP):
            raise SystemExit("STOP")
        v = num("IAS")
        if v == v:
            worst = min(worst, v)
        time.sleep(0.2)
    step("the idle hold", True, worst_ias=round(worst, 1), ias=num("IAS"), vs=num("VS"),
         lost_ft=round(alt_idle - num("ALT")), msg=r("APMSG"), mode=r("APVERT"))
    HAND["throttle"] = a.throttle
    time.sleep(15)
    press("AP")
    off_ = until(lambda: r("APENG") == "False", 5, "disconnected")
    out_ = until(lambda: jload("clutch.json").get("clutch") == "out", 3, "clutch out")
    step("AP on the Tessera disconnects, clutch out", off_ and out_, src=r("APDISCSRC"))
finally:
    # The hardware throttle back to the pilot, whatever happened.
    HAND["stop"] = True
    time.sleep(1.2)
    s_ = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for _ in range(3):
        s_.sendto(dref(OVERRIDE, 0), (a.xplane, 49000))
        time.sleep(0.2)
    say("THROTTLE: %s 0 sent" % OVERRIDE)
    summary["clutch"] = jload("clutch.json")
    summary["status"] = jload("status.json")
    say("summary:", json.dumps(summary))
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    os._exit(0)
