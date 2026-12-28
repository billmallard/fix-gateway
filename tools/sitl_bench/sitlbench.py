#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  SITLBENCH1 (AER-8757, fix-gateway#662): the X-Plane bench flies on our
#  autopilot. Procedure: doc/sitl_bench.md.

"""The standing ArduPlane SITL on the Beelink, and the bench's autopilot switch.

  sitlbench.py run                  the service (sitlbench.service)
  sitlbench.py switch POSITION      which autopilot the bench flies on
  sitlbench.py status               the switch, the service, SITL and the clutch
  sitlbench.py release              override_joystick 0 to X-Plane (ExecStopPost)
  sitlbench.py install [--kit DIR]  copy this directory to ~/sitlbench, the unit too

**The switch** has four positions, and the gateway's site overlays carry them
in lines tagged ``# sitlbench``:

==========  =================================  ==================================
position    the bench gateway                  this service
==========  =================================  ==================================
``ours``    GUIDANCE and MAVLINK on; the       the clutch relay on udp 49001, SITL
            xplane autopilot adapter on        on X-Plane's data, the MAVLink
            targets only (``commands:          bridge to the gateway's inner loop
            false``: the dials kept in step,
            no AP command, no AP key); the
            xplane plugin on udp 49011
``xplane``  GUIDANCE and MAVLINK off; the      nothing running: the bench as it
            adapter on with its commands;      was before SITLBENCH1
            the plugin on 49001
``attitude``  GUIDANCE and XPLANE_INNER on,    nothing running: X-Plane's own
            MAVLINK off; the adapter on        servos fly the guidance computer's
            targets only, as in ``ours``;      pitch and bank (ATTX1)
            the plugin on 49001
``core``    GUIDANCE on, MAVLINK and           our own inner loop's box
            XPLANE_INNER off; the adapter      (``python -m fixgw.ilbox``, ILOOP2)
            as in ``attitude``; the plugin     over the gateway's netfix: our core
            on 49001                           flies the guidance computer's pitch
                                               and bank through X-Plane's servo
                                               entry, the pilot's yoke live
==========  =================================  ==================================

``switch`` writes the chosen position to ``~/sitlbench/mode``; the service
applies it within a second (with the service stopped, ``switch`` applies it
itself). Each change rewrites the tagged lines, checks the result through the
gateway's own config loader, and restarts fixgw under the bench lock.

**Yielding.** The bench flies ``xplane`` whatever the mode while xplane-bench
flies a session (``/health`` ``flying``), and while ``~/sitlbench/hold``
exists (a dry run on the Beelink that needs UDP 49000, 49001 or 49005). It
comes back to the mode ``RETURN_S`` after the session ends. A session listed
in ``~/sitlbench/flythrough`` (its id, one per line) is flown on the mode
instead: SITLBENCH1's own evidence sessions.
"""
import argparse
import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import tty
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clutch  # noqa: E402

HOME = os.path.expanduser("~")
BASE = os.path.join(HOME, "sitlbench")
CONFIG = os.path.join(HOME, "makerplane", "fixgw", "config")
PREFS = os.path.join(CONFIG, "preferences.yaml")
XPLANE_YAML = os.path.join(CONFIG, "connections", "xplane.yaml")
MAVLINK_YAML = os.path.join(CONFIG, "connections", "mavlink.yaml")
BENCH_LOCK = "/tmp/pyefis-bench.lock"
HEALTH_URL = "http://10.110.10.167:8770/health"
XPLANE_HOST = "10.110.10.167"

INSTANCE = 40                    # SITL's TCP ports: 6160 (the gateway's), 6162 (ours)
SERIAL0 = 5760 + 10 * INSTANCE
SERIAL1 = 5762 + 10 * INSTANCE
HEALTH_S = 5.0
RETURN_S = 120.0                 # no session for this long before coming back
FORCE_ARM = 21196                # MAV_CMD_COMPONENT_ARM_DISARM param2: arm in any state

TAG = "# sitlbench"
POSITIONS = {
    # file -> {key: value} for each position; the key is the tagged line's own
    "ours": {"prefs": {"GUIDANCE": "true", "MAVLINK": "true", "XPLANE_INNER": "false"},
             "xplane": {"udp_in": "49011", "enabled": "true", "commands": "false"}},
    "xplane": {"prefs": {"GUIDANCE": "false", "MAVLINK": "false", "XPLANE_INNER": "false"},
               "xplane": {"udp_in": "49001", "enabled": "true", "commands": "true"}},
    # ATTX1 (Bill, 2026-12-26): our guidance computer with X-Plane's own
    # servos as its inner loop, at attitude level. No SITL and no relay. The
    # adapter runs targets only, as in ours (XPSYNC2, fix-gateway#776).
    "attitude": {"prefs": {"GUIDANCE": "true", "MAVLINK": "false", "XPLANE_INNER": "true"},
                 "xplane": {"udp_in": "49001", "enabled": "true", "commands": "false"}},
    # ILOOP2 (Bill, 2026-12-26: "accept the ILOOP2 rewrite"): our guidance
    # computer with our own inner loop, the box this service runs beside the
    # gateway. No inner loop in the gateway, no SITL, no relay.
    "core": {"prefs": {"GUIDANCE": "true", "MAVLINK": "false", "XPLANE_INNER": "false"},
             "xplane": {"udp_in": "49001", "enabled": "true", "commands": "false"}},
}
BOX_PYTHON = os.path.join(HOME, "pyefis-venv", "bin", "python")
BOX_RETRY_S = 5.0       # after the box stops by itself
BOX_REFUSED_S = 30.0    # after it refuses: another inner loop live (2, 3) or no core (4)

PREFS_BLOCK = """\
  # SITLBENCH1 (AER-8757): the autopilot switch. Set by sitlbench.py switch
  # (doc/sitl_bench.md); do not edit these lines by hand.
  GUIDANCE: false  # sitlbench
  MAVLINK: false  # sitlbench
  XPLANE_INNER: false  # sitlbench
"""
INNER_LINE = "  XPLANE_INNER: false  # sitlbench\n"
INNER_YAML = os.path.join(CONFIG, "connections", "xplane_inner.yaml")
INNER_OVERLAY = """\
# ATTX1: the bench's X-Plane inner loop (the switch's "attitude" position;
# XPLANE_INNER in preferences.yaml.custom). The X-Plane machine.
xplane_inner:
    ipaddress: {host}
"""
XPLANE_BLOCK = """\
    # SITLBENCH1 (AER-8757): the autopilot switch. Set by sitlbench.py switch
    # (doc/sitl_bench.md); with SITL up, clutch.py holds 49001 and copies
    # X-Plane's DATA here, and our guidance computer is the autopilot. In
    # "ours" and "attitude" the autopilot adapter still keeps the dials, the
    # heading bug, the OBS courses and the altimeter setting in step with
    # X-Plane, but sends no autopilot command and writes no AP key
    # (commands: false, XPSYNC1 and XPSYNC2).
    udp_in: 49001  # sitlbench
    autopilot:
        enabled: true  # sitlbench
        commands: true  # sitlbench
"""
# What install adds to switch lines from before XPSYNC1, after their
# ``enabled:`` line.
COMMANDS_LINE = "commands: true  # sitlbench\n"
MAVLINK_OVERLAY = """\
# SITLBENCH1 (AER-8757): the bench's MAVLink plugin is the guidance computer's
# inner loop, ArduPlane SITL through sitlbench.py's bridge. It loads only in
# the switch's "ours" position (MAVLINK in preferences.yaml.custom).
mavlink:
    type: serial
    port: {tty}
    baud: 115200
    options:
        airspeed: false
        groundspeed: false
        gps: false
        ahrs: false
        accel: false
        pressure: false
        autopilot: false
        inner_loop: true
"""


def say(*x):
    print("sitlbench:", *x, flush=True)


def read(path):
    with open(path) as f:
        return f.read()


# ------------------------------------------------------------ the switch ----

def set_tagged(text, values):
    """``text`` with each ``key: value  # sitlbench`` line set to
    ``values[key]``; (new text, keys changed). Raises KeyError when a key has
    no tagged line, so a missing install is never taken for a switch."""
    seen, changed, out = set(), [], []
    pat = re.compile(r"^(\s*)([A-Za-z_]+):(\s*)(\S+)(\s*)" + re.escape(TAG) + r"\s*$")
    for line in text.splitlines(keepends=True):
        m = pat.match(line.rstrip("\n"))
        if m and m.group(2) in values:
            seen.add(m.group(2))
            new = values[m.group(2)]
            if m.group(4) != new:
                changed.append(m.group(2))
                line = "%s%s:%s%s%s%s\n" % (m.group(1), m.group(2), m.group(3), new,
                                           m.group(5), TAG)
        out.append(line)
    missing = set(values) - seen
    if missing:
        raise KeyError("no '%s' line for %s" % (TAG, ", ".join(sorted(missing))))
    return "".join(out), changed


def effective(prefs=PREFS, xplane_yaml=XPLANE_YAML):
    """What the gateway will load, through its own loader (overlays laid on)."""
    from fixgw import cfg
    p = cfg.load_file(prefs)[0]
    x = cfg.load_file(xplane_yaml)[0]["xplane"]
    return {"GUIDANCE": bool(p["enabled"].get("GUIDANCE")),
            "MAVLINK": bool(p["enabled"].get("MAVLINK")),
            "XPLANE_INNER": bool(p["enabled"].get("XPLANE_INNER")),
            "udp_in": int(x.get("udp_in", 49001)),
            "autopilot": bool((x.get("autopilot") or {}).get("enabled")),
            "commands": (x.get("autopilot") or {}).get("commands", True) is not False}


def targets_only():
    """Whether the gateway's xplane adapter has ``commands: false``
    (XPSYNC1). A gateway from before it ignores the line and would run the
    whole adapter, the autopilot source beside our guidance computer."""
    from fixgw.plugins.xplane import autopilot
    return hasattr(autopilot, "TARGET_REFS")


def lines(position):
    """The tagged lines' values for ``position``. On a gateway without
    targets-only, ours and attitude turn the adapter off, as before XPSYNC1
    and XPSYNC2."""
    v = {"prefs": dict(POSITIONS[position]["prefs"]),
         "xplane": dict(POSITIONS[position]["xplane"])}
    if v["xplane"]["commands"] == "false" and not targets_only():
        v["xplane"]["enabled"] = "false"
    return v


def expected(position):
    v = lines(position)
    return {"GUIDANCE": v["prefs"]["GUIDANCE"] == "true",
            "MAVLINK": v["prefs"]["MAVLINK"] == "true",
            "XPLANE_INNER": v["prefs"]["XPLANE_INNER"] == "true",
            "udp_in": int(v["xplane"]["udp_in"]),
            "autopilot": v["xplane"]["enabled"] == "true",
            "commands": v["xplane"]["commands"] == "true"}


def write_position(position, prefs=PREFS, xplane_yaml=XPLANE_YAML):
    """Rewrite the tagged lines; return the keys changed. Checked through the
    gateway's loader: a file that does not load as the position wants is put
    back as it was."""
    changed = []
    saved = {}
    v = lines(position)
    for path, values in ((prefs + ".custom", v["prefs"]),
                         (xplane_yaml + ".custom", v["xplane"])):
        text = read(path)
        new, keys = set_tagged(text, values)
        if keys:
            saved[path] = text
            write_file(path, new)
            changed += keys
    got = effective(prefs, xplane_yaml)
    if got != expected(position):
        for path, text in saved.items():
            write_file(path, text)
        raise RuntimeError("switch %s: the gateway would load %s" % (position, got))
    return changed


def write_file(path, text):
    """Whole-file replace: a temp file beside it, then rename (never a
    truncate in place on this NAS-backed box)."""
    tmp = path + ".sitlbench-tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def restart_fixgw(no_block=False):
    """Under the bench lock, as bench-deploy and the agents' scripts take it.
    ``no_block`` (the service stopping, perhaps at shutdown): queue the
    restart and return, without the lock."""
    if no_block:
        subprocess.run(["sudo", "-n", "systemctl", "restart", "--no-block", "fixgw"],
                       timeout=30)
        say("fixgw restart queued")
        return
    r = subprocess.run(["flock", "-w", "300", BENCH_LOCK, "sudo", "-n", "systemctl",
                        "restart", "fixgw"], capture_output=True, text=True, timeout=330)
    if r.returncode:
        raise RuntimeError("fixgw restart: exit %d %s" % (r.returncode, r.stderr.strip()))
    say("fixgw restarted")


def apply(position, restart=True, no_block=False):
    changed = write_position(position)
    if changed:
        say("switch to %s: %s" % (position, ", ".join(changed)))
        if restart:
            restart_fixgw(no_block)
    return changed


def read_mode():
    try:
        mode = read(os.path.join(BASE, "mode")).strip()
    except OSError:
        return "xplane"
    return mode if mode in POSITIONS else "xplane"


# ------------------------------------------------------------- yielding ----

def session_flying(health):
    """The id of the session xplane-bench is flying, from /health; None for
    none."""
    f = (health or {}).get("flying")
    if not f:
        return None
    return str(f.get("id", "?")) if isinstance(f, dict) else str(f)


def position_wanted(mode, hold, flying, flythrough, quiet_s, return_s=RETURN_S):
    """The position the bench should fly now: the mode, but ``xplane`` under
    a hold, while a session not listed to fly through flies, and for
    ``return_s`` after one. ``quiet_s`` is how long no session has flown
    (None: none seen since the service started)."""
    if mode == "xplane" or hold:
        return "xplane"
    if flying is not None:
        return mode if flying in flythrough else "xplane"
    return mode if (quiet_s is None or quiet_s >= return_s) else "xplane"


def want_ours(mode, hold, flying, flythrough, quiet_s, return_s=RETURN_S):
    """Is that position ``ours``, the one this service runs SITL for?"""
    return position_wanted(mode, hold, flying, flythrough, quiet_s, return_s) == "ours"


class Health(threading.Thread):
    def __init__(self, url=None):
        super().__init__(daemon=True)
        self.url = url or HEALTH_URL
        self.flying = None
        self.last_flying_t = None
        self.ok_t = None

    def run(self):
        while True:
            try:
                with urllib.request.urlopen(self.url, timeout=3) as r:
                    h = json.loads(r.read().decode())
                self.flying = session_flying(h)
                self.ok_t = time.monotonic()
                if self.flying is not None:
                    self.last_flying_t = self.ok_t
            except Exception:
                pass        # the sim PC off: no session can fly
            time.sleep(HEALTH_S)


# ---------------------------------------------------------- the bridge ----

class Outbox:
    """Bytes for a non-blocking fd or socket, written in order and in full.
    ``write`` writes what fits and returns the count, as ``os.write`` and
    ``socket.send`` do; a short write keeps the rest for the next ``flush``,
    so a MAVLink frame is never cut by the pty's buffer filling (ILCAPS2,
    AER-8907). Only when more than ``limit`` bytes wait, the reader gone for
    seconds, is the backlog dropped whole: the plugin's link opens on live
    data, and its parser finds the next frame."""

    LIMIT = 65536

    def __init__(self, write, limit=LIMIT):
        self.write = write
        self.limit = limit
        self.pending = bytearray()
        self.written = 0
        self.dropped = 0

    def put(self, data):
        self.pending += data
        self.flush()
        if len(self.pending) > self.limit:
            self.dropped += len(self.pending)
            self.pending.clear()

    def flush(self):
        """Write what the fd takes now."""
        while self.pending:
            try:
                n = self.write(bytes(self.pending))
            except (BlockingIOError, InterruptedError):
                return
            if not n:
                return
            del self.pending[:n]
            self.written += n

    def clear(self):
        self.pending.clear()


class Bridge(threading.Thread):
    """SITL's SERIAL0 (TCP) to a pty the gateway's MAVLink plugin opens as a
    serial port. The pty lives as long as this process, so a SITL restart
    behind it is not a new port for the plugin. Paused, SITL's bytes are read
    and dropped and nothing goes to SITL: the plugin's link opens on live
    data, never on a backlog, and never before the servo functions are set.
    Each direction goes through an ``Outbox``: no write is partial."""

    def __init__(self, link):
        super().__init__(daemon=True)
        self.master, slave = pty.openpty()
        tty.setraw(slave)
        self.slave = slave              # held open: the plugin's close never hangs it up
        os.set_blocking(self.master, False)
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(os.ttyname(slave), link)
        self.paused = True
        self.sock = None
        self.up = Outbox(lambda b: os.write(self.master, b))
        self.down = Outbox(lambda b: self.sock.send(b))

    @property
    def bytes_up(self):
        return self.up.written

    def run(self):
        while True:
            if self.sock is None:
                self.down.clear()
                try:
                    self.sock = socket.create_connection(("127.0.0.1", SERIAL0), timeout=2)
                    self.sock.setblocking(False)
                except OSError:
                    time.sleep(1)
                    continue
            if self.paused:
                self.up.clear()
                self.down.clear()
            want = ([self.master] if self.up.pending else []) + \
                ([self.sock] if self.down.pending else [])
            try:
                ready, writable, _ = select.select([self.sock, self.master], want, [], 0.5)
            except (OSError, ValueError):
                self.sock = None
                continue
            try:
                if self.master in writable:
                    self.up.flush()
                if self.sock in writable:
                    self.down.flush()
                if self.sock in ready:
                    data = self.sock.recv(65536)
                    if not data:
                        raise OSError("SITL closed SERIAL0")
                    if not self.paused:
                        self.up.put(data)
                if self.master in ready:
                    data = os.read(self.master, 65536)
                    if data and not self.paused:
                        self.down.put(data)
            except OSError:
                try:
                    self.sock.close()
                except Exception:
                    pass
                self.sock = None
                time.sleep(1)


# ------------------------------------------------------------ the SITL ----

class Sitl:
    """ArduPlane SITL with X-Plane as its vehicle, through the relay, and the
    pilot link that sets its parameters and keeps it armed."""

    def __init__(self, base=None):
        self.base = base or BASE
        self.proc = None
        self.pilot = None
        self.ready = False          # parameters set and read back on this boot

    def start(self):
        run = os.path.join(self.base, "run")
        os.makedirs(run, exist_ok=True)
        for name in ("xplane_plane.json",):
            shutil.copyfile(os.path.join(self.base, "bin", name), os.path.join(run, name))
        defaults = ",".join(os.path.join(self.base, "bin", p) for p in ("plane.parm", "sr22.parm"))
        cmd = [os.path.join(self.base, "arduplane"), "-w", "--defaults", defaults,
               "-I", str(INSTANCE), "--model", "xplane:127.0.0.1"]
        say("SITL:", " ".join(cmd))
        self.log = open(os.path.join(run, "sitl.log"), "a")
        self.proc = subprocess.Popen(cmd, cwd=run, stdout=self.log, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        self.pilot = None
        self.ready = False

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc = None
        self.pilot = None
        self.ready = False

    def connect(self):
        from pymavlink import mavutil
        self.pilot = mavutil.mavlink_connection("tcp:127.0.0.1:%d" % SERIAL1,
                                                source_system=255)
        self.pilot.wait_heartbeat(timeout=30)
        self.pilot.mav.request_data_stream_send(self.pilot.target_system,
                                                self.pilot.target_component,
                                                mavutil.mavlink.MAV_DATA_STREAM_ALL, 1, 1)
        say("pilot link up")

    def set_params(self, path):
        """Every parameter in ``path``, each read back."""
        from pymavlink import mavutil
        for name, value in params_of(path):
            for _ in range(3):
                self.pilot.mav.param_set_send(self.pilot.target_system,
                                              self.pilot.target_component, name.encode(),
                                              float(value), mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
                m = self.pilot.recv_match(type="PARAM_VALUE", blocking=True, timeout=3)
                while m is not None and m.param_id.rstrip("\x00") != name:
                    m = self.pilot.recv_match(type="PARAM_VALUE", blocking=True, timeout=3)
                if m is not None and abs(m.param_value - value) < 1e-3:
                    break
            else:
                raise RuntimeError("%s not set" % name)
        say("parameters set and read back:", os.path.basename(path))
        self.ready = True

    def armed(self):
        """ArduPlane's armed flag from its latest heartbeat (None: none yet)."""
        from pymavlink import mavutil
        hb = None
        while True:
            m = self.pilot.recv_match(type="HEARTBEAT", blocking=False)
            if m is None:
                break
            if m.type == mavutil.mavlink.MAV_TYPE_FIXED_WING:
                hb = m
        if hb is None:
            return None
        return bool(hb.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)

    def arm(self):
        """Armed in whatever mode it is in (MANUAL on the ground). Armed is
        harmless here: SITL owns no throttle, and the clutch passes no
        surface while the inner loop is not engaged. The gateway's inner
        loop never arms (AFC7b), and refuses ENG disarmed."""
        from pymavlink import mavutil
        self.pilot.mav.command_long_send(self.pilot.target_system, self.pilot.target_component,
                                         mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0,
                                         1, FORCE_ARM, 0, 0, 0, 0, 0)


def params_of(path):
    out = []
    for line in read(path).splitlines():
        line = line.split("#", 1)[0].split()
        if len(line) >= 2:
            out.append((line[0], float(line[1])))
    return out


# ---------------------------------------------------------- the service ----

class Box:
    """Our own inner loop's box (ILOOP2): ``python -m fixgw.ilbox`` with the
    gateway's own fixgw, over its netfix, flying X-Plane through its servo
    entry. It builds the core into ``~/sitlbench/ilcore`` with the Beelink's
    cc. Started on entering ``core`` and stopped (it lets go first) on
    leaving it; started again if it stops by itself, at once after a crash
    and after ``BOX_REFUSED_S`` when it refused to run."""

    def __init__(self, base=None):
        self.base = base or BASE
        self.proc = None
        self.next_try = 0.0

    def start(self):
        run = os.path.join(self.base, "run")
        os.makedirs(run, exist_ok=True)
        cmd = [BOX_PYTHON, "-m", "fixgw.ilbox", "--xplane", XPLANE_HOST,
               "--gateway", "127.0.0.1:3490"]
        env = dict(os.environ, ILCORE_CACHE=os.path.join(self.base, "ilcore"))
        say("box:", " ".join(cmd))
        self.log = open(os.path.join(run, "box.log"), "a")
        self.proc = subprocess.Popen(cmd, cwd=run, stdout=self.log, stderr=subprocess.STDOUT,
                                     env=env, start_new_session=True)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc = None

    def tend(self, now):
        if self.alive():
            return
        if self.proc is not None:
            rc = self.proc.returncode
            say("box stopped by itself, exit", rc)
            self.next_try = now + (BOX_REFUSED_S if rc in (2, 3, 4) else BOX_RETRY_S)
            self.proc = None
        if now >= self.next_try:
            self.start()


class Service:
    def __init__(self):
        os.makedirs(BASE, exist_ok=True)
        self.health = Health()
        self.bridge = Bridge(os.path.join(BASE, "ttyFC"))
        self.sitl = Sitl()
        self.box = Box()
        self.relay = None
        self.relay_thread = None
        self.relay_stop = False
        self.ours = False
        self.rest = None            # the position applied while not ours
        self.stop = False
        self.last_arm = 0.0
        self.last_try = 0.0

    def flythrough(self):
        try:
            return {x.strip() for x in read(os.path.join(BASE, "flythrough")).split() if x.strip()}
        except OSError:
            return set()

    def want(self, now):
        h = self.health
        quiet = None if h.last_flying_t is None else now - h.last_flying_t
        return position_wanted(read_mode(), os.path.exists(os.path.join(BASE, "hold")),
                               h.flying, self.flythrough(), quiet)

    def make_relay(self):
        return clutch.Relay(XPLANE_HOST, status=os.path.join(BASE, "clutch.json"))

    def up(self):
        """Into ``ours``: the gateway moves off 49001 first, so the relay can
        take it, then SITL comes up behind the paused bridge."""
        self.box.stop()
        apply("ours")
        self.relay_stop = False
        try:
            self.relay = self.make_relay()
        except OSError as e:
            # The files say ours but the running gateway still holds 49001
            # (a restart that failed before): restart it, then bind.
            say("relay:", e, "- restarting fixgw")
            restart_fixgw()
            self.relay = self.make_relay()
        self.relay_thread = threading.Thread(
            target=self.relay.run, kwargs={"stop": lambda: self.relay_stop}, daemon=True)
        self.relay_thread.start()
        self.bridge.paused = True
        self.sitl.start()
        self.ours = True
        self.rest = None
        say("up: ours")

    def down(self, why, no_block=False, to="xplane"):
        """Out of ``ours``, into ``to``: the clutch out and SITL stopped
        first, freeing 49001 and 49005, then the gateway back on 49001."""
        say("down:", why)
        self.bridge.paused = True
        self.relay_stop = True
        if self.relay_thread is not None:
            self.relay_thread.join(5)
        self.relay = self.relay_thread = None
        self.sitl.stop()
        self.ours = False
        apply(to, no_block=no_block)
        self.rest = to
        if to == "core":
            self.box.start()

    def tend(self, now):
        """While ``ours``: SITL alive, its parameters set and ArduPlane armed,
        then the bridge open; kept armed while X-Plane's data flows. The
        gateway never sees a disarmed ArduPlane: its guidance computer offers
        AP from the inner loop's capabilities, which do not say armed, and the
        press would then be refused (the rehearsal, 2026-12-23)."""
        if not self.sitl.alive():
            say("SITL not running: starting it")
            self.bridge.paused = True
            self.sitl.start()
            return
        data = self.relay is not None and self.relay.data_t is not None \
            and now - self.relay.data_t < 2.0
        if not data:
            return          # X-Plane not running: SITL idles, the gateway sees no link
        if self.sitl.pilot is None:
            if now - self.last_try < 10:
                return
            self.last_try = now
            try:
                self.sitl.connect()
                self.sitl.set_params(os.path.join(BASE, "bin", "sitlbench.parm"))
            except Exception as e:
                say("SITL setup:", e)
                self.sitl.pilot = None
                return
        if now - self.last_arm > (1 if self.bridge.paused else 5):
            self.last_arm = now
            try:
                armed = self.sitl.armed()
                if armed is False:
                    say("ArduPlane disarmed: arming")
                    self.sitl.arm()
                elif armed and self.bridge.paused:
                    self.bridge.paused = False
                    say("armed; bridge open: the gateway's inner loop has SITL")
            except Exception as e:
                say("arm:", e)
                self.sitl.pilot = None

    def settle(self, want, now):
        """Between xplane, attitude and core: no SITL either way. The box
        lets go before the gateway changes under it, starts on entering
        core, and is tended while there."""
        if want != self.rest:
            self.box.stop()
            apply(want)
            self.rest = want
            if want == "core":
                self.box.start()
            say("position:", want)
        elif self.rest == "core":
            self.box.tend(now)

    def write_status(self):
        st = {"mode": read_mode(), "position": "ours" if self.ours else (self.rest or "xplane"),
              "box": self.box.alive(),
              "session": self.health.flying, "sitl": self.sitl.alive(),
              "params": self.sitl.ready, "bridge": "paused" if self.bridge.paused else "open",
              "bridge_bytes": self.bridge.bytes_up, "bridge_dropped": self.bridge.up.dropped,
              "t": time.time()}
        write_file(os.path.join(BASE, "status.json"), json.dumps(st, indent=1))

    def run(self):
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stop", True))
            signal.signal(signal.SIGINT, lambda *_: setattr(self, "stop", True))
        self.health.start()
        self.bridge.start()
        time.sleep(HEALTH_S + 1)         # a first /health before deciding
        want = self.want(time.monotonic())
        if want != "ours":
            apply(want)                 # the files as a killed service may have left them
            self.rest = want
            if want == "core":
                self.box.start()
        try:
            while not self.stop:
                now = time.monotonic()
                try:
                    want = self.want(now)
                    if want == "ours" and not self.ours:
                        self.up()
                    elif self.ours and want != "ours":
                        self.down("session %s" % self.health.flying
                                  if self.health.flying else "mode %s" % read_mode(), to=want)
                    elif self.ours:
                        self.tend(now)
                    else:
                        self.settle(want, now)
                except Exception as e:
                    say("error:", e)
                    time.sleep(10)
                self.write_status()
                time.sleep(1.0)
        finally:
            self.box.stop()
            if self.ours:
                self.down("service stopping", no_block=True)
            self.write_status()


# ------------------------------------------------------- the commands ----

def cmd_switch(position):
    if position not in POSITIONS:
        raise SystemExit("switch %s" % "|".join(sorted(POSITIONS)))
    os.makedirs(BASE, exist_ok=True)
    write_file(os.path.join(BASE, "mode"), position + "\n")
    active = subprocess.run(["systemctl", "is-active", "sitlbench"], capture_output=True,
                            text=True).stdout.strip()
    if active == "active":
        say("mode %s: the service applies it" % position)
    else:
        say("mode %s; the service is %s, so applying it here" % (position, active or "absent"))
        # ours and core need this service: SITL and the relay, or the box
        apply("xplane" if position in ("ours", "core") else position)
        if position in ("ours", "core"):
            say("start the service to fly %s: sudo systemctl start sitlbench" % position)


def cmd_status():
    for name in ("status.json", "clutch.json"):
        try:
            print(name + ":", read(os.path.join(BASE, name)))
        except OSError:
            print(name + ": none")
    print("gateway loads:", json.dumps(effective()))


def cmd_release():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for _ in range(3):
        s.sendto(clutch.dref_packet(clutch.OVERRIDE, 0), (XPLANE_HOST, clutch.XPLANE_PORT))
    say("override_joystick 0 sent to %s" % XPLANE_HOST)


def insert_after(text, anchor, block):
    """``block`` inserted after the first line that is exactly ``anchor``."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.rstrip() == anchor:
            return "".join(lines[:i + 1]) + block + "".join(lines[i + 1:])
    raise KeyError("no %r line" % anchor)


def add_commands_line(text):
    """Switch lines from before XPSYNC1, with the tagged ``commands:`` line
    added under the tagged ``enabled:`` one, at ``true``: what the adapter
    did before. The next switch sets it for its position."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if re.match(r"^\s*enabled:\s*\S+\s*" + re.escape(TAG) + r"\s*$", line):
            indent = line[:len(line) - len(line.lstrip())]
            return "".join(lines[:i + 1]) + indent + COMMANDS_LINE + "".join(lines[i + 1:])
    raise KeyError("no tagged enabled: line")


def cmd_upgrade():
    """ATTX1, on a bench installed before it: this directory to
    ~/sitlbench/bin, the XPLANE_INNER switch line (off), the X-Plane inner
    loop's overlay and XPSYNC1's tagged commands line. Changes nothing the gateway loads. Restart the service
    afterwards, so it runs the new script."""
    os.makedirs(os.path.join(BASE, "bin"), exist_ok=True)
    for name in ("sitlbench.py", "clutch.py", "xplane_plane.json", "sitlbench.parm", "sr22.parm",
                 "sitlbench.service"):
        shutil.copyfile(os.path.join(HERE, name), os.path.join(BASE, "bin", name))
    path = PREFS + ".custom"
    text = read(path)
    if TAG not in text:
        raise SystemExit("%s has no switch lines: run install first" % path)
    if "XPLANE_INNER" in text:
        say("preferences.yaml.custom: already has the XPLANE_INNER line")
    else:
        lines = text.splitlines(keepends=True)
        at = [i for i, line in enumerate(lines) if "MAVLINK:" in line and TAG in line]
        if not at:
            raise SystemExit("%s: no tagged MAVLINK line to put XPLANE_INNER after" % path)
        lines.insert(at[0] + 1, INNER_LINE)
        write_file(path, "".join(lines))
        say("preferences.yaml.custom: XPLANE_INNER line added (off)")
    xp = XPLANE_YAML + ".custom"
    xtext = read(xp)
    if not re.search(r"^\s*commands:.*" + re.escape(TAG), xtext, re.M):
        write_file(xp, add_commands_line(xtext))
        say("xplane.yaml.custom: commands line added (XPSYNC1)")
    inner = INNER_YAML + ".custom"
    if not os.path.exists(inner):
        write_file(inner, INNER_OVERLAY.format(host=XPLANE_HOST))
        say("connections/xplane_inner.yaml.custom written")
    say("upgraded; the gateway loads", json.dumps(effective()))


def cmd_install(kit):
    """This directory to ~/sitlbench/bin, the AFC8b binary and plane.parm from
    the kit (checksums checked), the tagged overlay lines (in the ``xplane``
    position), the MAVLink overlay and the unit. Changes nothing the gateway
    loads: the switch is left at ``xplane``."""
    sums = {"arduplane": "d57c81e3b743e83770d6b1743900766c",
            "plane.parm": "d21b9a1770cdff915b735a590e03f9ca"}
    import hashlib
    os.makedirs(os.path.join(BASE, "bin"), exist_ok=True)
    for name in ("sitlbench.py", "clutch.py", "xplane_plane.json", "sitlbench.parm", "sr22.parm",
                 "sitlbench.service"):
        shutil.copyfile(os.path.join(HERE, name), os.path.join(BASE, "bin", name))
    for name, md5 in sums.items():
        dest = os.path.join(BASE, name) if name == "arduplane" else os.path.join(BASE, "bin", name)
        shutil.copyfile(os.path.join(kit, name), dest)
        with open(dest, "rb") as f:
            got = hashlib.md5(f.read()).hexdigest()
        if got != md5:
            os.remove(dest)
            raise SystemExit("%s: md5 %s, not %s (doc/sitl_bench.md, the binary)" % (name, got, md5))
    os.chmod(os.path.join(BASE, "arduplane"), 0o755)
    for path, anchor, block in ((PREFS + ".custom", "enabled:", PREFS_BLOCK),
                                (XPLANE_YAML + ".custom", "xplane:", XPLANE_BLOCK)):
        text = read(path)
        if TAG in text:
            if block is XPLANE_BLOCK and not re.search(r"^\s*commands:.*" + re.escape(TAG),
                                                       text, re.M):
                write_file(path, add_commands_line(text))
                say("%s: commands line added (XPSYNC1)" % os.path.basename(path))
                continue
            say("%s: already has the switch lines" % os.path.basename(path))
            continue
        write_file(path, insert_after(text, anchor, block))
        say("%s: switch lines added (xplane)" % os.path.basename(path))
    mav = MAVLINK_YAML + ".custom"
    if not os.path.exists(mav):
        write_file(mav, MAVLINK_OVERLAY.format(tty=os.path.join(BASE, "ttyFC")))
        say("connections/mavlink.yaml.custom written")
    inner = INNER_YAML + ".custom"
    if not os.path.exists(inner):
        write_file(inner, INNER_OVERLAY.format(host=XPLANE_HOST))
        say("connections/xplane_inner.yaml.custom written")
    if not os.path.exists(os.path.join(BASE, "mode")):
        write_file(os.path.join(BASE, "mode"), "xplane\n")
    got = effective()
    if got != expected("xplane"):
        raise SystemExit("after install the gateway would load %s" % got)
    subprocess.run(["sudo", "-n", "cp", os.path.join(HERE, "sitlbench.service"),
                    "/etc/systemd/system/sitlbench.service"], check=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], check=True)
    say("installed; the gateway loads", json.dumps(got))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    sw = sub.add_parser("switch")
    sw.add_argument("position", choices=sorted(POSITIONS))
    sub.add_parser("status")
    sub.add_parser("release")
    sub.add_parser("upgrade")
    ins = sub.add_parser("install")
    ins.add_argument("--kit", default=os.path.join(HOME, "bench-scratch", "AER-8093"))
    a = ap.parse_args()
    if a.cmd == "run":
        Service().run()
    elif a.cmd == "switch":
        cmd_switch(a.position)
    elif a.cmd == "status":
        cmd_status()
    elif a.cmd == "release":
        cmd_release()
    elif a.cmd == "upgrade":
        cmd_upgrade()
    elif a.cmd == "install":
        cmd_install(a.kit)


if __name__ == "__main__":
    main()
