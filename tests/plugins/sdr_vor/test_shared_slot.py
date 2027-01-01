"""BRF41: sdr_vor and xplane never share a NAV slot (AER-7828, fix-gateway#458).

With both plugins on their shipped configurations (xplane's ``nav: radios:
[1, 2]`` and its NAV2 datarefs, sdr_vor's ``nav_slot: 2``), the slot's keys
had two writers and only a config comment said not to. The check is made at
start: sdr_vor, the supplemental receiver, is the side that refuses.
"""

import logging
import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest

import fixgw.cfg as cfg
import fixgw.plugin as plugin_base
import fixgw.plugins.sdr_vor as sdr_vor
import fixgw.plugins.xplane as xplane

CONNECTIONS = Path(__file__).resolve().parents[3] / "src/fixgw/config/connections"

# The NAV2 keys both write on the shipped configurations.
NAV2_SHARED = ["NAV2CDI", "NAV2DH", "NAV2FREQ", "NAV2GSF", "NAV2STDFREQ",
               "NAV2TF", "NAV2TYPE", "VOR2BRG"]


def shipped(name):
    """A connection file as the server parses it."""
    text = (CONNECTIONS / f"{name}.yaml").read_text()
    return cfg.from_yaml(text)[name]


@pytest.fixture
def fake_server(monkeypatch):
    mod = types.ModuleType("fixgw.server")
    mod.plugins = {}
    monkeypatch.setitem(sys.modules, "fixgw.server", mod)
    return mod


@pytest.fixture
def loaded(database, fake_server):
    """Load plugins as the server does: every one built before any starts."""
    made = []

    def load(**configs):
        for name, config in configs.items():
            if name == "xplane":
                with patch("socket.socket"):
                    p = xplane.Plugin(name, config, None)
            else:
                p = sdr_vor.Plugin(name, config, None)
            fake_server.plugins[name] = p
            made.append(p)
        return fake_server.plugins

    yield load
    for p in made:
        if isinstance(p, sdr_vor.Plugin):
            p.release()
            p.channel.close()
        else:
            p.thread.close()


def test_sdr_vor_refuses_to_start_beside_xplane_on_the_shipped_configs(loaded, caplog):
    plugins = loaded(xplane=shipped("xplane"), sdr_vor=shipped("sdr_vor"))
    p = plugins["sdr_vor"]
    with patch.object(p.thread, "start") as start:
        with caplog.at_level(logging.CRITICAL):
            with pytest.raises(plugin_base.PluginFail,
                               match="sdr_vor: not starting: NAV2 is also written by xplane"):
                p.start()
        start.assert_not_called()
    assert not p.running
    line = [r.getMessage() for r in caplog.records if r.levelno == logging.CRITICAL]
    assert line == ["sdr_vor: not starting: NAV2 is also written by xplane ({}). "
                    "Give the slot one writer: move nav_slot, or drop the slot "
                    "from the other source.".format(", ".join(NAV2_SHARED))]
    # Its request callbacks are gone, so a tune reaches only X-Plane.
    assert p.channel.callbacks == []


def test_xplane_still_starts_beside_the_refused_receiver(loaded):
    plugins = loaded(xplane=shipped("xplane"), sdr_vor=shipped("sdr_vor"))
    with pytest.raises(plugin_base.PluginFail):
        plugins["sdr_vor"].start()
    xp = plugins["xplane"]
    with patch.object(xp.thread, "start") as start:
        xp.start()
        start.assert_called_once()


def test_slot_1_is_refused_too(loaded):
    plugins = loaded(xplane=shipped("xplane"), sdr_vor=dict(shipped("sdr_vor"), nav_slot=1))
    with pytest.raises(plugin_base.PluginFail, match=r"NAV1 is also written by xplane \(NAV1CDI"):
        plugins["sdr_vor"].start()


def test_starts_when_xplane_keeps_no_slot_2_key(loaded):
    xp = shipped("xplane")
    xp["nav"] = dict(xp["nav"], radios=[1])
    xp["datarefs"] = {k: v for k, v in xp["datarefs"].items()
                      if not k.startswith(("NAV2", "VOR2"))}
    plugins = loaded(xplane=xp, sdr_vor=shipped("sdr_vor"))
    p = plugins["sdr_vor"]
    with patch.object(p.thread, "start") as start:
        p.start()
        start.assert_called_once()


def test_nav_radios_1_alone_is_not_enough(loaded):
    # The old config comment's advice: the NAV2 datarefs still write the slot.
    xp = shipped("xplane")
    xp["nav"] = dict(xp["nav"], radios=[1])
    plugins = loaded(xplane=xp, sdr_vor=shipped("sdr_vor"))
    with pytest.raises(plugin_base.PluginFail) as e:
        plugins["sdr_vor"].start()
    assert "NAV2FREQ" not in str(e.value) and "NAV2CDI" in str(e.value)


def test_a_plugin_that_declares_nothing_is_not_a_writer(loaded, fake_server):
    plugins = loaded(sdr_vor=shipped("sdr_vor"))
    fake_server.plugins["netfix"] = type("Plugin", (), {})()
    p = plugins["sdr_vor"]
    with patch.object(p.thread, "start") as start:
        p.start()
        start.assert_called_once()


def test_xplane_written_keys_cover_the_nav_radios_and_the_rows(loaded):
    xp = loaded(xplane=shipped("xplane"))["xplane"]
    keys = xp.written_keys()
    for n in (1, 2):
        assert {f"NAV{n}FREQ", f"NAV{n}STDFREQ", f"NAV{n}ID", f"NAV{n}CDI"} <= keys
    assert "GPS1TALT" in keys
    assert not any(k.startswith("NAV") and k.endswith("CRS") for k in keys)
