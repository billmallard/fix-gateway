#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI (fix-gateway#620): ArduPlane SITL as the inner loop, headless, on
#  its own plane model. After SITLAP1's kit (doc/evidence/aer-8434-sitlap1).
#  FGCCI2 (fix-gateway#629): with the guidance computer on it.
#
"""ArduPlane SITL behind the real MAVLink plugin, as a sequence bus.

``SitlBus(out, cache)`` does, in order:

1. Fetch the pinned SITL build and parameters (``pins.json``) into ``cache``
   and check each against its sha256. A mismatch stops the run.
2. Start SITL headless on its own plane model, and the AFC7 pty bridge
   (``tools/mavlink_sitl/bridge.py``) for the plugin's serial port, paused,
   so the plugin's link opens on live data rather than a backlog.
3. Open a second MAVLink link as the pilot (source system 255: ArduPlane
   ignores an RC override from any other). The pilot arms, takes off to
   400 m (``takeoff_m``) on ArduPlane's own throttle, then takes the lever: the throttle
   output becomes a pass-through of the pilot's (``SERVO3_FUNCTION`` 1),
   held at ``throttle`` percent, and the pilot flies FBWA until level.
4. Start the gateway in this process: the database, and the MAVLink plugin
   with ``inner_loop: true`` and no sensor keys of its own. The EFIS's keys
   (``ROLL``, ``PITCH``, ``TRACK``, ``HEAD``, ``MAGVAR``, ``ALT``, ``VS``,
   ``IAS``, ``TAS``, ``BARO``) are written from the pilot link's messages, by
   a writer that is not the inner loop, as the EFIS's own sensors would be.
   With ``guidance=True`` the guidance plugin starts beside it (FGCCI2).

From then on the sequence's only path to the autopilot is ``ILCMD``, or with
the guidance computer ``APCMD`` and the pilot's settings. The pilot link
sends nothing but the held throttle, and, with the autopilot off, the stick
(``pilot_bank``: FBWA, the hand-flown wing-leveller, with the stick right).

Writes ``<out>/sitl/`` (SITL's log), ``<out>/fc.tlog`` and ``gcs.tlog`` (both
sides of the plugin's link), ``<out>/gateway.log`` and ``<out>/keys.csv``
(every interface and EFIS key at 5 Hz).
"""
import csv
import hashlib
import json
import logging
import math
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.dirname(os.path.dirname(HERE))
BRIDGE = os.path.join(TREE, "tools", "mavlink_sitl", "bridge.py")
PINS = os.path.join(HERE, "pins.json")
PARAMS = os.path.join(HERE, "inner_loop.parm")
HOME = "34.4258,-119.8403,3,250"        # KSBA, as AFC7 and SITLAP1

KEYS = ("ILCMD", "ILENG", "ILLAT", "ILVERT", "ILROLL", "ILPITCH", "ILCAPS", "ILMSG",
        "ILAROLL", "ILAPITCH", "ILDATUM", "ILPEFF", "ILMON",
        "ROLL", "PITCH", "TRACK", "HEAD", "ALT", "VS", "IAS")
GUIDANCE_KEYS = ("APCMD", "HEADBUG", "ALTSEL", "VSSEL", "APENG", "APLAT", "APVERT",
                 "APVERTARM", "APALTCAP", "APALTREF", "APCAPS", "APMSG", "APDISC",
                 "APDISCSRC", "FDROLL", "FDPITCH")
# FGCMON: recorded on every run, the guidance computer in the bus or the sequence.
MONITOR_KEYS = ("APCMD", "APENG", "APLAT", "APVERT", "APMSG", "APMISTRK", "APMISCMP",
                "APLIMIT", "APHBEAT", "APSPD", "APTRIM", "GS", "TAS", "ALTSEL", "VSSEL", "APALTREF")
STICK_RIGHT = 1900      # the pilot's roll stick, PWM: FBWA banks right


class HarnessError(Exception):
    """The harness could not set up its airplane: the run is VOID."""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(cache, say=print):
    """The pinned files in ``cache``, each checked by hash: {name: path}."""
    with open(PINS) as f:
        pins = json.load(f)["files"]
    os.makedirs(cache, exist_ok=True)
    paths = {}
    for name, pin in pins.items():
        path = os.path.join(cache, name)
        if not (os.path.exists(path) and sha256(path) == pin["sha256"]):
            say("fetch %s" % pin["url"])
            tmp = path + ".part"
            with urllib.request.urlopen(pin["url"], timeout=120) as r, open(tmp, "wb") as f:
                while True:
                    block = r.read(1 << 20)
                    if not block:
                        break
                    f.write(block)
            got = sha256(tmp)
            if got != pin["sha256"]:
                os.remove(tmp)
                raise HarnessError("%s: sha256 %s, pinned %s" % (name, got, pin["sha256"]))
            os.replace(tmp, path)
        os.chmod(path, pin["mode"])
        say("%s sha256 %s (pinned)" % (name, pin["sha256"]))
        paths[name] = path
    return paths


class SitlBus:
    name = "the MAVLink role on ArduPlane SITL"
    simulated = True        # the conformance suite's SIM section: SITL's plane model
    # The conformance suite's slack on each time limit: ILENG follows
    # ArduPlane's mode only as its 1 Hz heartbeat reports it.
    latency_s = 1.5

    def __init__(self, out, cache, instance=12, throttle=50.0, guidance=False, takeoff_m=400):
        self.out = os.path.abspath(out)
        os.makedirs(self.out, exist_ok=True)
        self.t0 = time.monotonic()
        self.lines = []
        self._log = open(os.path.join(self.out, "session.log"), "a", buffering=1)
        self.procs = []
        self.plugins = []
        self.st = {}
        self.lock = threading.Lock()
        self.gateway_up = False
        self.closing = False
        self.pilot = None
        self.bias = {}          # EFIS key -> offset added before it is written (FGCMON)
        self.throttle_pwm = int(1000 + 10 * throttle)
        self.rc_roll = 0                # 0: no override on the roll channel
        self.instance = instance
        self.guidance = guidance
        self.takeoff_m = takeoff_m
        self.keys = tuple(dict.fromkeys(
            KEYS + (GUIDANCE_KEYS if guidance else ()) + MONITOR_KEYS))
        try:
            self._start(cache, throttle)
        except BaseException:
            self.close()
            raise

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def _start(self, cache, throttle):
        from pymavlink import mavutil
        self.mavutil = mavutil
        self.A = A = mavutil.mavlink
        files = fetch(os.path.expanduser(cache), self.say)

        run = os.path.join(self.out, "sitl")
        os.makedirs(run, exist_ok=True)
        cmd = [files["arduplane"], "-w", "-M", "plane", "-O", HOME, "-I", str(self.instance),
               "--defaults", files["plane.parm"] + "," + PARAMS]
        self.say("SITL: " + " ".join(cmd))
        self.procs.append(subprocess.Popen(
            cmd, cwd=run, stdout=open(os.path.join(run, "sitl.log"), "w"),
            stderr=subprocess.STDOUT, start_new_session=True))
        time.sleep(2)
        serial0 = 5760 + 10 * self.instance
        serial1 = 5762 + 10 * self.instance
        self.port = os.path.join(self.out, "ttyFC")
        self.ctl = os.path.join(self.out, "ctl")
        os.makedirs(self.ctl, exist_ok=True)
        open(os.path.join(self.ctl, "pause"), "w").close()
        self.procs.append(subprocess.Popen(
            [sys.executable, BRIDGE, str(serial0), self.port, os.path.join(self.out, "fc.tlog"),
             self.ctl, os.path.join(self.out, "gcs.tlog")],
            stdout=open(os.path.join(self.out, "bridge.log"), "w"), stderr=subprocess.STDOUT,
            start_new_session=True))
        for _ in range(100):
            if os.path.lexists(self.port):
                break
            time.sleep(0.1)
        else:
            raise HarnessError("the bridge made no pty")

        self.pilot = mavutil.mavlink_connection("tcp:127.0.0.1:%d" % serial1, source_system=255)
        if self.pilot.wait_heartbeat(timeout=120) is None:
            raise HarnessError("no heartbeat from SITL on the pilot link")
        self.say("pilot link up")
        self.rc_throttle = 0
        threading.Thread(target=self._pilot_reader, daemon=True).start()
        self.pilot.mav.request_data_stream_send(
            self.pilot.target_system, self.pilot.target_component, A.MAV_DATA_STREAM_ALL, 10, 1)

        self._set_param("TKOFF_ALT", self.takeoff_m)
        self._set_param("TKOFF_THR_MAX", 100)
        for _ in range(60):
            self.pilot.mav.command_long_send(
                self.pilot.target_system, self.pilot.target_component,
                A.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1, 0, 0, 0, 0, 0, 0)
            if self._wait(lambda s: s.get("armed"), 2):
                break
        else:
            raise HarnessError("ArduPlane would not arm")
        self._mode("TAKEOFF")
        self.say("pilot: armed, takeoff to %d m" % self.takeoff_m)
        if not self._wait(lambda s: s.get("rel_m", 0) > self.takeoff_m - 20, 300 + self.takeoff_m / 2):
            raise HarnessError("no takeoff to %d m" % self.takeoff_m)
        self.rc_throttle = self.throttle_pwm
        self._send_rc()
        self._mode("FBWA")
        if not self._wait(lambda s: s.get("mode") == "FBWA", 10):
            raise HarnessError("ArduPlane would not take FBWA")
        if not self._set_param("SERVO3_FUNCTION", 1):
            raise HarnessError("SERVO3_FUNCTION not set to a pass-through")
        self.say("pilot: FBWA, the lever at %d%%; ArduPlane holds no throttle" % throttle)
        if not self._wait(lambda s: abs(s.get("vs_fpm", 999)) < 150 and abs(s.get("roll", 99)) < 5,
                          120):
            raise HarnessError("not settled level in FBWA in 120 s")
        self._gateway()

    def _gateway(self):
        handler = logging.FileHandler(os.path.join(self.out, "gateway.log"))
        handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
        import fixgw.database as fixdb
        import fixgw.plugins.mavlink as mavlink
        import fixgw.quorum as quorum

        self.db = fixdb
        quorum.nodeid = 1
        quorum.vote_key = "QVOTE1"
        cwd = os.getcwd()
        os.chdir(TREE)
        try:
            fixdb.init("src/fixgw/config/database.yaml")
        finally:
            os.chdir(cwd)
        for _ in range(500):
            try:
                fixdb.get_raw_item("ZZLOADER")
                break
            except KeyError:
                time.sleep(0.01)
        self.gateway_up = True
        self.plugins.append(mavlink.Plugin("mavlink", {
            "type": "serial", "port": self.port, "baud": 115200,
            "options": {"airspeed": False, "groundspeed": False, "gps": False, "ahrs": False,
                        "accel": False, "pressure": False, "inner_loop": True}}, {}))
        if self.guidance:
            import fixgw.plugins.guidance as guidance
            self.plugins.append(guidance.Plugin("guidance", {}, {}))
        os.remove(os.path.join(self.ctl, "pause"))
        for p in self.plugins:
            p.start()
        self.say("gateway up: mavlink inner_loop: true%s" % (
            ", guidance" if self.guidance else ""))
        threading.Thread(target=self._recorder, daemon=True).start()

    # ------------------------------------------------------------------
    # The pilot's link
    # ------------------------------------------------------------------
    def _send_rc(self):
        self.pilot.mav.rc_channels_override_send(
            self.pilot.target_system, self.pilot.target_component,
            self.rc_roll, 0, self.rc_throttle, 0, 0, 0, 0, 0)

    def _mode(self, name):
        num = {v: k for k, v in self.mavutil.mode_mapping_apm.items()}[name]
        self.pilot.mav.command_long_send(
            self.pilot.target_system, self.pilot.target_component, self.A.MAV_CMD_DO_SET_MODE, 0,
            self.A.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, num, 0, 0, 0, 0, 0)

    def _set_param(self, name, value):
        for _ in range(3):
            self.pilot.mav.param_set_send(self.pilot.target_system, self.pilot.target_component,
                                          name.encode(), float(value),
                                          self.A.MAV_PARAM_TYPE_REAL32)
            if self._wait(lambda s: abs(s.get("param:" + name, math.nan) - value) < 1e-3, 3):
                self.say("param %s = %g" % (name, value))
                return True
        return False

    def _wait(self, cond, limit):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            with self.lock:
                if cond(self.st):
                    return True
            time.sleep(0.2)
        return False

    def _pilot_reader(self):
        A = self.A
        last_rc = 0.0
        while not self.closing:
            try:
                msg = self.pilot.recv_match(blocking=True, timeout=0.2)
            except Exception as e:      # the link closed at the end of the run
                self.say("pilot link: %s" % e)
                return
            now = time.monotonic()
            if self.rc_throttle and now - last_rc > 0.5:
                self._send_rc()
                last_rc = now
            if msg is None:
                continue
            t = msg.get_type()
            with self.lock:
                st = self.st
                if t == "HEARTBEAT" and msg.type == A.MAV_TYPE_FIXED_WING:
                    mode = self.mavutil.mode_mapping_apm.get(msg.custom_mode, msg.custom_mode)
                    if mode != st.get("mode"):
                        self.say("ArduPlane mode %s" % mode)
                    st["mode"] = mode
                    st["armed"] = bool(msg.base_mode & A.MAV_MODE_FLAG_SAFETY_ARMED)
                elif t == "PARAM_VALUE":
                    st["param:" + msg.param_id.rstrip("\x00")] = msg.param_value
                elif t == "STATUSTEXT":
                    self.say("ArduPlane: %s" % msg.text)
                elif t == "GLOBAL_POSITION_INT":
                    st["amsl_ft"] = msg.alt / 304.8
                    st["rel_m"] = msg.relative_alt / 1000.0
                    st["hdg"] = msg.hdg / 100.0
                    st["track"] = math.degrees(math.atan2(msg.vy, msg.vx)) % 360.0
                    st["gs_kt"] = math.hypot(msg.vx, msg.vy) / 100.0 * 1.943844
                elif t == "ATTITUDE":
                    st["roll"], st["pitch"] = math.degrees(msg.roll), math.degrees(msg.pitch)
                elif t == "VFR_HUD":
                    st["ias_kt"] = msg.airspeed * 1.943844
                    st["vs_fpm"] = msg.climb * 196.8504
                else:
                    continue
                s = dict(st)
            if self.gateway_up:
                self._sensors(s)

    def _sensors(self, s):
        """The EFIS's own sensors, from the pilot link: written here, not by
        the inner loop."""
        w, b = self.db.write, dict(self.bias)
        if "roll" in s:
            w("ROLL", round(s["roll"] + b.get("ROLL", 0.0), 2))
            w("PITCH", round(s["pitch"] + b.get("PITCH", 0.0), 2))
        if "amsl_ft" in s:
            w("ALT", round(s["amsl_ft"] + b.get("ALT", 0.0), 1))
            w("HEAD", round(s["hdg"], 2))
            w("TRACK", round(s["track"], 2) % 360.0)
            w("MAGVAR", 0.0)
            w("BARO", 29.92)
        if "vs_fpm" in s:
            w("VS", round(s["vs_fpm"] + b.get("VS", 0.0), 0))
            w("IAS", round(s["ias_kt"], 1))
            # SITL's air is still and low: TAS is IAS, as SITLAP1's kit.
            w("TAS", round(s["ias_kt"], 1))
        if "gs_kt" in s and "ias_kt" in s:
            # GS, and the wind triangle's wind from it and the sensed TAS
            # along HEAD, as compute's wind_triangle writes it (FGCSPD).
            w("GS", round(s["gs_kt"], 1))
            t, h = math.radians(s["track"]), math.radians(s["hdg"])
            n = s["gs_kt"] * math.cos(t) - s["ias_kt"] * math.cos(h)
            e = s["gs_kt"] * math.sin(t) - s["ias_kt"] * math.sin(h)
            w("WINDSPD", round(math.hypot(n, e), 1))
            w("WINDDIR", round((math.degrees(math.atan2(e, n)) + 180.0) % 360.0, 1))

    def _recorder(self):
        with open(os.path.join(self.out, "keys.csv"), "w", newline="") as f:
            out = csv.writer(f)
            out.writerow(["t"] + [k for key in self.keys for k in (key, key + ".old")] + ["mode"])
            while self.gateway_up:
                row = [round(self.now(), 2)]
                for k in self.keys:
                    v = self.db.read(k)
                    row += [v[0], int(bool(v[2] or v[3] or v[4]))]
                with self.lock:
                    row.append(self.st.get("mode"))
                out.writerow(row)
                f.flush()
                time.sleep(0.2)

    # ------------------------------------------------------------------
    # The sequence's bus
    # ------------------------------------------------------------------
    def read(self, key):
        return self.db.read(key)[0]

    def valid(self, key):
        _v, _ann, old, bad, fail, _sec = self.db.get_raw_item(key).value
        return not (old or bad or fail)

    def write_cmd(self, line):
        self.db.write("ILCMD", line)

    def write(self, key, value):
        self.db.write(key, value)

    def pilot_bank(self, deg):
        """The pilot, the autopilot off: FBWA, the stick right until the bank
        is past ``deg``, and held there. The bank, or None."""
        if not self._wait(lambda s: s.get("mode") != "GUIDED", 5):
            return None
        self._mode("FBWA")
        if not self._wait(lambda s: s.get("mode") == "FBWA", 10):
            return None
        self.rc_roll = STICK_RIGHT
        self._send_rc()
        self.say("pilot: FBWA, stick right")
        if not self._wait(lambda s: s.get("roll", 0.0) > deg, 20):
            return None
        return self.read("ROLL")

    def pilot_release(self):
        self.rc_roll = 0
        self._send_rc()
        self.say("pilot: stick released")

    def pilot_throttle(self, pct=None):
        """The pilot's lever: ``pct`` percent, or None for the run's cruise
        setting (``throttle``)."""
        self.rc_throttle = self.throttle_pwm if pct is None else int(1000 + 10 * pct)
        self._send_rc()
        self.say("pilot: the lever at %d%%" % ((self.rc_throttle - 1000) / 10))

    def now(self):
        return time.monotonic() - self.t0

    def sleep(self, seconds):
        time.sleep(seconds)

    def say(self, text):
        line = "%s %7.1f %s" % (time.strftime("%H:%M:%SZ", time.gmtime()), self.now(), text)
        self.lines.append(line)
        self._log.write(line + "\n")
        print(line, flush=True)

    def close(self):
        self.gateway_up = False
        self.closing = True
        if self.pilot is not None:
            time.sleep(0.3)         # the reader sees closing and stops
            try:
                self.pilot.close()
            except Exception:
                pass
        for p in self.plugins:
            try:
                p.shutdown()
            except Exception as e:
                self.say("shutdown %s: %s" % (p.name, e))
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except Exception:
                pass
        for p in self.procs:
            try:
                p.wait(timeout=10)
            except Exception:
                pass
