"""AER-8478 (GLIDE3) sim-bench kit: fly an engine-out glide in X-Plane and log
the private gateway's glide keys against X-Plane's own state.

It is the external controller of an xplane-bench session. X-Plane's
autopilot is off and the throttle hold released, so this script flies the
aircraft through X-Plane's own autopilot with UDP DREF and CMND packets, as
the AER-8181 kit wrote its failure:

  ready  (sim paused, before GO): set the wind, couple HDG and ALT hold,
         throttle 0.75; write READY. orchestrate.sh then releases the
         session and writes GO.
  cruise 30 s level on the air-start heading.
  away   turn right 90 deg, under power, level; then 30 s straight.
  cut    engine failed (rel_engfai0 = 6), throttle idle. VS mode, and the
         descent rate trimmed every 0.5 s for 95 KIAS (IAS.Vg). 45 s straight.
  turn   toward KSMX: the bug walked to its bearing, the shorter way.
  glide  then a constant true track (the bearing at the turn's end, the bug
         corrected for drift), until the height above the terrain (the
         branch's own TerrainSampler, the plugin's tiles) is 1,000 ft: the
         ARRIVAL mark. 5 s on.
  power  failure cleared, mixture rich, full throttle, climb at 100 KIAS to
         9,000 ft in a slow spiral round the field, then level 20 s.
  If 14 min or more of the session remain, the cycle repeats from "away".

Guards of its own: under 82 KIAS the descent is steepened at once; with the
engine failed and under 700 ft above X-Plane's ground, power comes back.

Logs (in --dir): events.log (phases, UTC), bus.csv (2 Hz: every GLD* key
with its netfix flags, the inputs, and the truth), marks.jsonl (the cut, the
turn, ARRIVAL, each with the bus and the truth at that instant).

Stops on ./STOP or after 60 min. At exit the weather preset goes back to
Clear (0), the failure is cleared and RREF is unsubscribed.
Usage: glide_fly.py <xp host> <xp port> [--dry]
"""
import json
import os
import socket
import struct
import sys
import threading
import time

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(D, "fgw-br", "src"))
import numpy as np  # noqa: E402
from fixgw import geo  # noqa: E402
from fixgw.netfix import Client  # noqa: E402
from fixgw.plugins.glide.packs import TerrainSampler  # noqa: E402

XP = (sys.argv[1], int(sys.argv[2]))
DRY = "--dry" in sys.argv
KSMX = (34.89892, -120.45758, 261.0)       # lat, lon, field elevation ft (NASR pack)
WIND_FROM, WIND_KT = 120.0, 15.0           # true; a tailwind toward KSMX
VG, VY, CRUISE_ALT = 95.0, 100.0, 9000.0     # VG = IAS.Vg on the private gateway
ARRIVAL_FT = 1000.0
MS_PER_KT = 0.514444
FT_PER_M = 3.28084
T0 = time.time()

RREFS = [
    ("lat", "sim/flightmodel/position/latitude"),
    ("lon", "sim/flightmodel/position/longitude"),
    ("elev_m", "sim/flightmodel/position/elevation"),
    ("agl_m", "sim/flightmodel/position/y_agl"),
    ("ias", "sim/flightmodel/position/indicated_airspeed"),
    ("tas_ms", "sim/flightmodel/position/true_airspeed"),
    ("gs_ms", "sim/flightmodel/position/groundspeed"),
    ("psi", "sim/flightmodel/position/psi"),
    ("hpath", "sim/flightmodel/position/hpath"),
    ("phi", "sim/flightmodel/position/true_phi"),
    ("vs_fpm", "sim/flightmodel/position/vh_ind_fpm"),
    ("xpvar", "sim/flightmodel/position/magnetic_variation"),
    ("wdir", "sim/weather/aircraft/wind_now_direction_degt"),
    ("wspd_ms", "sim/weather/aircraft/wind_now_speed_msc"),
    ("rpm", "sim/cockpit2/engine/indicators/engine_speed_rpm[0]"),
    ("engfail", "sim/operation/failures/rel_engfai0"),
    ("servos", "sim/cockpit2/autopilot/servos_on"),
    ("hmode", "sim/cockpit2/autopilot/heading_mode"),
    ("alt_status", "sim/cockpit2/autopilot/altitude_hold_status"),
    ("vvi_dial", "sim/cockpit2/autopilot/vvi_dial_fpm"),
    ("paused", "sim/time/paused"),
    ("oat", "sim/cockpit2/temperature/outside_air_temp_degc"),
]
NAMES = [n for n, _ in RREFS]
BUS_KEYS = (["GLDSTAT"] + ["GLDRNG%d" % i for i in range(1, 37)] + ["GLDAPTCNT"]
            + ["GLDAPT%s%d" % (f, j) for j in range(1, 6) for f in ("", "BRG", "DIS", "ARR", "RWY")]
            + ["LAT", "LONG", "TRACK", "TALT", "DALT", "MAGVAR", "WINDSPD", "WINDDIR", "TAS",
               "IAS", "ROLL", "ALAT", "OAT", "PALT"])

truth = {}
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 49035))
sock.settimeout(0.5)
terrain = TerrainSampler()
terrain.refresh()


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def event(text, **kw):
    line = "%s glide_fly %s%s" % (utc(), text, (" " + json.dumps(kw)) if kw else "")
    with open(os.path.join(D, "events.log"), "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def rref(freq):
    for i, (_, path) in enumerate(RREFS):
        sock.sendto(struct.pack("<4sxii400s", b"RREF", freq, i, path.encode()), XP)


def dref(path, value):
    sock.sendto(struct.pack("<4sxf500s", b"DREF", float(value), path.encode()), XP)


def cmnd(path):
    sock.sendto(struct.pack("<4sx500s", b"CMND", path.encode()), XP)


def receive(stop):
    while not stop.is_set():
        try:
            data, _ = sock.recvfrom(8192)
        except socket.timeout:
            continue
        if data[:4] != b"RREF":
            continue
        body = data[5:]
        for off in range(0, len(body) - 7, 8):
            i, v = struct.unpack("<if", body[off:off + 8])
            if 0 <= i < len(NAMES):
                truth[NAMES[i]] = v
        truth["t"] = time.time()


def live():
    return truth.get("t", 0) > time.time() - 2


def terrain_ft(lat, lon):
    return float(terrain(np.array([lat]), np.array([lon]))[0])


def height_above_terrain():
    t = terrain_ft(truth["lat"], truth["lon"])
    return truth["elev_m"] * FT_PER_M - t, t


def mag(true_deg):
    # X-Plane's magnetic_variation is east-negative, as MAGVAR: MAG = TRUE + VAR.
    return (true_deg + truth.get("xpvar", 0.0)) % 360


def set_wind():
    dref("sim/weather/region/update_immediately", 1)
    for i in range(13):
        dref("sim/weather/region/wind_direction_degt[%d]" % i, WIND_FROM)
        dref("sim/weather/region/wind_speed_msc[%d]" % i, WIND_KT * MS_PER_KT)
    event("wind written", from_true=WIND_FROM, kt=WIND_KT)


class Bus:
    def __init__(self):
        self.c = None
        self.row = {}

    def read(self):
        try:
            if self.c is None:
                self.c = Client("127.0.0.1", 3593)
                self.c.connect()
            self.row = {k: self.c.read(k) for k in BUS_KEYS}
        except Exception as e:
            event("netfix: %r" % (e,))
            self.c = None
        return self.row

    def compact(self):
        return {k: [v[1], v[2]] for k, v in self.row.items()}


class Pilot:
    """X-Plane's autopilot, driven from outside: the bug, ALT hold, VS."""

    def __init__(self):
        self.vvi = 0.0
        self.mode = None
        self.target = None
        self.last_ias = None

    def bug(self, hdg_mag):
        dref("xpbench/ap/bug_target", hdg_mag % 360)

    def couple(self, hdg_mag):
        cmnd("sim/autopilot/servos_on")
        cmnd("sim/autopilot/heading_sync")
        self.bug(hdg_mag)
        if truth.get("hmode") != 1:
            cmnd("sim/autopilot/heading")

    def level(self, alt_ft):
        dref("sim/cockpit2/autopilot/altitude_dial_ft", alt_ft)
        if truth.get("alt_status") != 2:
            cmnd("sim/autopilot/altitude_hold")
        self.mode, self.target = "level", None

    def vs(self, fpm, dial_ft, speed_kias):
        # alt_vs engages VS at the current rate, so the rate goes after it
        # (xpbench session.goto_alt). The dial is where it would capture.
        dref("sim/cockpit2/autopilot/altitude_dial_ft", dial_ft)
        cmnd("sim/autopilot/alt_vs")
        time.sleep(0.5)
        self.vvi = float(fpm)
        dref("sim/cockpit2/autopilot/vvi_dial_fpm", self.vvi)
        self.mode, self.target = "vs", speed_kias

    def trim_speed(self, dt):
        """Pitch for speed, damped: too fast or speeding up, raise the rate;
        too slow or slowing, lower it. At most 150 fpm a step. Run 2
        (session 7f79b4747a89) used 25 fpm per kt per s with no damping and
        swung 95 -> 78 KIAS into the bench's low-airspeed guard."""
        if self.mode != "vs" or self.target is None:
            return
        ias = truth["ias"]
        rate = (ias - self.last_ias) / dt if self.last_ias is not None and dt > 0 else 0.0
        self.last_ias = ias
        err = ias - self.target
        step = max(-150.0, min(150.0, dt * (8.0 * err + 40.0 * rate)))
        self.vvi = max(-2500.0, min(1200.0, self.vvi + step))
        if ias < self.target - 6.0:
            self.vvi = min(self.vvi, -1800.0)
        dref("sim/cockpit2/autopilot/vvi_dial_fpm", self.vvi)

    def track(self, trk_true):
        """Hold a true track: the bug corrected by the drift angle."""
        wca = (truth["hpath"] - truth["psi"] + 540) % 360 - 180
        self.bug(mag(trk_true - wca))


def engine(on):
    if on:
        dref("sim/operation/failures/rel_engfai0", 0)
        dref("sim/cockpit2/engine/actuators/mixture_ratio_all", 1.0)
        dref("sim/cockpit2/engine/actuators/throttle_ratio_all", 1.0)
    else:
        dref("sim/cockpit2/engine/actuators/throttle_ratio_all", 0.0)
        dref("sim/operation/failures/rel_engfai0", 6)


def turning():
    return abs(truth.get("phi", 0.0)) > 3.0


def brg_to_ksmx():
    return geo.bearing_deg(truth["lat"], truth["lon"], KSMX[0], KSMX[1])


def main():
    stop = threading.Event()
    threading.Thread(target=receive, args=(stop,), daemon=True).start()
    rref(10)
    bus, pilot = Bus(), Pilot()
    csv = open(os.path.join(D, "bus.csv"), "a")
    csv.write("utc,t,phase,hat_ft,terrain_ft," + ",".join("%s,%s_f" % (k, k) for k in BUS_KEYS)
              + "," + ",".join(NAMES) + "\n")
    phase, since, cycle = "wait", time.time(), 0
    trk_hold = None
    last_log = last_trim = 0.0
    wind_at = None
    restart_at = 0.0

    def mark(name, **kw):
        hat = height_above_terrain() if live() else (None, None)
        with open(os.path.join(D, "marks.jsonl"), "a") as f:
            f.write(json.dumps({"utc": utc(), "t": round(time.time() - T0, 2), "mark": name,
                                "cycle": cycle, "hat_ft": hat[0], "terrain_ft": hat[1],
                                "truth": dict(truth), "bus": bus.compact(), **kw}) + "\n")
        event("mark " + name, cycle=cycle, hat_ft=hat[0])

    def go(new):
        nonlocal phase, since
        event("phase %s -> %s" % (phase, new), cycle=cycle,
              alt_ft=round(truth.get("elev_m", 0) * FT_PER_M), ias=round(truth.get("ias", 0)))
        phase, since = new, time.time()

    try:
        while time.time() - T0 < 3600 and not os.path.exists(os.path.join(D, "STOP")):
            time.sleep(0.1)
            now = time.time()
            if now - last_log >= 0.5:
                last_log = now
                bus.read()
                hat, ter = height_above_terrain() if live() else (None, None)
                row = bus.row
                csv.write("%s,%.2f,%s,%s,%s," % (utc(), now - T0, phase, hat, ter)
                          + ",".join("%s,%s" % (row[k][1], row[k][2]) if k in row else ","
                                     for k in BUS_KEYS)
                          + "," + ",".join(str(truth.get(n, "")) for n in NAMES) + "\n")
                csv.flush()
            if not live():
                if now - T0 > 5 and int(now - T0) % 10 == 0:
                    rref(10)
                continue
            if now - last_trim >= 0.5:
                pilot.trim_speed(now - last_trim if last_trim else 0.5)
                last_trim = now
            # The wind, and again whenever X-Plane's drifts off it.
            spd = truth.get("wspd_ms", 0) / MS_PER_KT
            ddir = abs((truth.get("wdir", 0) - WIND_FROM + 180) % 360 - 180)
            if (wind_at is None or now - wind_at > 10) and (abs(spd - WIND_KT) > 3 or ddir > 10):
                set_wind()
                wind_at = now
            el = now - since
            hat, _ = height_above_terrain()
            agl_xp = truth.get("agl_m", 1e9) * FT_PER_M

            if phase == "wait":
                pilot.couple(mag(truth["psi"]))
                pilot.level(round(truth["elev_m"] * FT_PER_M / 100) * 100)
                dref("sim/cockpit2/engine/actuators/throttle_ratio_all", 0.75)
                with open(os.path.join(D, "READY"), "w") as f:
                    f.write(json.dumps({"utc": utc(), "truth": dict(truth)}))
                go("ready")
            elif phase == "ready":
                if DRY or os.path.exists(os.path.join(D, "GO")):
                    pilot.couple(mag(truth["psi"]))
                    go("cruise")
            elif phase == "cruise" and el > 30:
                trk_hold = None
                pilot.bug(mag(truth["psi"] + 90))
                go("away")
            elif phase == "away":
                if el > 15 and not turning() and trk_hold is None:
                    trk_hold = truth["hpath"]
                    since = now
                    event("away: straight", trk=round(trk_hold))
                elif trk_hold is not None and el > 30:
                    pilot.track(trk_hold)
                    engine(False)
                    pilot.vs(-1000, 0, VG)
                    mark("cut")
                    go("cut")
            elif phase == "cut":
                pilot.track(trk_hold)
                if el > 45:
                    b = brg_to_ksmx()
                    pilot.bug(mag(b))
                    mark("turn", brg_ksmx=b)
                    go("turn")
            elif phase == "turn":
                pilot.bug(mag(brg_to_ksmx()))
                if el > 8 and not turning():
                    trk_hold = brg_to_ksmx()
                    mark("turned", trk=trk_hold)
                    go("glide")
            elif phase == "glide":
                pilot.track(trk_hold)
                if hat <= ARRIVAL_FT:
                    mark("ARRIVAL", trk=trk_hold)
                    go("arrived")
            elif phase == "arrived" and el > 5:
                engine(True)
                pilot.vs(700, CRUISE_ALT, VY)
                mark("power")
                go("climb")
            elif phase == "climb":
                # Orbit the field while climbing: 85 deg off the bearing to
                # it is a slow inward spiral, so the next cut starts within
                # a few miles of KSMX.
                pilot.bug(mag(brg_to_ksmx() - 85))
                if truth["elev_m"] * FT_PER_M >= CRUISE_ALT - 100:
                    pilot.level(CRUISE_ALT)
                    go("level")
                elif el > 20 and truth.get("rpm", 0) < 1000 and now - restart_at > 15:
                    restart_at = now
                    engine(True)
                    cmnd("sim/starters/engage_starter_1")
                    event("engine not running: restart tried", rpm=truth.get("rpm"))
            elif phase == "level" and el > 20:
                left = 2100 - (now - T0)
                if left >= 14 * 60:
                    cycle += 1
                    trk_hold = None
                    pilot.bug(mag(truth["psi"] + 90))
                    go("away")
                else:
                    go("done")
            # Guard: engine out and low over X-Plane's ground: power back.
            if phase in ("cut", "turn", "glide", "arrived") and agl_xp < 700:
                event("guard: under 700 ft AGL with the engine out: power", agl=round(agl_xp))
                engine(True)
                pilot.vs(700, CRUISE_ALT, VY)
                mark("guard")
                go("climb")
    finally:
        dref("sim/operation/failures/rel_engfai0", 0)
        rref(0)
        dref("sim/weather/region/weather_preset", 0)
        event("exit: failure cleared, unsubscribed, weather preset Clear (0)")
        stop.set()


if __name__ == "__main__":
    main()
