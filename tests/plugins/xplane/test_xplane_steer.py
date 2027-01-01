"""X-Plane's autopilot flies our engine's needle while GPSSRC is 0 (XPSTEER1).

The adapter sets override_gps and writes FPLCRS, FPLCDI and FPLTF into
X-Plane's GPS course, deviation and TO/FROM, and clears the flag when GPSSRC goes to 1, when either
input is old, bad or failed, and when the plugin stops.  While the flag is set
X-Plane's GPS outputs are an echo (XPB-030), so the keys the plugin reads from
them are held old.

The first tests run the adapter alone on the real database with a fake clock.
The last ones run the real MainThread over loopback UDP against a stand-in
X-Plane whose GPS computes its own course and deviation every frame unless
override_gps is set, as the sim does (BRF60), and which reports the flag.
"""

import socket
import struct
import threading
import time

import pytest

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import MainThread
from fixgw.plugins.xplane import steer
from tests.waiting import wait_until

OVERRIDE = steer.OVERRIDE_DREF
COURSE = steer.COURSE_DREF
HDEF = steer.HDEF_DREF
FROMTO = steer.FROMTO_DREF


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _set(db, key, value, **flags):
    db.get_raw_item(key).set(value, **flags)


class Bench:
    """The adapter on the real database, its clock and what it sent."""

    def __init__(self, database):
        self.db = database
        self.clock = Clock()
        self.sent = []
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.steer = steer.Steer(self.parent, self.sent.append, rate_hz=10,
                                 clock=self.clock)
        _set(database, "GPSSRC", 0)
        _set(database, "FPLSTATE", 1)           # LEG
        _set(database, "FPLTF", 1)              # TO
        self.guidance(134.1, 0.2)

    def guidance(self, crs, cdi, **flags):
        flags = {"old": False, "bad": False, "fail": False, **flags}
        _set(self.db, "FPLCRS", crs, **flags)
        _set(self.db, "FPLCDI", cdi, old=False, bad=False, fail=False)

    def poll(self, dt=0.1):
        self.clock.t += dt
        self.steer.poll()

    def drefs(self):
        """(dataref, value) of every packet sent, then forget them."""
        out = []
        for p in self.sent:
            head, value, path = struct.unpack("<4sxf500s", p)
            assert head == b"DREF"
            out.append((path.rstrip(b"\x00").decode(), round(value, 3)))
        self.sent.clear()
        return out


@pytest.fixture
def bench(database):
    return Bench(database)


def test_steers_with_gpssrc_0_and_good_guidance(bench):
    bench.poll()
    assert bench.drefs() == [(COURSE, 134.1), (HDEF, 0.5), (FROMTO, 1.0), (OVERRIDE, 1.0)]
    assert bench.steer.steering


def test_writes_the_engines_to_from(bench):
    """XPNAV1 run 4: with gps_fromto unwritten under the flag it reads OFF,
    X-Plane's HSI flag reads 0, and an armed NAV never captures."""
    for tf in (2, 1, 0):
        _set(bench.db, "FPLTF", tf)
        bench.poll()
        assert (FROMTO, float(tf)) in bench.drefs(), tf


def test_a_bad_to_from_is_written_to(bench):
    for flag in ("old", "bad", "fail"):
        _set(bench.db, "FPLTF", 2, **{flag: True})
        bench.poll()
        assert (FROMTO, 1.0) in bench.drefs(), flag
        assert bench.steer.steering, flag
        _set(bench.db, "FPLTF", 2)


def test_a_database_without_fpltf_writes_to(bench, monkeypatch):
    read = bench.parent.db_read

    def no_fpltf(key):
        if key == "FPLTF":
            raise KeyError(key)
        return read(key)
    monkeypatch.setattr(bench.parent, "db_read", no_fpltf)
    bench.poll()
    assert bench.drefs() == [(COURSE, 134.1), (HDEF, 0.5), (FROMTO, 1.0), (OVERRIDE, 1.0)]


def test_deviation_is_scaled_to_dots_with_its_sign(bench):
    # FPLCDI +/-1 full scale onto X-Plane's +/-2.5 dots; positive is needle
    # right on both (EXTCDI reads the dataref back with 0.4).
    for cdi, dots in ((1.0, 2.5), (-1.0, -2.5), (-0.3, -0.75), (0.0, 0.0)):
        bench.guidance(90.0, cdi)
        bench.poll()
        assert (HDEF, dots) in bench.drefs(), cdi


def test_written_at_the_rref_rate(bench):
    bench.poll()
    bench.drefs()
    for _ in range(4):
        bench.poll(dt=0.02)                 # the loop runs faster than 10 Hz
    assert bench.drefs() == []
    bench.poll(dt=0.03)                     # 0.11 s since the last send
    assert [d for d, _v in bench.drefs()] == [COURSE, HDEF, FROMTO, OVERRIDE]


def test_follows_a_new_needle_at_the_next_send(bench):
    bench.poll()
    bench.drefs()
    bench.guidance(200.0, -0.4)             # a plan edit: a new leg
    bench.poll()
    assert bench.drefs() == [(COURSE, 200.0), (HDEF, -1.0), (FROMTO, 1.0), (OVERRIDE, 1.0)]


def _cleared(bench, repeat=steer.CLEAR_REPEAT_S):
    """Poll past the clear's repeat window: every packet clears the flag,
    for the whole window, and then nothing more is sent."""
    sent = []
    for _ in range(int(round(repeat / 0.1)) + 5):
        bench.poll()
        sent.extend(bench.drefs())
    assert not bench.steer.steering
    assert sent and all(d == (OVERRIDE, 0.0) for d in sent), sent
    assert len(sent) >= int(repeat / 0.1) - 1
    bench.poll()
    assert bench.drefs() == []


def test_gpssrc_1_clears_the_flag_and_0_takes_it_back(bench):
    bench.poll()
    bench.drefs()
    _set(bench.db, "GPSSRC", 1)
    _cleared(bench)
    _set(bench.db, "GPSSRC", 0)
    bench.poll()
    assert (OVERRIDE, 1.0) in bench.drefs()


def test_each_bad_input_clears_the_flag(bench):
    for key in ("FPLCRS", "FPLCDI"):
        for flag in ("old", "bad", "fail"):
            bench.guidance(134.1, 0.2)
            bench.poll()
            assert (OVERRIDE, 1.0) in bench.drefs(), (key, flag)
            item = bench.db.get_raw_item(key)
            item.set(item.value[0], **{flag: True})
            _cleared(bench)


def test_no_active_leg_clears_the_flag(bench):
    bench.poll()
    bench.drefs()
    _set(bench.db, "FPLSTATE", 0)
    _cleared(bench)
    for state in (1, 2, 3, 4):                  # LEG, DIRECT, SUSP, OBS
        _set(bench.db, "FPLSTATE", state)
        bench.poll()
        assert (OVERRIDE, 1.0) in bench.drefs(), state


def test_a_fresh_database_does_not_steer(database):
    """The gateway's first seconds: GPSSRC 0, and FPLCRS and FPLCDI at their
    initial values, not yet written by the engine and not yet old."""
    sent = []
    clock = Clock()
    s = steer.Steer(plugin_base.PluginBase("xplane", {}, {}), sent.append,
                    clock=clock)
    for _ in range(5):
        clock.t += 0.1
        s.poll()
    assert sent == [] and not s.steering


def test_expired_guidance_clears_the_flag(bench):
    """The engine stopped writing: its keys outlive their tol."""
    bench.poll()
    bench.drefs()
    for key in ("FPLCRS", "FPLCDI"):
        bench.db.get_raw_item(key).timestamp -= 6.0     # tol is 5000 ms
    _cleared(bench)


def test_stop_without_start_sends_nothing(bench):
    """A plugin that refused to start (beside demo) never ran the loop."""
    bench.steer.stop()
    assert bench.drefs() == []


def test_stop_clears_the_flag(bench):
    bench.steer.start()
    bench.poll()
    bench.drefs()
    bench.steer.stop()
    assert bench.drefs() == [(OVERRIDE, 0.0)] * 3
    assert not bench.steer.steering


def test_a_pass_after_stop_sends_nothing(bench):
    """The loop's last pass may run after the caller's stop() (AER-9173)."""
    bench.steer.start()
    bench.poll()
    bench.steer.stop()
    bench.drefs()
    bench.poll(dt=1.0)
    assert bench.drefs() == []


def test_stop_during_a_pass_sends_the_clear_last(bench):
    """stop() runs on the caller's thread while the loop may be mid-pass.  A
    pass that read good guidance before the stop must not land its set after
    the stop's clears: X-Plane would keep flying a frozen needle (AER-9173)."""
    bench.steer.start()
    in_pass = threading.Event()
    release = threading.Event()
    send = bench.steer.send

    def slow_send(packet):
        if not in_pass.is_set():
            in_pass.set()
            release.wait(5.0)               # the loop thread is preempted here
        send(packet)
    bench.steer.send = slow_send
    bench.clock.t += 0.1
    loop = threading.Thread(target=bench.steer.poll, daemon=True)
    loop.start()
    assert in_pass.wait(5.0)
    stopper = threading.Thread(target=bench.steer.stop, daemon=True)
    stopper.start()
    stopper.join(0.2)                       # stop() goes as far as it can
    release.set()
    loop.join(5.0)
    stopper.join(5.0)
    assert bench.drefs()[-3:] == [(OVERRIDE, 0.0)] * 3
    assert not bench.steer.steering


def test_start_clears_a_flag_left_set_by_an_earlier_run(bench):
    _set(bench.db, "GPSSRC", 1)
    bench.steer.start()
    _cleared(bench)


def test_masks_x_planes_gps_while_steering_and_just_after(bench):
    gps = ("sim/cockpit/radios/gps_course_degtm",
           "sim/cockpit/radios/gps_hdef_dot",
           "sim/cockpit/radios/gps_fromto",
           "sim/cockpit2/radios/indicators/gps_flag_glideslope")
    other = ("sim/cockpit/radios/nav1_hdef_dot",
             "sim/cockpit2/gauges/indicators/altitude_ft_pilot")
    assert not any(bench.steer.masks(d) for d in gps + other)
    bench.poll()
    assert all(bench.steer.masks(d) for d in gps)
    assert not any(bench.steer.masks(d) for d in other)
    _set(bench.db, "GPSSRC", 1)
    bench.poll()
    assert all(bench.steer.masks(d) for d in gps)       # the echo may linger
    bench.clock.t += steer.CLEAR_REPEAT_S
    assert not any(bench.steer.masks(d) for d in gps)


def test_off_without_its_keys():
    class Parent:
        log = plugin_base.PluginBase("xplane", {}, {}).log

        def db_get_item(self, key):
            raise KeyError(key)

    assert steer.Steer(Parent(), lambda p: None).enabled is False


# --- the plugin against a stand-in X-Plane --------------------------------

SIM_COURSE = 134.1      # X-Plane's own navigator, while it is not overridden
SIM_HDEF = 0.75


def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class StandInXPlane:
    """Applies DREF writes.  Every frame its GPS rewrites its own course and
    deviation unless override_gps is set, and it streams every subscribed
    dataref's current value back."""

    def __init__(self, port):
        self.datarefs = {OVERRIDE: 0.0, COURSE: SIM_COURSE, HDEF: SIM_HDEF}
        self.subs = {}
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.02)
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop:
            try:
                data, addr = self.sock.recvfrom(1024)
            except socket.timeout:
                data = None
            except OSError:
                return
            with self.lock:
                if data and data[:4] == b"DREF" and len(data) == 509:
                    value, dref = struct.unpack("<xxxxxf500s", data)
                    self.datarefs[dref.rstrip(b"\x00").decode()] = value
                elif data and data[:4] == b"RREF" and len(data) == 413:
                    freq, index, dref = struct.unpack("<xxxxxii400s", data)
                    dref = dref.rstrip(b"\x00").decode()
                    if freq > 0:
                        self.subs[(addr, index)] = dref
                    else:
                        self.subs.pop((addr, index), None)
                if not self.datarefs[OVERRIDE]:
                    self.datarefs[COURSE] = SIM_COURSE
                    self.datarefs[HDEF] = SIM_HDEF
                for (to, index), dref in list(self.subs.items()):
                    self.sock.sendto(b"RREF," + struct.pack(
                        "<If", index, self.datarefs.get(dref, 0.0)), to)

    def get(self, dref):
        with self.lock:
            return self.datarefs.get(dref)

    def stop(self):
        self._stop = True
        self._thread.join(1.0)
        self.sock.close()


@pytest.fixture
def xplane():
    xp = StandInXPlane(_free_udp_port())
    yield xp
    xp.stop()


def _gateway(database, xp):
    parent = plugin_base.PluginBase("xplane", {}, {})
    parent.config = {
        "ipaddress": "127.0.0.1",
        "udp_in": _free_udp_port(),
        "udp_out": xp.sock.getsockname()[1],
        "send_interval": 0.05,
        "datarefs": {"EXTCRS": COURSE, "EXTCDI": [HDEF, 0.4]},
    }
    t = MainThread(parent)
    t.daemon = True
    t.start()
    return t


def _read(database, key):
    v = database.read(key)
    return round(v[0], 2), v[2]             # value, old


def _fresh_guidance(database, stop):
    """The engine's writes, kept fresh as the flight plan plugin would."""
    while not stop.wait(0.2):
        for key in ("FPLSTATE", "FPLCRS", "FPLCDI"):
            item = database.get_raw_item(key)
            item.set(item.value[0])


def test_the_plugin_steers_the_stand_in_and_hands_it_back(database, xplane):
    _set(database, "GPSSRC", 1)
    _set(database, "FPLSTATE", 1)
    _set(database, "FPLCRS", 200.0, old=False, bad=False, fail=False)
    _set(database, "FPLCDI", -0.2, old=False, bad=False, fail=False)
    stop = threading.Event()
    keeper = threading.Thread(target=_fresh_guidance, args=(database, stop),
                              daemon=True)
    keeper.start()
    t = _gateway(database, xplane)
    try:
        # GPSSRC 1: X-Plane's navigator, read back as it is.
        wait_until(lambda: _read(database, "EXTCRS") == (SIM_COURSE, False),
                   message="EXTCRS is X-Plane's own course")
        assert xplane.get(OVERRIDE) == 0.0

        _set(database, "GPSSRC", 0)
        wait_until(lambda: xplane.get(OVERRIDE) == 1.0,
                   message="override_gps set with GPSSRC 0")
        wait_until(lambda: round(xplane.get(COURSE), 2) == 200.0
                   and round(xplane.get(HDEF), 2) == -0.5,
                   message="X-Plane's GPS shows our needle")
        # The echo is not X-Plane's navigator: held old, never written.
        wait_until(lambda: database.read("EXTCRS")[2]
                   and database.read("EXTCDI")[2])
        time.sleep(0.3)     # Behaviour under test: replies keep arriving.
        assert _read(database, "EXTCRS") == (SIM_COURSE, True)

        _set(database, "FPLCDI", 0.4)       # the needle moves
        wait_until(lambda: round(xplane.get(HDEF), 2) == 1.0)

        _set(database, "GPSSRC", 1)
        wait_until(lambda: xplane.get(OVERRIDE) == 0.0,
                   message="override_gps cleared with GPSSRC 1")
        wait_until(lambda: _read(database, "EXTCRS") == (SIM_COURSE, False)
                   and _read(database, "EXTCDI") == (0.3, False),
                   timeout=steer.CLEAR_REPEAT_S + 2.0,
                   message="EXTCRS/EXTCDI live again after the clear")

        _set(database, "GPSSRC", 0)
        wait_until(lambda: xplane.get(OVERRIDE) == 1.0)
    finally:
        stop.set()
        t.stop()
        t.join(2.0)
        t.close()
    # Stop: the plugin's last packets clear the flag.
    wait_until(lambda: xplane.get(OVERRIDE) == 0.0,
               message="override_gps cleared when the plugin stops")
