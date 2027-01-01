"""tools/sitl_bench: the standing SITL's clutch relay and the bench's
autopilot switch (SITLBENCH1, AER-8757, fix-gateway#662)."""

import importlib.util
import os
import shutil
import socket
import struct
import sys
import threading
import time

import pytest

from fixgw import cfg

sys.path.insert(0, "tools/sitl_bench")
_spec = importlib.util.spec_from_file_location("sitlbench", "tools/sitl_bench/sitlbench.py")
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)
clutch = sb.clutch

SHIPPED = "src/fixgw/config"
THROTTLE = "sim/flightmodel/engine/ENGN_thro_use[0]"


# ------------------------------------------------------------ the rule ----

def test_eng_reading_needs_true_and_clean_flags():
    assert clutch.eng_reading("@rILENG;True;00000\n")
    assert clutch.eng_reading("@rILENG;True;10000")       # annunciate is not stale
    assert not clutch.eng_reading("@rILENG;False;00000")
    assert not clutch.eng_reading("@rILENG;True;01000")    # old
    assert not clutch.eng_reading("@rILENG;True;00100")    # bad
    assert not clutch.eng_reading("@rILENG;True;00010")    # failed
    assert not clutch.eng_reading("@rILENG!001")
    assert not clutch.eng_reading("@rAPENG;True;00000")
    assert not clutch.eng_reading("")


def test_heartbeat_reading():
    assert clutch.heartbeat("@rAPHBEAT;1234;00000\n") == "1234"
    assert clutch.heartbeat("@rAPHBEAT;1234;01000") is None    # old
    assert clutch.heartbeat("@rILENG;True;00000") is None


def test_clutch_in_needs_all_three_fresh():
    now = 100.0
    assert clutch.clutch_in(now, now - 0.1, now - 0.1, now - 0.1)
    assert not clutch.clutch_in(now, None, now, now)
    assert not clutch.clutch_in(now, now, None, now)
    assert not clutch.clutch_in(now, now, now, None)
    assert not clutch.clutch_in(now, now - 0.6, now, now)    # ILENG not engaged
    assert not clutch.clutch_in(now, now, now - 0.6, now)    # APHBEAT stopped
    assert not clutch.clutch_in(now, now, now, now - 0.6)    # SITL stopped writing


def test_only_the_yoke_and_its_override_are_ever_passed():
    for name in clutch.YOKE + (clutch.OVERRIDE,):
        p = clutch.dref_packet(name, 0.25)
        assert clutch.dref_name(p) == name
        assert clutch.route_from_sitl(p, True) == ("yoke", p)
        assert clutch.route_from_sitl(p, False) == ("held", name)
    for name in (THROTTLE, "sim/cockpit2/controls/flap_ratio",
                 "sim/operation/override/override_throttles"):
        p = clutch.dref_packet(name, 1.0)
        assert clutch.route_from_sitl(p, True) == ("drop", name)
    for head in (b"DSEL", b"RREF"):
        p = head + b"0" + b"\0" * 16
        assert clutch.route_from_sitl(p, False) == ("xplane", p)
    # SITL de-selects the rows it does not use, row 18 (the gateway's AOA)
    # among them: never passed.
    usel = b"USEL0" + struct.pack("<i", 18)
    assert clutch.route_from_sitl(usel, True) == ("drop", "USEL")
    assert clutch.route_from_sitl(b"CMND0sim/none", True)[0] == "drop"


def test_a_sitl_dref_parses_as_sent():
    """SITL's own framing (SIM_XPlane.cpp send_dref): "DREF0", a float, 500
    bytes of name."""
    p = b"DREF0" + struct.pack("<f", -0.5) + b"sim/joystick/yoke_roll_ratio".ljust(500, b"\0")
    assert clutch.dref_name(p) == "sim/joystick/yoke_roll_ratio"
    assert clutch.route_from_sitl(p, True)[0] == "yoke"


# ------------------------------------------------- the relay, on loopback ----

def _udp(port=0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))
    s.settimeout(0.05)
    return s


def _drain(s):
    out = []
    while True:
        try:
            out.append(s.recvfrom(65535))
        except socket.timeout:
            return out


class FakeNetfix(threading.Thread):
    """Answers @rILENG with the value and flags of the moment, and @rAPHBEAT
    with a count that moves at each read while ``beating``."""

    def __init__(self):
        super().__init__(daemon=True)
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.reply = "@rILENG;False;00000"
        self.answer = True
        self.beating = True
        self.hb = 0

    def run(self):
        conn, _ = self.srv.accept()
        f = conn.makefile("rwb", buffering=0)
        while True:
            line = f.readline()
            if not line:
                return
            while not self.answer:
                time.sleep(0.01)
            if line.startswith(b"@rAPHBEAT"):
                if self.beating:
                    self.hb += 1
                f.write(("@rAPHBEAT;%d;00000\n" % self.hb).encode())
            else:
                f.write((self.reply + "\n").encode())


@pytest.fixture
def rig():
    xp, gw, sitl = _udp(), _udp(), _udp()
    nf = FakeNetfix()
    nf.start()
    probe = [_udp(), _udp()]
    data_port, cmd_port = (s.getsockname()[1] for s in probe)
    for s in probe:
        s.close()
    relay = clutch.Relay("127.0.0.1", data_in=("127.0.0.1", data_port),
                         sitl_cmd=("127.0.0.1", cmd_port), sitl_data=sitl.getsockname(),
                         gateway_data=gw.getsockname(), netfix=("127.0.0.1", nf.port),
                         xplane_port=xp.getsockname()[1])
    stop = {"v": False}
    t = threading.Thread(target=relay.run, kwargs={"stop": lambda: stop["v"]}, daemon=True)
    t.start()
    to_relay = _udp()
    r = dict(xp=xp, gw=gw, sitl=sitl, nf=nf, relay=relay, data=("127.0.0.1", data_port),
             cmd=("127.0.0.1", cmd_port), send=to_relay)
    yield r
    stop["v"] = True
    t.join(2)
    for s in (xp, gw, sitl, to_relay):
        s.close()


def _sitl_frame(r, roll=0.3, throttle=0.9):
    """One frame of SITL's writes after a DATA packet, as the map makes them."""
    for name, v in ((clutch.OVERRIDE, 1.0), ("sim/joystick/yoke_roll_ratio", roll),
                    ("sim/joystick/yoke_pitch_ratio", -0.1), (THROTTLE, throttle)):
        r["send"].sendto(clutch.dref_packet(name, v), r["cmd"])


def _written(packets):
    """(name, value) of each DREF X-Plane received."""
    out = []
    for p, _ in packets:
        name = clutch.dref_name(p)
        if name:
            out.append((name, round(struct.unpack_from("<f", p, 5)[0], 3)))
    return out


def _fly(r, seconds, **kw):
    end = time.monotonic() + seconds
    got = []
    while time.monotonic() < end:
        _sitl_frame(r, **kw)
        time.sleep(0.02)
        got += _drain(r["xp"])
    return got


def test_data_reaches_the_gateway_and_sitl(rig):
    row = b"DATA*" + struct.pack("<i8f", 18, 4.5, 0, 0, 0, 0, 0, 0, 0)
    rig["send"].sendto(row, rig["data"])
    time.sleep(0.2)
    assert [p for p, _ in _drain(rig["gw"])] == [row]
    assert [p for p, _ in _drain(rig["sitl"])] == [row]
    rig["send"].sendto(b"RREF0" + b"\0" * 8, rig["data"])     # not DATA: not copied
    time.sleep(0.2)
    assert _drain(rig["gw"]) == [] and _drain(rig["sitl"]) == []


def test_out_the_yoke_never_reaches_xplane_and_the_override_is_released(rig):
    time.sleep(0.2)
    start = _written(_drain(rig["xp"]))
    assert start == [(clutch.OVERRIDE, 0.0)] * 3              # released at start
    got = _written(_fly(rig, 1.0))
    assert got == []                                           # ILENG false: nothing
    assert rig["relay"].counts["held"] > 0


def test_in_on_ileng_passes_the_yoke_never_the_throttle(rig):
    time.sleep(0.2)
    _drain(rig["xp"])
    rig["nf"].reply = "@rILENG;True;00000"
    got = _written(_fly(rig, 1.0))
    names = {n for n, _ in got}
    assert ("sim/joystick/yoke_roll_ratio", 0.3) in got
    assert clutch.OVERRIDE in names
    assert THROTTLE not in names
    assert rig["relay"].engaged


def test_disengage_releases_at_once(rig):
    rig["nf"].reply = "@rILENG;True;00000"
    _fly(rig, 1.0)
    assert rig["relay"].engaged
    rig["nf"].reply = "@rILENG;False;00000"
    got = _written(_fly(rig, 0.6))
    assert (clutch.OVERRIDE, 0.0) in got
    assert not rig["relay"].engaged
    after = _written(_fly(rig, 0.5))
    assert after == []


def test_an_old_ileng_is_not_engaged(rig):
    rig["nf"].reply = "@rILENG;True;01000"
    _fly(rig, 1.0)
    assert not rig["relay"].engaged


def test_a_quiet_gateway_releases(rig):
    rig["nf"].reply = "@rILENG;True;00000"
    _fly(rig, 1.0)
    assert rig["relay"].engaged
    rig["nf"].answer = False                  # the gateway hangs
    got = _written(_fly(rig, 1.0))
    assert (clutch.OVERRIDE, 0.0) in got
    assert not rig["relay"].engaged


def test_the_heartbeat_stopping_releases(rig):
    """AP LIMIT stops APHBEAT so the clutch drops even if the inner loop
    ignores the disengage (doc/flight_guidance.md 9.5, level 1)."""
    rig["nf"].reply = "@rILENG;True;00000"
    _fly(rig, 1.0)
    assert rig["relay"].engaged
    rig["nf"].beating = False                 # ILENG still true
    got = _written(_fly(rig, 1.0))
    assert (clutch.OVERRIDE, 0.0) in got
    assert not rig["relay"].engaged
    assert _written(_fly(rig, 0.5)) == []


def test_sitl_stopping_releases(rig):
    rig["nf"].reply = "@rILENG;True;00000"
    _fly(rig, 1.0)
    assert rig["relay"].engaged
    _drain(rig["xp"])
    time.sleep(0.8)                           # no frames from SITL
    got = _written(_drain(rig["xp"]))
    assert (clutch.OVERRIDE, 0.0) in got
    assert not rig["relay"].engaged


# ---------------------------------------------- SITL's clock (ILCAPS2) ----

def _times(mission, *rows):
    """A DATA packet: row 1 with ``mission`` as its mission time, then rows."""
    return b"DATA*" + struct.pack("<i8f", 1, 9.0, mission, mission, mission, 0, 0, 0, 0) \
        + b"".join(rows)


def _mission(packet):
    return struct.unpack_from("<f", packet, 5 + clutch.MISSION)[0]


def test_sitl_clock_follows_xplane_while_it_moves():
    c = clutch.SitlClock()
    assert c.stamp(100.0, 5.0) == 100.0
    assert c.stamp(100.02, 5.03) == pytest.approx(100.02)   # X-Plane's time, not the relay's
    assert c.stamp(100.04, 5.04) == pytest.approx(100.04)


def test_sitl_clock_runs_on_wall_time_through_a_pause():
    c = clutch.SitlClock()
    c.stamp(100.0, 0.0)
    assert c.stamp(100.0, 0.05) == 100.0              # one repeated frame: not a pause
    assert c.stamp(100.0, 10.0) == pytest.approx(100.0 + 10.0 - c.FROZEN_S)
    assert c.stamp(100.0, 20.0) == pytest.approx(100.0 + 20.0 - c.FROZEN_S)
    # released: X-Plane's time runs on from where it stopped, SITL's never
    # goes back
    assert c.stamp(100.02, 20.02) == pytest.approx(100.02 + 20.02 - c.FROZEN_S)
    assert c.stamp(100.04, 20.04) == pytest.approx(100.04 + 20.02 - c.FROZEN_S)


def test_restamp_changes_only_the_mission_time():
    c = clutch.SitlClock()
    aoa = struct.pack("<i8f", 18, 4.5, 0, 0, 0, 0, 0, 0, 0)
    first = clutch.restamp(_times(50.0, aoa), c, 0.0)
    assert first == _times(50.0, aoa)
    later = clutch.restamp(_times(50.0, aoa), c, 8.1)
    assert _mission(later) == pytest.approx(58.0)
    assert later[:5 + clutch.MISSION] == first[:5 + clutch.MISSION]
    assert later[5 + clutch.MISSION + 4:] == first[5 + clutch.MISSION + 4:]
    assert clutch.restamp(b"RREF0abc", c, 9.0) == b"RREF0abc"
    assert clutch.restamp(b"DATA*" + aoa, c, 9.0) == b"DATA*" + aoa   # no row 1


def test_a_paused_xplane_reaches_sitl_with_its_clock_running(rig):
    for i in range(12):
        rig["send"].sendto(_times(300.0), rig["data"])
        time.sleep(0.05)
    time.sleep(0.2)
    sitl = [_mission(p) for p, _ in _drain(rig["sitl"])]
    gw = [_mission(p) for p, _ in _drain(rig["gw"])]
    assert gw == [300.0] * 12                     # the gateway's copy as X-Plane sent it
    assert sitl[0] == 300.0 and sitl[-1] > 300.3
    assert sitl == sorted(sitl)


# ------------------------------------------- the bridge's writes (ILCAPS2) ----

class Pipe:
    """A non-blocking fd's writes: ``takes`` bytes per call, None for a full
    buffer (BlockingIOError), in turn."""

    def __init__(self, takes):
        self.takes = list(takes)
        self.got = bytearray()

    def write(self, b):
        n = self.takes.pop(0) if self.takes else len(b)
        if n is None:
            raise BlockingIOError
        self.got += b[:n]
        return min(n, len(b))


def test_a_short_write_keeps_the_rest():
    p = Pipe([3, None, 2])
    box = sb.Outbox(p.write)
    box.put(b"\xfd\x09abcdefghij")              # 3 written, then the buffer full
    assert bytes(p.got) == b"\xfd\x09a" and bytes(box.pending) == b"bcdefghij"
    box.put(b"KL")                                # 2 more, then all of it
    assert bytes(p.got) == b"\xfd\x09abcdefghijKL" and not box.pending
    assert box.written == 14 and box.dropped == 0


def test_a_full_buffer_waits_and_never_drops():
    p = Pipe([None] * 3)
    box = sb.Outbox(p.write)
    for chunk in (b"one", b"two", b"three"):
        box.put(chunk)
    assert p.got == b"" and bytes(box.pending) == b"onetwothree"
    box.flush()                                   # the reader back
    assert bytes(p.got) == b"onetwothree" and box.dropped == 0


def test_a_backlog_with_nobody_reading_is_dropped_whole():
    p = Pipe([None] * 100)
    box = sb.Outbox(p.write, limit=10)
    box.put(b"12345678")
    box.put(b"9abc")                              # past the limit: all of it goes
    assert not box.pending and box.dropped == 12
    p.takes = []                                  # the reader back
    box.put(b"live")
    box.flush()
    assert bytes(p.got) == b"live"


def test_the_bridge_delivers_every_byte_to_a_slow_reader(tmp_path, monkeypatch):
    """SITL's stream through the real pty to a plugin that reads late and
    slowly: what the plugin reads is the stream, byte for byte. The pty takes
    about 16 kB, so the burst fills it three times over; SITL sends about
    3 kB a second."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    monkeypatch.setattr(sb, "SERIAL0", srv.getsockname()[1])
    link = str(tmp_path / "ttyFC")
    bridge = sb.Bridge(link)
    bridge.paused = False
    bridge.start()
    conn, _ = srv.accept()
    stream = bytes((i * 7 + i // 251) % 256 for i in range(48000))
    reader = os.open(link, os.O_RDONLY | os.O_NOCTTY)
    os.set_blocking(reader, False)
    conn.sendall(stream)
    time.sleep(0.5)                               # a plugin busy elsewhere
    got = bytearray()
    end = time.monotonic() + 20
    while len(got) < len(stream) and time.monotonic() < end:
        time.sleep(0.01)
        try:
            got += os.read(reader, 1024)
        except BlockingIOError:
            pass
    os.close(reader)
    conn.close()
    assert len(got) == len(stream) and bytes(got) == stream
    assert bridge.up.dropped == 0 and bridge.bytes_up == len(stream)


# ------------------------------------------------------------ yielding ----

def test_session_flying_from_health():
    assert sb.session_flying({"flying": None, "queue": []}) is None
    assert sb.session_flying({"flying": {"id": "d4075b92edd2", "issue": "AER-8618"}}) \
        == "d4075b92edd2"
    assert sb.session_flying(None) is None


def test_want_ours():
    assert sb.want_ours("ours", False, None, set(), None)
    assert not sb.want_ours("xplane", False, None, set(), None)
    assert not sb.want_ours("ours", True, None, set(), None)            # a dry run's hold
    assert not sb.want_ours("ours", False, "abc", set(), 0.0)           # a session flies
    assert sb.want_ours("ours", False, "abc", {"abc"}, 0.0)             # ours flies through
    assert not sb.want_ours("ours", False, None, set(), sb.RETURN_S - 1)  # just ended
    assert sb.want_ours("ours", False, None, set(), sb.RETURN_S)
    assert not sb.want_ours("attitude", False, None, set(), None)       # no SITL for it


def test_position_wanted():
    pw = sb.position_wanted
    assert pw("attitude", False, None, set(), None) == "attitude"
    assert pw("attitude", True, None, set(), None) == "xplane"          # a dry run's hold
    assert pw("attitude", False, "abc", set(), 0.0) == "xplane"         # a session flies
    assert pw("attitude", False, "abc", {"abc"}, 0.0) == "attitude"     # flown through
    assert pw("attitude", False, None, set(), sb.RETURN_S - 1) == "xplane"
    assert pw("attitude", False, None, set(), sb.RETURN_S) == "attitude"
    assert pw("xplane", False, "abc", {"abc"}, 0.0) == "xplane"
    assert pw("ours", False, None, set(), None) == "ours"


# ---------------------------------------------------------- the switch ----

PREFS_CUSTOM = """\
includes:
  TESSERA_CONFIG: connections/tessera.yaml

enabled:
  XPLANE: true
  DEMO: false
  FLIGHTPLAN: true
"""
XPLANE_CUSTOM = """\
xplane:
    ipaddress: 10.110.10.167  # bench-only
    crossfill:
        enabled: true
"""


@pytest.fixture
def bench(tmp_path):
    """The shipped preferences and xplane config with the Beelink's kind of
    overlays, and the switch lines added as install adds them."""
    conn = tmp_path / "connections"
    conn.mkdir()
    shutil.copy(os.path.join(SHIPPED, "preferences.yaml"), tmp_path / "preferences.yaml")
    shutil.copy(os.path.join(SHIPPED, "connections", "xplane.yaml"), conn / "xplane.yaml")
    shutil.copy(os.path.join(SHIPPED, "connections", "mavlink.yaml"), conn / "mavlink.yaml")
    (tmp_path / "preferences.yaml.custom").write_text(
        sb.insert_after(PREFS_CUSTOM, "enabled:", sb.PREFS_BLOCK))
    (conn / "xplane.yaml.custom").write_text(
        sb.insert_after(XPLANE_CUSTOM, "xplane:", sb.XPLANE_BLOCK))
    return str(tmp_path / "preferences.yaml"), str(conn / "xplane.yaml")


def test_install_lines_load_as_xplane(bench):
    prefs, xp = bench
    assert sb.effective(prefs, xp) == sb.expected("xplane") == {
        "GUIDANCE": False, "MAVLINK": False, "XPLANE_INNER": False, "udp_in": 49001,
        "autopilot": True, "commands": True}
    x = cfg.load_file(xp)[0]["xplane"]
    assert x["ipaddress"] == "10.110.10.167" and x["crossfill"]["enabled"] is True


def test_the_switch_round_trips(bench):
    prefs, xp = bench
    before = sb.read(prefs + ".custom"), sb.read(xp + ".custom")
    changed = sb.write_position("ours", prefs, xp)
    assert sorted(changed) == ["GUIDANCE", "MAVLINK", "commands", "udp_in"]
    # XPSYNC1: in ours the adapter stays on, targets only
    assert sb.effective(prefs, xp) == {"GUIDANCE": True, "MAVLINK": True, "XPLANE_INNER": False,
                                       "udp_in": 49011, "autopilot": True, "commands": False}
    assert sb.write_position("ours", prefs, xp) == []        # nothing to restart for
    sb.write_position("xplane", prefs, xp)
    assert (sb.read(prefs + ".custom"), sb.read(xp + ".custom")) == before


def test_ours_loads_the_adapter_targets_only(bench):
    """XPSYNC1 (fix-gateway#713): the autopilot block the gateway loads in
    the guidance-computer position."""
    prefs, xp = bench
    sb.write_position("ours", prefs, xp)
    block = cfg.load_file(xp)[0]["xplane"]["autopilot"]
    assert block["enabled"] is True and block["commands"] is False


# The switch lines install wrote before XPSYNC1, left in ours.
OLD_XPLANE_BLOCK = """\
    udp_in: 49011  # sitlbench
    autopilot:
        enabled: false  # sitlbench
"""


def test_old_switch_lines_get_the_commands_line_and_then_switch(bench):
    prefs, xp = bench
    sb.write_file(xp + ".custom", sb.insert_after(XPLANE_CUSTOM, "xplane:", OLD_XPLANE_BLOCK))
    with pytest.raises(KeyError):               # the service refuses old lines
        sb.write_position("ours", prefs, xp)
    sb.write_file(xp + ".custom", sb.add_commands_line(sb.read(xp + ".custom")))
    assert "        enabled: false  # sitlbench\n        commands: true  # sitlbench\n" in \
        sb.read(xp + ".custom")
    sb.write_position("ours", prefs, xp)
    assert sb.effective(prefs, xp)["autopilot"] is True
    assert sb.effective(prefs, xp)["commands"] is False
    sb.write_position("xplane", prefs, xp)
    assert sb.effective(prefs, xp) == sb.expected("xplane")


def test_ours_on_a_gateway_without_targets_only_turns_the_adapter_off(bench, monkeypatch):
    """An older fixgw would ignore commands: false and run the whole adapter
    as a second autopilot source, so ours falls back to the adapter off."""
    prefs, xp = bench
    monkeypatch.setattr(sb, "targets_only", lambda: False)
    sb.write_position("ours", prefs, xp)
    assert sb.effective(prefs, xp)["autopilot"] is False
    monkeypatch.setattr(sb, "targets_only", lambda: True)
    sb.write_position("ours", prefs, xp)
    assert sb.effective(prefs, xp)["autopilot"] is True
    assert sb.effective(prefs, xp)["commands"] is False


def test_attitude_on_a_gateway_without_targets_only_turns_the_adapter_off(bench, monkeypatch):
    """XPSYNC2: beside X-Plane's inner loop, an older fixgw's whole adapter
    would press X-Plane's autopilot commands under our flight director, so
    attitude falls back to the adapter off, as before."""
    prefs, xp = bench
    monkeypatch.setattr(sb, "targets_only", lambda: False)
    sb.write_position("attitude", prefs, xp)
    assert sb.effective(prefs, xp)["autopilot"] is False
    assert sb.effective(prefs, xp)["XPLANE_INNER"] is True
    monkeypatch.setattr(sb, "targets_only", lambda: True)
    sb.write_position("attitude", prefs, xp)
    assert sb.effective(prefs, xp)["autopilot"] is True
    assert sb.effective(prefs, xp)["commands"] is False


def test_no_position_with_the_guidance_computer_loads_xplanes_commands():
    """Wherever the guidance computer holds the AP keys, the adapter is off
    or targets only: never a second autopilot source."""
    for position, v in sb.POSITIONS.items():
        if v["prefs"]["GUIDANCE"] == "true":
            assert v["xplane"]["enabled"] == "false" or v["xplane"]["commands"] == "false", \
                position


def test_this_gateway_has_targets_only():
    assert sb.targets_only() is True


def test_the_attitude_position_is_ours_on_xplanes_servos(bench):
    """ATTX1: the guidance computer on, X-Plane's inner loop on, no MAVLink,
    and the gateway on 49001 (no relay). XPSYNC2 (fix-gateway#776): X-Plane's
    autopilot adapter on, targets only, as in ours."""
    prefs, xp = bench
    before = sb.read(prefs + ".custom"), sb.read(xp + ".custom")
    changed = sb.write_position("attitude", prefs, xp)
    assert sorted(changed) == ["GUIDANCE", "XPLANE_INNER", "commands"]
    assert sb.effective(prefs, xp) == {"GUIDANCE": True, "MAVLINK": False, "XPLANE_INNER": True,
                                       "udp_in": 49001, "autopilot": True, "commands": False}
    block = cfg.load_file(xp)[0]["xplane"]["autopilot"]
    assert block["enabled"] is True and block["commands"] is False
    sb.write_position("ours", prefs, xp)
    assert sb.effective(prefs, xp)["XPLANE_INNER"] is False
    sb.write_position("xplane", prefs, xp)
    assert (sb.read(prefs + ".custom"), sb.read(xp + ".custom")) == before


def test_the_core_position_is_attitude_without_xplanes_inner_loop(bench):
    """ILOOP2: the guidance computer on, no inner loop in the gateway (the
    box runs beside it, over netfix), no MAVLink, the gateway on 49001, the
    adapter targets only."""
    prefs, xp = bench
    before = sb.read(prefs + ".custom"), sb.read(xp + ".custom")
    sb.write_position("core", prefs, xp)
    assert sb.effective(prefs, xp) == {"GUIDANCE": True, "MAVLINK": False, "XPLANE_INNER": False,
                                       "udp_in": 49001, "autopilot": True, "commands": False}
    assert sorted(sb.write_position("attitude", prefs, xp)) == ["XPLANE_INNER"]
    sb.write_position("xplane", prefs, xp)
    assert (sb.read(prefs + ".custom"), sb.read(xp + ".custom")) == before


def test_the_box_runs_only_in_core_and_lets_go_before_the_gateway_changes(monkeypatch):
    """The service starts the box on entering core, stops it before any
    other position is applied, and tends it while in core."""
    events = []

    class FakeBox:
        def start(self):
            events.append("box start")

        def stop(self):
            events.append("box stop")

        def tend(self, now):
            events.append("box tend")

        def alive(self):
            return False
    svc = sb.Service.__new__(sb.Service)
    svc.box, svc.ours, svc.rest = FakeBox(), False, "attitude"
    monkeypatch.setattr(sb, "apply", lambda position, **kw: events.append("apply " + position))
    for want in ("core", "core", "attitude"):
        svc.settle(want, 0.0)
    assert events == ["box stop", "apply core", "box start", "box tend",
                      "box stop", "apply attitude"]


def test_a_box_that_refused_waits_before_it_is_started_again(monkeypatch):
    box = sb.Box(base="/nonexistent")
    started = []
    monkeypatch.setattr(box, "start", lambda: started.append(1))

    class Done:
        returncode = 2

        def poll(self):
            return 2
    box.proc = Done()
    box.tend(100.0)
    assert started == [] and box.next_try == 100.0 + sb.BOX_REFUSED_S
    box.tend(100.0 + sb.BOX_REFUSED_S)
    assert started == [1]


def test_a_file_without_the_lines_is_refused(bench, tmp_path):
    prefs, xp = bench
    sb.write_file(prefs + ".custom", PREFS_CUSTOM)
    with pytest.raises(KeyError):
        sb.write_position("ours", prefs, xp)


def test_a_switch_that_would_not_load_is_put_back(bench):
    prefs, xp = bench
    text = sb.read(xp + ".custom")
    # a hand edit after install: the tagged line now sits under another block
    broken = text.replace("    udp_in: 49001  # sitlbench\n", "") \
        + "    nav:\n        udp_in: 49001  # sitlbench\n"
    sb.write_file(xp + ".custom", broken)
    with pytest.raises(RuntimeError):
        sb.write_position("ours", prefs, xp)
    assert sb.read(xp + ".custom") == broken
    assert sb.effective(prefs, xp)["GUIDANCE"] is False


def test_the_mavlink_overlay_is_an_inner_loop_and_nothing_else(tmp_path):
    shutil.copy(os.path.join(SHIPPED, "connections", "mavlink.yaml"), tmp_path / "mavlink.yaml")
    (tmp_path / "mavlink.yaml.custom").write_text(
        sb.MAVLINK_OVERLAY.format(tty="/home/pyefis/sitlbench/ttyFC"))
    m = cfg.load_file(str(tmp_path / "mavlink.yaml"))[0]["mavlink"]
    assert m["type"] == "serial" and m["port"] == "/home/pyefis/sitlbench/ttyFC"
    opts = m["options"]
    assert opts["inner_loop"] is True
    for k in ("airspeed", "groundspeed", "gps", "ahrs", "accel", "pressure", "autopilot"):
        assert opts[k] is False, k


def test_the_parameters_parse():
    p = dict(sb.params_of("tools/sitl_bench/sitlbench.parm"))
    assert p["SERVO3_FUNCTION"] == 1.0 and p["TECS_SPDWEIGHT"] == 0.0
    assert p["PTCH_RATE_FF"] == pytest.approx(1.35914)


BENCH_VS_KT = 65.0      # the Beelink's profile, IAS.Vs (AER-8909, 2026-12-25)
BENCH_GUARD_KT = 78.0   # xplane-bench's low-airspeed guard, 1.3 x Vs0 60
KT = 1.943844           # m/s to kt


def _sqrt_sigma(alt_ft):
    """ArduPlane's airspeed over X-Plane's IAS on this bench (doc/sitl_bench.md)."""
    return (1 - 6.8756e-6 * alt_ft) ** (4.2559 / 2)


def test_the_guidance_minimum_acts_before_arduplanes_floor():
    """ILALT1 (AER-8984): TECS goes to speed priority below 0.9 x AIRSPEED_MIN as
    it reads (AP_TECS.cpp _detect_underspeed). That must sit under FGCSPD's
    minimum, or ArduPlane descends first and nothing says "Min speed" (xp3), and
    stay over the stall as the backstop with FGCSPD off."""
    from fixgw.plugins.guidance import laws
    p = dict(sb.params_of("tools/sitl_bench/sr22.parm"))
    vmin = laws.min_speed(BENCH_VS_KT, laws.STALL_K, 1.0)
    assert vmin == pytest.approx(84.5)
    assert p["AIRSPEED_STALL"] * KT == pytest.approx(BENCH_VS_KT, abs=0.5)
    for alt_ft in range(0, 10001, 1000):
        onset = 0.9 * p["AIRSPEED_MIN"] * KT / _sqrt_sigma(alt_ft)
        assert onset <= vmin - 3.0, alt_ft
        assert onset >= 1.05 * BENCH_VS_KT, alt_ft
    # at the bench's 8,000 ft the backstop is clear of the driver's guard
    assert 0.9 * p["AIRSPEED_MIN"] * KT / _sqrt_sigma(8000) > BENCH_GUARD_KT
    # TECS caps the descent the protection asks for: the SR22 at idle sank
    # 1,310 fpm at 104 KIAS (xp3)
    assert p["TECS_SINK_MAX"] * 196.85 >= 1310


def test_the_map_writes_no_throttle_and_no_flaps():
    text = sb.read("tools/sitl_bench/xplane_plane.json")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    import json
    names = set(json.loads(body)) - {"settings"}
    assert names == set(clutch.CLUTCHED)
