"""The xplane autopilot adapter, targets only (XPSYNC1, fix-gateway#713).

On the bench's ``ours`` position our guidance computer is the autopilot, so
the xplane adapter must send no autopilot command and write no ``AP*`` or
``FD*`` key. It still keeps the panel's settings (the dials, the heading bug,
both OBS courses and the altimeter) in step with X-Plane, both ways: before
XPSYNC1 the bench turned the whole adapter off, and NAV1 flew X-Plane's
course of 241 while the glass showed 088. The VS and speed targets go from
the panel to X-Plane only: X-Plane moved its own VS dial to -2800 on the live
run, and our guidance computer flies them (Bill, 2026-12-26).

These run the adapter on the real database, the sim a dict of dataref values
fed through the indices it subscribes.
"""

import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

import fixgw.plugin as plugin_base
from fixgw import autopilot as contract
from fixgw.plugins.xplane import MainThread
from fixgw.plugins.xplane import autopilot as ap

DIALS = {"alt_dial": 4500.0, "vvi_dial": 0.0, "ias_dial": 100.0,
         "hdg_dial": 191.0, "nav1_obs": 241.0, "nav2_obs": 0.0, "baro": 29.92}

# (key, the sim's dataref name, the DREF path, a pilot value). The heading
# bug is walked with the knob's commands, the rest are written.
SETTINGS = [
    ("ALTSEL", "alt_dial", "sim/cockpit2/autopilot/altitude_dial_ft", 6500.0),
    ("VSSEL", "vvi_dial", "sim/cockpit2/autopilot/vvi_dial_fpm", -500.0),
    ("IASSEL", "ias_dial", "sim/cockpit2/autopilot/airspeed_dial_kts", 120.0),
    ("NAV1CRS", "nav1_obs",
     "sim/cockpit2/radios/actuators/nav1_obs_deg_mag_pilot", 88.0),
    ("NAV2CRS", "nav2_obs",
     "sim/cockpit2/radios/actuators/nav2_obs_deg_mag_pilot", 94.0),
    ("BARO", "baro",
     "sim/cockpit2/gauges/actuators/barometer_setting_in_hg_pilot", 30.12),
]
# The settings that also come back from the sim.
SIM_TO_BUS = [t for t in SETTINGS if t[0] not in ap.PANEL_ONLY]
PANEL_ONLY = [t for t in SETTINGS if t[0] in ap.PANEL_ONLY]
# What only the full adapter writes.
AP_KEYS = contract.STATE_KEYS


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Sim:
    def __init__(self, database, config=None):
        self.db = database
        self.clock = Clock()
        self.sent = []
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.ap = ap.Autopilot(self.parent, self.sent.append,
                               config or {"enabled": True, "commands": False},
                               clock=self.clock)
        self.index = {name: i for i, (name, _d) in self.ap.refs.items()}
        self.state = dict(DIALS)

    def step(self, dt=0.05, **changes):
        """One reply, then the plugin loop's pass. X-Plane's heading knob
        commands move the dial a degree each, by the next reply."""
        self.clock.t += dt
        for command in self.commands_since_last():
            step = {ap.WALK_UP: 1.0, ap.WALK_DOWN: -1.0}[command]
            self.state["hdg_dial"] = (self.state["hdg_dial"] + step) % 360.0
        self.state.update(changes)
        for name, value in self.state.items():
            assert self.ap.feed(self.index[name], value)
        self.ap.publish()
        self.ap.poll()

    _seen = 0

    def commands_since_last(self):
        new = [p[5:].decode() for p in self.sent[self._seen:]
               if p[:5] == b"CMND\x00"]
        self._seen = len(self.sent)
        return list(dict.fromkeys(new))

    def read(self, key):
        return self.db.read(key)[0]

    def commands(self):
        return [p[5:].decode() for p in self.sent if p[:5] == b"CMND\x00"]

    def drefs(self):
        out = []
        for p in self.sent:
            if p[:4] == b"DREF":
                _h, value, path = struct.unpack("<4sxf500s", p)
                out.append((path.rstrip(b"\x00").decode(), value))
        return out


@pytest.fixture
def sim(database):
    panel_matches_dials(database)
    s = Sim(database)
    s.step()
    return s


def panel_matches_dials(database):
    """The panel's VS and speed already on X-Plane's dials, as after a first
    sync: they go only from the panel to the sim."""
    database.write("VSSEL", DIALS["vvi_dial"])
    database.write("IASSEL", DIALS["ias_dial"])


def test_it_subscribes_the_dials_and_nothing_else(database):
    a = Sim(database).ap
    assert a.enabled
    assert sorted(d for _i, d in a.subscriptions()) == sorted(
        t[2] for t in ap.TARGETS)


def test_the_sims_settings_reach_the_bus(sim):
    for key, name, _dref, _value in SIM_TO_BUS + [("HEADBUG", "hdg_dial", 0, 0)]:
        assert sim.read(key) == pytest.approx(DIALS[name], abs=0.01), key


def test_the_panels_vs_and_speed_reach_the_sim_at_the_start(database):
    database.write("VSSEL", 500)
    database.write("IASSEL", 120.0)
    s = Sim(database)
    s.step()
    assert sorted(s.drefs()) == sorted([
        ("sim/cockpit2/autopilot/airspeed_dial_kts", pytest.approx(120.0)),
        ("sim/cockpit2/autopilot/vvi_dial_fpm", pytest.approx(500.0))])
    assert (s.read("VSSEL"), s.read("IASSEL")) == (500, 120.0)


@pytest.mark.parametrize("key, name, dref, value", PANEL_ONLY)
def test_x_planes_own_vs_or_speed_dial_never_sets_the_panel(database, key,
                                                           name, dref, value):
    """Live run x1: X-Plane set its VS dial to -2800 by itself at the unpause.
    The panel keeps its value and sends it back, once per settle time while
    the dial stays away."""
    panel_matches_dials(database)
    database.write(key, value)
    s = Sim(database)
    s.state[name] = value
    s.step()
    assert s.drefs() == []
    own = {"VSSEL": -2800.0, "IASSEL": 95.0}[key]
    s.step(**{name: own})
    assert s.read(key) == pytest.approx(value)
    assert s.drefs() == [(dref, pytest.approx(value))]
    for _ in range(5):                      # within the settle time: no more
        s.step()
    assert len(s.drefs()) == 1
    s.step(dt=ap.TARGET_SETTLE_S)           # still away: sent once more
    assert len(s.drefs()) == 2
    s.step(**{name: value})                 # the dial took it
    for _ in range(3):
        s.step(dt=ap.TARGET_SETTLE_S)
    assert len(s.drefs()) == 2
    assert s.read(key) == pytest.approx(value)


@pytest.mark.parametrize("key, name, dref, value", SETTINGS)
def test_each_panel_setting_reaches_the_sim_and_stays(sim, key, name, dref,
                                                      value):
    sim.db.write(key, value)
    sim.step()
    assert sim.drefs() == [(dref, pytest.approx(value))]
    sim.step(**{name: value})
    for _ in range(3):
        sim.step(dt=ap.TARGET_SETTLE_S)
        assert sim.read(key) == pytest.approx(value)
    assert len(sim.drefs()) == 1


@pytest.mark.parametrize("key, name, _dref, value", SIM_TO_BUS)
def test_a_change_in_the_sims_cockpit_comes_back(sim, key, name, _dref,
                                                 value):
    sim.step(**{name: value})
    assert sim.read(key) == pytest.approx(value)
    assert sim.drefs() == []


def test_the_heading_bug_is_walked_with_the_knob(sim):
    sim.db.write("HEADBUG", 114.0)          # 77 degrees left of 191
    for _ in range(200):
        sim.step()
    assert sim.state["hdg_dial"] == pytest.approx(114.0)
    assert sim.read("HEADBUG") == pytest.approx(114.0)
    assert set(sim.commands()) == {ap.WALK_DOWN}
    assert sim.drefs() == []
    sim.step(hdg_dial=120.0)                # the sim's knob turned back
    assert sim.read("HEADBUG") == pytest.approx(120.0)


def test_no_autopilot_command_and_no_autopilot_key(sim):
    """Requests on the bus, every setting moved both ways, and the only
    commands out are the heading knob's; no AP or FD key is ever written."""
    sim.db.write("APCMD", "1 AP")
    sim.db.write("APCMD", "2 HDG")
    sim.db.write("APCMD", "3 VS")
    for key, name, _dref, value in SETTINGS:
        sim.db.write(key, value)
        sim.step()
        sim.step(**{name: value})
    sim.db.write("HEADBUG", 200.0)
    for _ in range(40):
        sim.step()
    assert set(sim.commands()) <= {ap.WALK_UP, ap.WALK_DOWN}
    assert sim.commands()
    for key in AP_KEYS:
        assert sim.db.get_raw_item(key).written is False, key


def test_the_guidance_computer_keeps_the_autopilot_keys(database):
    """With the guidance computer holding the autopilot keys, the
    targets-only adapter neither takes them nor is turned off by them."""
    holder = object()
    assert contract.claim(contract.AUTOPILOT_KEYS, "guidance", holder) is None
    s = Sim(database)
    assert s.ap.enabled
    s.step()
    assert s.read("NAV1CRS") == pytest.approx(241.0)
    s.ap.close()
    assert contract.claim(contract.AUTOPILOT_KEYS, "other", object()) == \
        "guidance"


def test_the_full_adapter_still_needs_the_claim(database):
    """The xplane position is unchanged: commands on (the default), the
    adapter is the autopilot source and refuses to share it."""
    contract.claim(contract.AUTOPILOT_KEYS, "guidance", object())
    parent = plugin_base.PluginBase("xplane", {}, {})
    a = ap.Autopilot(parent, MagicMock(), {"enabled": True})
    assert a.commands is True and a.enabled is False


def test_targets_off_when_the_database_lacks_them():
    parent = MagicMock()
    parent.db_get_item.side_effect = lambda k: (_ for _ in ()).throw(
        KeyError(k)) if k == "BARO" else None
    a = ap.Autopilot(parent, MagicMock(), {"commands": False})
    assert a.enabled is False
    assert "BARO" in parent.log.error.call_args.args[1]


def test_plugin_builds_it_and_drops_the_plain_rows(database):
    parent = plugin_base.PluginBase("xplane", {}, {})
    parent.config = {"udp_in": 49011, "udp_out": 49000,
                     "datarefs": {"NAV1CRS": "sim/cockpit/radios/nav1_obs_degm",
                                  "NAV1CDI": "sim/cockpit/radios/nav1_hdef_dot"},
                     "autopilot": {"enabled": True, "commands": False}}
    parent.log = MagicMock()
    with patch("socket.socket"):
        th = MainThread(parent)
    assert th.adapters["autopilot"].commands is False
    assert [k for k, _d, _s in th.dataref_map.values()] == ["NAV1CDI"]
    th.adapters["autopilot"].close()


def test_x_plane_autopilot_is_still_kept_off_beside_targets_only(database):
    """XPAPOFF1's adapter is built beside a targets-only adapter: X-Plane is
    not the autopilot source, so its own autopilot is still kept off."""
    parent = plugin_base.PluginBase("xplane", {}, {})
    parent.config = {"udp_in": 49011, "udp_out": 49000,
                     "autopilot": {"enabled": True, "commands": False}}
    parent.log = MagicMock()
    with patch("socket.socket"):
        th = MainThread(parent)
    assert "ap_off" in th.adapters
    th.adapters["autopilot"].close()
    contract.release_all()
    parent.config["autopilot"] = {"enabled": True}
    with patch("socket.socket"):
        th = MainThread(parent)
    assert "ap_off" not in th.adapters
    th.adapters["autopilot"].close()


def test_shipped_xplane_yaml_keeps_its_commands():
    cfg = yaml.safe_load(
        Path("src/fixgw/config/connections/xplane.yaml").read_text())
    assert cfg["xplane"]["autopilot"].get("commands", True) is True
