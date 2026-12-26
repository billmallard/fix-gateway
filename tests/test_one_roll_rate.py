"""ROLLIN2 (fix-gateway#755): one roll rate for the guidance computer's roll
and the flightplan engine's fly-by turn lead.

The engine starts a fly-by turn early by half the roll-in, so its lead is
right only for the rate the guidance computer rolls at. Both plugins read
the top-level preference ``roll_rate_dps``; a connection's own value still
wins for that plugin, and one that differs from the preference is logged at
startup, so a mismatched pair cannot pass in silence.
"""

import logging

import pytest
import yaml

import fixgw.plugin as fixplugin
import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.guidance as guidance
import fixgw.roll_rate as roll_rate
from fixgw.plugins.flightplan import engine
from fixgw.plugins.guidance import laws

from tests.plugins.flightplan.test_plugin import make_config

CONFIG = "src/fixgw/config"


def _guidance_rate(config):
    p = guidance.Plugin("guidance", {"load": True, **config}, {})
    try:
        p.worker_setup()
    except fixplugin.PluginFail:
        pass        # off on the bare database; the rate is set before that
    try:
        return p.computer.roll_rate
    finally:
        p.computer.close()


def _flightplan_rate(tmp_path, **config):
    p = flightplan.Plugin("flightplan", make_config(tmp_path, **config), {})
    return p.thread.engine.roll_rate_dps


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.levelno >= logging.WARNING and "roll_rate_dps" in r.getMessage()]


def test_the_default_is_the_rate_both_already_used():
    assert roll_rate.DEFAULT_DPS == laws.ROLL_RATE_DPS == engine.ROLL_RATE_DPS_DEFAULT


def test_both_plugins_take_the_preference(database, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(fixplugin, "preferences", {"roll_rate_dps": 3})
    with caplog.at_level(logging.WARNING):
        assert _guidance_rate({}) == 3.0
        assert _flightplan_rate(tmp_path) == 3.0
    assert _warnings(caplog) == []


def test_a_mismatched_pair_warns(database, tmp_path, monkeypatch, caplog):
    # The case AERO found (AER-9017, finding 5): the guidance file edited to
    # 3 deg/s and the flightplan file left at 5. The lead is then for 5,
    # about 0.02 nm early at 130 kt, and the log must say so.
    monkeypatch.setattr(fixplugin, "preferences", {})
    with caplog.at_level(logging.WARNING):
        assert _guidance_rate({"roll_rate_dps": 3}) == 3.0
        assert _flightplan_rate(tmp_path, roll_rate_dps=5.0) == 5.0
    said = _warnings(caplog)
    assert len(said) == 1
    assert said[0].startswith("guidance: roll_rate_dps 3 ")
    assert "shared roll_rate_dps 5" in said[0] and "turn lead" in said[0]

    # The other way round, the flightplan side is the one that differs.
    caplog.clear()
    monkeypatch.setattr(fixplugin, "preferences", {"roll_rate_dps": 3})
    with caplog.at_level(logging.WARNING):
        assert _guidance_rate({}) == 3.0
        assert _flightplan_rate(tmp_path, roll_rate_dps=5.0) == 5.0
    said = _warnings(caplog)
    assert len(said) == 1 and said[0].startswith("flightplan: roll_rate_dps 5 ")


def test_an_edited_file_with_the_old_line_says_nothing(database, tmp_path, monkeypatch, caplog):
    # An owner's flightplan.yaml from before ROLLIN2 keeps "roll_rate_dps: 5.0".
    monkeypatch.setattr(fixplugin, "preferences", {})
    with caplog.at_level(logging.WARNING):
        assert _flightplan_rate(tmp_path, roll_rate_dps=5.0) == 5.0
        assert _guidance_rate({"roll_rate_dps": "5"}) == 5.0
    assert _warnings(caplog) == []


def test_zero_is_a_rate_and_a_bad_value_is_not():
    log = logging.getLogger("test_roll_rate")
    assert roll_rate.resolve({}, {"roll_rate_dps": 0}, log, "x") == 0.0
    assert roll_rate.resolve({"roll_rate_dps": 0}, {}, log, "x") == 0.0
    for bad in ("fast", -1, float("nan"), float("inf")):
        assert roll_rate.resolve({}, {"roll_rate_dps": bad}, log, "x") == 5.0
        assert roll_rate.resolve({"roll_rate_dps": bad}, {"roll_rate_dps": 4}, log, "x") == 4.0
    assert roll_rate.resolve({"roll_rate_dps": ""}, {"roll_rate_dps": None}, log, "x") == 5.0


@pytest.mark.parametrize("bad", ["fast", -1])
def test_a_bad_value_is_logged(bad, caplog):
    log = logging.getLogger("test_roll_rate")
    with caplog.at_level(logging.WARNING):
        roll_rate.resolve({}, {"roll_rate_dps": bad}, log, "guidance")
        roll_rate.resolve({"roll_rate_dps": bad}, {}, log, "flightplan")
    said = _warnings(caplog)
    assert len(said) == 2
    assert said[0].startswith("guidance: preference roll_rate_dps")
    assert said[1].startswith("flightplan: roll_rate_dps")


def test_no_shipped_connection_sets_its_own():
    # The one setting is the preference: a shipped connection file that set
    # the rate would be the second home this item removes.
    for name in ("guidance", "flightplan"):
        with open(f"{CONFIG}/connections/{name}.yaml") as f:
            assert "roll_rate_dps" not in yaml.safe_load(f)[name]
    with open(f"{CONFIG}/preferences.yaml") as f:
        assert "roll_rate_dps" not in (yaml.safe_load(f) or {})
