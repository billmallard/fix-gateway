"""What the autopilot adapters share (PROV4, AER-7018).

Both autopilot sources, X-Plane (plugins/xplane/autopilot.py) and ArduPlane
(plugins/mavlink/autopilot.py), speak the same AP* contract
(doc/autopilot_keys.md): they need the same keys in the database, write the
same state keys, and refuse a request on APMSG the same way. These tests pin
that shared behaviour from outside, with literals, so a change to where the
contract lives cannot change what either adapter does: the keys each checks
for, the error each logs when keys are missing, the keys each publishes, and
the message and log line each refusal makes.
"""

import logging
from pathlib import Path
from types import SimpleNamespace

import yaml

import fixgw.plugin as plugin_base
from fixgw import autopilot as contract
from fixgw.plugins.mavlink import autopilot as mav_ap
from fixgw.plugins.xplane import autopilot as xp_ap

# The keys X-Plane publishes, in the order the adapter checks for them.
XPLANE_STATE = ("APENG", "FDENG", "YDENG", "APLAT", "APLATARM", "APVERT",
                "APVERTARM", "APALTCAP", "APALTREF", "FDPITCH", "FDROLL",
                "APCAPS", "APMSG", "APDISC", "APDISCSRC")
# ArduPlane has no held-altitude report and no flight director.
MAVLINK_STATE = ("APENG", "FDENG", "YDENG", "APLAT", "APLATARM", "APVERT",
                 "APVERTARM", "APALTCAP", "APCAPS", "APMSG", "APDISC",
                 "APDISCSRC")
READ = ("APCMD",)
XPLANE_TARGETS = ("ALTSEL", "VSSEL", "IASSEL", "HEADBUG", "NAV1CRS",
                  "NAV2CRS", "BARO")

XPLANE_CRUISE = {
    "servos_on": 1, "fd_mode": 2, "yd_on": 0,
    "heading_status": 2, "heading_hold_status": 0, "track_status": 0,
    "nav_status": 0, "gpss_status": 0, "backcourse_status": 0,
    "roll_status": 0, "rate_status": 0, "attitude_status": 0,
    "approach_status": 0,
    "pitch_status": 0, "vvi_status": 0, "speed_status": 0,
    "altitude_hold_status": 2, "glideslope_status": 0, "vnav_status": 0,
    "fd_pitch": 2.5, "fd_roll": -4.0, "alt_hold": 3500.0,
    "alt_dial": 4500.0, "vvi_dial": 0.0, "ias_dial": 100.0,
    "hdg_dial": 90.0, "nav1_obs": 180.0, "nav2_obs": 270.0, "baro": 29.92,
    "hsi_source": 2, "hsi_signal": 1, "nav1_type": 0, "nav2_type": 0,
    "ap_type": 2, "single_axis": 0, "has_yd": 0,
}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Probe:
    """A parent whose database has every key except ``missing``, and which
    records the keys the adapter asked for."""

    def __init__(self, name, missing=()):
        self.log = logging.getLogger("test.%s" % name)
        self.missing = set(missing)
        self.asked = []
        self.subscribed = []

    def db_get_item(self, key):
        self.asked.append(key)
        if key in self.missing:
            raise KeyError(key)
        return SimpleNamespace(timestamp=0, value=("",))

    def db_read(self, key):
        return (0, False, False, False, False, False)

    def db_callback_add(self, key, function, udata=None):
        self.subscribed.append(key)


class Recorder(plugin_base.PluginBase):
    """The plugin's database API on the real database, recording writes."""

    def __init__(self, name):
        super().__init__(name, {}, {})
        self.writes = []
        self.log = logging.getLogger("test.%s" % name)

    def db_write(self, key, value):
        self.writes.append(key)
        super().db_write(key, value)


def xplane(database):
    parent = Recorder("xplane")
    clock = Clock()
    adapter = xp_ap.Autopilot(parent, lambda packet: None, clock=clock)
    return adapter, parent, clock


def xplane_reply(adapter, clock, dt=0.05):
    clock.t += dt
    for i, (name, _dref) in enumerate(xp_ap.DATAREFS):
        adapter.feed(xp_ap.AP_RREF_BASE + i, XPLANE_CRUISE[name])
    adapter.publish()


def mavlink(database):
    parent = Recorder("mavlink")
    parent.quorum = SimpleNamespace(leader=True)
    clock = Clock()
    adapter = mav_ap.Autopilot(parent, clock=clock)
    mav = SimpleNamespace(parent=parent, _apstat="ARMED", _apwpv=True,
                          _apmodes={})
    return adapter, mav, parent, clock


def press(database, request):
    """What a head does: one APCMD line, its seq one past the bus's."""
    line = database.read("APCMD")[0].split()
    seq = int(line[0]) if line and line[0].isdigit() else 0
    database.write("APCMD", "%d %s" % (seq + 1, request))


# --------------------------------------------------------------------------
# The keys each adapter needs, and what it says when they are missing
# --------------------------------------------------------------------------
def test_xplane_checks_its_state_request_and_target_keys():
    parent = Probe("xplane")
    assert xp_ap.Autopilot(parent, lambda p: None).enabled is True
    # The last is the request channel taking APCMD's write at start.
    assert tuple(parent.asked) == XPLANE_STATE + READ + XPLANE_TARGETS \
        + ("APCMD",)
    assert parent.subscribed == ["APCMD"]


def test_mavlink_checks_its_state_and_request_keys():
    parent = Probe("mavlink")
    assert mav_ap.Autopilot(parent).enabled is True
    assert tuple(parent.asked) == MAVLINK_STATE + READ + ("APCMD",)
    assert parent.subscribed == ["APCMD"]


def test_mavlink_runs_without_the_keys_it_does_not_provide():
    parent = Probe("mavlink", missing=("APALTREF", "FDPITCH", "FDROLL"))
    assert mav_ap.Autopilot(parent).enabled is True


def test_xplane_missing_keys_message(caplog):
    parent = Probe("xplane", missing=("FDROLL", "APCMD", "BARO"))
    with caplog.at_level(logging.ERROR):
        adapter = xp_ap.Autopilot(parent, lambda p: None)
    assert adapter.enabled is False
    assert parent.subscribed == []
    assert caplog.messages == [
        "xplane: autopilot adapter off: the database has no FDROLL, "
        "APCMD, BARO (add database/autopilot.yaml); ALTSEL, VSSEL, "
        "IASSEL, HEADBUG, NAV1CRS, NAV2CRS, BARO are not kept in step with "
        "the sim either"]


def test_mavlink_missing_keys_message(caplog):
    parent = Probe("mavlink", missing=("APENG", "APCMD"))
    with caplog.at_level(logging.ERROR):
        adapter = mav_ap.Autopilot(parent)
    assert adapter.enabled is False
    assert parent.subscribed == []
    assert caplog.messages == [
        "mavlink: autopilot adapter off: the database has no APENG, APCMD "
        "(add database/autopilot.yaml)"]


# --------------------------------------------------------------------------
# The keys each adapter publishes
# --------------------------------------------------------------------------
def test_xplane_publishes_every_state_key_and_its_targets(database):
    adapter, parent, clock = xplane(database)
    xplane_reply(adapter, clock)
    assert set(parent.writes) == set(XPLANE_STATE) | set(XPLANE_TARGETS)
    assert [k for k in parent.writes if k.startswith(("AP", "FD", "YD"))] \
        == list(XPLANE_STATE)


def test_mavlink_publishes_its_state_keys_only(database):
    adapter, _mav, parent, _clock = mavlink(database)
    adapter.heartbeat(7)
    assert parent.writes == list(MAVLINK_STATE)


# --------------------------------------------------------------------------
# A refusal: on APMSG, cut to 64 characters, and in the log whole
# --------------------------------------------------------------------------
LONG = "X" * 70


def test_xplane_refusals_on_apmsg_and_in_the_log(database, caplog):
    adapter, _parent, clock = xplane(database)
    xplane_reply(adapter, clock)
    with caplog.at_level(logging.INFO):
        for request, said in (
                (LONG, "Unknown request " + LONG),
                ("TRK", "TRK is not available on this autopilot")):
            caplog.clear()
            press(database, request)
            adapter.poll()
            assert database.read("APMSG")[0] == said[:64]
            assert caplog.messages == ["xplane: autopilot: " + said]
        clock.t += xp_ap.FRESH_S + 0.5
        caplog.clear()
        press(database, "HDG")
        adapter.poll()
        assert adapter.msg == "HDG refused: no autopilot data from X-Plane"
        assert caplog.messages == [
            "xplane: autopilot: HDG refused: no autopilot data from X-Plane"]


def test_mavlink_refusals_on_apmsg_and_in_the_log(database, caplog):
    adapter, mav, _parent, clock = mavlink(database)
    adapter.heartbeat(0)
    with caplog.at_level(logging.INFO):
        for request, said in (
                (LONG, "Unknown request " + LONG),
                ("VS", "VS is not available on this autopilot"),
                ("NAV", "NAV refused: engage AP first")):
            caplog.clear()
            press(database, request)
            adapter.poll(mav)
            assert database.read("APMSG")[0] == said[:64]
            assert caplog.messages == ["mavlink: autopilot: " + said]
        clock.t += mav_ap.HOLD_S + 0.5
        caplog.clear()
        press(database, "AP")
        adapter.poll(mav)
        assert adapter.msg == "AP refused: no heartbeat from the autopilot"
        assert caplog.messages == [
            "mavlink: autopilot: AP refused: no heartbeat from the autopilot"]


# --------------------------------------------------------------------------
# The request line (AFC9): "<seq> VERB", one write per request
# --------------------------------------------------------------------------
BARE = 'APCMD "HDG" is not "<seq> VERB"'


def test_xplane_refuses_a_line_with_no_seq(database, caplog):
    """A head from before AFC9 writes the bare verb: refused on APMSG, never
    pressed, so a mismatched head is seen, not silently ignored."""
    sent = []
    parent = Recorder("xplane")
    clock = Clock()
    adapter = xp_ap.Autopilot(parent, sent.append, clock=clock)
    xplane_reply(adapter, clock)
    sent.clear()
    with caplog.at_level(logging.INFO):
        database.write("APCMD", "HDG")
        adapter.poll()
    assert database.read("APMSG")[0] == BARE
    assert "xplane: autopilot: " + BARE in caplog.messages
    assert not [p for p in sent if p[:4] == b"CMND"]


def test_mavlink_refuses_a_line_with_no_seq(database, caplog):
    adapter, mav, parent, _clock = mavlink(database)
    adapter.heartbeat(7)
    with caplog.at_level(logging.INFO):
        database.write("APCMD", "AP")
        adapter.poll(mav)
    assert database.read("APMSG")[0] == 'APCMD "AP" is not "<seq> VERB"'
    assert "MAVREQAP" not in parent.writes and adapter.requests.empty()


def test_the_same_line_twice_is_one_request(database):
    """A re-sent line, or two heads that pressed the same key with the same
    seq, is one request: a toggle sent twice would undo itself."""
    adapter, _parent, _clock = xplane(database)
    database.write("APCMD", "7 HDG")
    database.write("APCMD", "7 HDG")
    database.write("APCMD", "8 HDG")
    assert [adapter.requests.get_nowait() for _ in range(2)] == ["HDG", "HDG"]
    assert adapter.requests.empty()


def test_what_is_on_apcmd_at_start_is_never_replayed(database):
    database.write("APCMD", "41 AP")
    adapter, _parent, _clock = xplane(database)
    database.write("APCMD", "41 AP")     # a client that reconnects re-sends it
    database.get_raw_item("APCMD").bad = True    # a flag change
    assert adapter.requests.empty()
    database.write("APCMD", "42 AP")
    assert adapter.requests.get_nowait() == "AP"


# --------------------------------------------------------------------------
# The contract is declared once, and each adapter declares its part of it
# --------------------------------------------------------------------------
def test_state_keys_are_the_source_keys_of_autopilot_yaml():
    items = yaml.safe_load(
        Path("src/fixgw/config/database/autopilot.yaml").read_text())["items"]
    keys = [i["key"] for i in items]
    assert contract.READ_KEYS == ("APCMD",)
    assert contract.STATE_KEYS == tuple(keys[keys.index("APENG"):])


def test_each_adapter_provides_a_part_of_the_state_keys_in_order():
    for adapter in (xp_ap.Autopilot, mav_ap.Autopilot):
        assert adapter.PROVIDES == tuple(
            k for k in contract.STATE_KEYS if k in adapter.PROVIDES)
    assert xp_ap.Autopilot.PROVIDES == XPLANE_STATE
    assert mav_ap.Autopilot.PROVIDES == MAVLINK_STATE
    assert set(contract.STATE_KEYS) - set(mav_ap.Autopilot.PROVIDES) \
        == set(mav_ap.NOT_PROVIDED)


def test_no_adapter_restates_the_key_lists():
    for module in (xp_ap, mav_ap):
        assert "STATE_KEYS = (" not in Path(module.__file__).read_text()
        assert "READ_KEYS = (" not in Path(module.__file__).read_text()
