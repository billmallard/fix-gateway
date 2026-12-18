"""AER-8363 (WIND2) sim-bench logger: the private gateway's wind keys against
X-Plane's own wind, with PFD frames from the private pyEfis.

- Bus: the branch's private fixgw on netfix 3593, twice a second: the wind
  keys, their inputs and gate keys, each with its flags.
- Truth: X-Plane over its own RREF socket (port 49035), 10 Hz: the wind at
  the aircraft (wind_now_direction_degt, true, FROM; wind_now_speed_msc),
  true heading, bank, g_side, sideslip, and the weather mode.
- Wind: 90 s in (after the driver's own setup), every region wind layer is
  written to 270 true at 20 kt with update_immediately, and written again
  whenever the wind at the aircraft is more than 3 kt or 10 deg off it. At
  exit the weather preset is set back to Clear (0), where sessions start.
- Frames (ffmpeg x11grab of Xvfb :26): "straight-N" once the wind is set, the
  bank has stayed under 2 deg for 20 s and HWIND reads good, then each 60 s
  of such flight (up to 4); "turnK-a" when the bank passes 15 deg and HWIND
  reads bad, and "turnK-b" 3 s later (up to three turns); and "p-HHMMSS" every 60 s. Each frame's bus and
  truth go to captures.jsonl.

Stops on ./STOP or after 60 min. Usage: wind.py <xp host> <xp port>
"""
import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(D, "fgw-br", "src"))
from fixgw.netfix import Client  # noqa: E402

XP = (sys.argv[1], int(sys.argv[2]))
DISPLAY = ":26"
BUS_KEYS = ["WINDSPD", "WINDDIR", "HWIND", "XWIND", "HEAD", "TRACKM", "TRACK", "MAGVAR",
            "TAS", "GS", "ROLL", "ALAT"]
TRUTH = ["sim/weather/aircraft/wind_now_direction_degt", "sim/weather/aircraft/wind_now_speed_msc",
         "sim/flightmodel/position/psi", "sim/flightmodel/position/true_phi",
         "sim/flightmodel/forces/g_side", "sim/flightmodel/position/beta",
         "sim/flightmodel/position/magnetic_variation", "sim/weather/region/weather_source",
         "sim/weather/region/weather_preset"]
SHORT = ["wdir", "wspd_ms", "psi", "phi", "gside", "beta", "xpvar", "wx_source", "wx_preset"]
WIND_DIR, WIND_KT = 270.0, 20.0
MS_PER_KT = 0.514444
T0 = time.time()


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def event(text):
    with open(os.path.join(D, "events.log"), "a") as f:
        f.write("%s wind.py %s\n" % (utc(), text))


truth = {}
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 49035))
sock.settimeout(0.5)


def rref(freq):
    for i, path in enumerate(TRUTH):
        sock.sendto(struct.pack("<4sxii400s", b"RREF", freq, i, path.encode()), XP)


def dref(path, value):
    sock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode()), XP)


def receive(stop):
    while not stop.is_set():
        try:
            data, _ = sock.recvfrom(4096)
        except socket.timeout:
            continue
        if data[:4] != b"RREF":
            continue
        body = data[5:]
        for off in range(0, len(body) - 7, 8):
            i, v = struct.unpack("<if", body[off:off + 8])
            if 0 <= i < len(SHORT):
                truth[SHORT[i]] = v
        truth["t"] = time.time()


def set_wind():
    dref("sim/weather/region/update_immediately", 1)
    for i in range(13):
        dref("sim/weather/region/wind_direction_degt[%d]" % i, WIND_DIR)
        dref("sim/weather/region/wind_speed_msc[%d]" % i, WIND_KT * MS_PER_KT)
    event("wrote region wind %03.0f/%.0f kt to all 13 layers" % (WIND_DIR, WIND_KT))


def truth_components():
    """X-Plane's wind against its true heading: (head, cross from right), kt."""
    if "wdir" not in truth or "psi" not in truth:
        return None, None
    spd = truth["wspd_ms"] / MS_PER_KT
    rel = math.radians(truth["wdir"] - truth["psi"])
    return spd * math.cos(rel), spd * math.sin(rel)


def grab(name, bus):
    out = os.path.join(D, "frames", name + ".png")
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-video_size",
                        "1920x1080", "-i", DISPLAY, "-frames:v", "1", out])
    hw, xw = truth_components()
    with open(os.path.join(D, "captures.jsonl"), "a") as f:
        f.write(json.dumps({"utc": utc(), "frame": name, "ok": r.returncode == 0, "bus": bus,
                            "truth": dict(truth), "truth_hw": hw, "truth_xw": xw}) + "\n")


def bad(flags):
    return any(c in flags for c in "obf")


def main():
    os.makedirs(os.path.join(D, "frames"), exist_ok=True)
    stop = threading.Event()
    threading.Thread(target=receive, args=(stop,), daemon=True).start()
    rref(10)
    csv = open(os.path.join(D, "bus.csv"), "a")
    csv.write("utc," + ",".join("%s,%s_f" % (k, k) for k in BUS_KEYS) + "," + ",".join(SHORT)
              + ",truth_hw,truth_xw\n")
    c = None
    wind_set_at = None
    level_since = None
    straight_n, next_straight = 0, 0.0
    turn_n, turn_at, turns = 0, None, 0
    next_periodic = time.time() + 60
    try:
        while time.time() - T0 < 3600 and not os.path.exists(os.path.join(D, "STOP")):
            try:
                if c is None:
                    c = Client("127.0.0.1", 3593)
                    c.connect()
                    time.sleep(1)
                    rref(10)  # again, in case X-Plane was not up for the first
                row = {k: c.read(k) for k in BUS_KEYS}
            except Exception as e:
                event("netfix: %r" % e)
                c = None
                time.sleep(2)
                continue
            bus = {k: [row[k][1], row[k][2]] for k in BUS_KEYS}
            hw, xw = truth_components()
            csv.write(utc() + "," + ",".join("%s,%s" % (bus[k][0], bus[k][1]) for k in BUS_KEYS) + ","
                      + ",".join(str(truth.get(k, "")) for k in SHORT) + ",%s,%s\n" % (hw, xw))
            csv.flush()
            now = time.time()
            live = truth.get("t", 0) > now - 2
            # The wind, from 90 s in, and again whenever it drifts off.
            if live and now - T0 > 90:
                spd = truth.get("wspd_ms", 0) / MS_PER_KT
                ddir = abs((truth.get("wdir", 0) - WIND_DIR + 180) % 360 - 180)
                if (wind_set_at is None or now - wind_set_at > 10) and (abs(spd - WIND_KT) > 3 or ddir > 10):
                    set_wind()
                    wind_set_at = now
            phi = abs(truth.get("phi", 99)) if live else 99
            level_since = (level_since or now) if phi < 2 else None
            hw_bad = bad(bus["HWIND"][1])
            wind_on = live and abs(truth.get("wspd_ms", 0) / MS_PER_KT - WIND_KT) < 3
            if (wind_on and level_since and now - level_since > 20 and not hw_bad
                    and straight_n < 4 and now >= next_straight):
                straight_n += 1
                grab("straight-%d" % straight_n, bus)
                next_straight = now + 60
            # Two frames per turn, for up to three turns at least 120 s apart.
            if phi > 15 and hw_bad and turn_n == 0 and turns < 3:
                turns += 1
                turn_n, turn_at = 1, now
                grab("turn%d-a" % turns, bus)
            if turn_n == 1 and now - turn_at > 3:
                turn_n = 2
                grab("turn%d-b" % turns, bus)
            if turn_n == 2 and phi < 2 and now - turn_at > 120:
                turn_n = 0
            if now >= next_periodic:
                grab("p-" + time.strftime("%H%M%S", time.gmtime()), bus)
                next_periodic = now + 60
            time.sleep(0.5)
    finally:
        rref(0)
        dref("sim/weather/region/weather_preset", 0)
        event("exit: unsubscribed, weather preset set back to Clear (0)")
        stop.set()


if __name__ == "__main__":
    main()
