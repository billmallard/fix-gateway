#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The aircraft profile's vertical-speed limits (VSLIM2b, AER-9307).

"""The guidance computer and every gateway-hosted inner loop take the
autopilot's vertical-speed limits from the profile's ``ap_max_descent_fpm``
and ``ap_max_climb_fpm``, which makerplane-data's config-pull writes among
the top-level preferences (VSLIM2). Each one missing, not a number or
outside its range is VSLIM1's default, so a bad file never widens a limit.
"""

import logging
import math

import pytest

import fixgw.cfg as cfg
import fixgw.plugin as fixplugin
from fixgw import inner_loop
from fixgw.inner_loop import Target, resolve_vs_limits
from fixgw.plugins.guidance.computer import Guidance
from tests.plugins.guidance.test_guidance import Flight
from tests.test_inner_loop import send, standin

LOG = logging.getLogger("test.vslim2b")


def said(caplog, level):
    return [r.getMessage() for r in caplog.records if r.levelno == level]


class Lines:
    """A log that keeps what it is told, by level. ``resolve_vs_limits``
    takes its log as an argument, so these tests read its lines from here,
    not from ``caplog``. On CI, late in a full xdist run, ``caplog`` lost
    some of its records mid-call (AER-9307): the checks for a line failed,
    and a check for no warning would have passed on nothing."""

    def __init__(self):
        self.lines = {logging.INFO: [], logging.WARNING: []}

    def info(self, msg):
        self.lines[logging.INFO].append(msg)

    def warning(self, msg):
        self.lines[logging.WARNING].append(msg)


@pytest.mark.parametrize("prefs, limits, line", [
    ({"ap_max_descent_fpm": 2200, "ap_max_climb_fpm": 1200}, (-2200, 1200),
     "who: VS limits 2,200 fpm down (profile), 1,200 fpm up (profile)"),
    ({"ap_max_descent_fpm": 2200}, (-2200, 4000),
     "who: VS limits 2,200 fpm down (profile), 4,000 fpm up (default)"),
    ({"ap_max_climb_fpm": 1200}, (-2500, 1200),
     "who: VS limits 2,500 fpm down (default), 1,200 fpm up (profile)"),
    ({}, (-2500, 4000),
     "who: VS limits 2,500 fpm down (default), 4,000 fpm up (default)"),
    (None, (-2500, 4000),
     "who: VS limits 2,500 fpm down (default), 4,000 fpm up (default)"),
    ({"ap_max_descent_fpm": 2000, "ap_max_climb_fpm": 500}, (-2000, 500),
     "who: VS limits 2,000 fpm down (profile), 500 fpm up (profile)"),
    ({"ap_max_descent_fpm": 2500, "ap_max_climb_fpm": 4000}, (-2500, 4000),
     "who: VS limits 2,500 fpm down (profile), 4,000 fpm up (profile)"),
    ({"ap_max_descent_fpm": "2200", "ap_max_climb_fpm": 1250.5}, (-2200, 1250.5),
     "who: VS limits 2,200 fpm down (profile), 1,250.5 fpm up (profile)"),
])
def test_the_limits_in_effect_and_the_line_that_reports_them(prefs, limits, line):
    log = Lines()
    assert resolve_vs_limits(prefs, log, "who") == limits
    assert log.lines == {logging.INFO: [line], logging.WARNING: []}


@pytest.mark.parametrize("name, raw", [
    ("ap_max_descent_fpm", 6000),       # past VSLIM1's 2,500: would widen it
    ("ap_max_descent_fpm", 2501),
    ("ap_max_descent_fpm", 1999),       # under the 2,000 floor: would cap FGCSPD's descent
    ("ap_max_descent_fpm", 500),
    ("ap_max_descent_fpm", 499),
    ("ap_max_descent_fpm", -2200),      # a signed rate, not a magnitude
    ("ap_max_descent_fpm", "fast"),
    ("ap_max_descent_fpm", float("nan")),
    ("ap_max_descent_fpm", True),       # YAML's yes
    ("ap_max_descent_fpm", [2200]),
    ("ap_max_climb_fpm", 4001),
    ("ap_max_climb_fpm", 400),
    ("ap_max_climb_fpm", float("inf")),
    ("ap_max_climb_fpm", "1,200"),
    ("ap_max_climb_fpm", {"fpm": 1200}),
])
def test_a_value_it_will_not_take_is_the_default_with_a_warning(name, raw):
    log = Lines()
    other = "ap_max_climb_fpm" if name == "ap_max_descent_fpm" else "ap_max_descent_fpm"
    good = 1000 if other == "ap_max_climb_fpm" else 2200
    down, up = resolve_vs_limits({name: raw, other: good}, log, "who")
    if name == "ap_max_descent_fpm":
        assert (down, up) == (-2500, 1000)
    else:
        assert (down, up) == (-2200, 4000)
    warned = log.lines[logging.WARNING]
    assert len(warned) == 1 and warned[0].startswith("who: preference %s %r" % (name, raw))
    assert len(log.lines[logging.INFO]) == 1
    assert log.lines[logging.INFO][0].count("(default)") == 1


@pytest.mark.parametrize("raw", [None, "", "  "])
def test_a_blank_value_is_unset_and_not_warned(raw):
    log = Lines()
    assert resolve_vs_limits({"ap_max_descent_fpm": raw, "ap_max_climb_fpm": raw},
                             log, "who") == inner_loop.VS_LIMITS
    assert log.lines[logging.WARNING] == []
    assert len(log.lines[logging.INFO]) == 1


def test_no_file_ever_widens_a_limit_past_vslim1s_defaults():
    down0, up0 = inner_loop.VS_LIMITS
    for x in (-1e9, -1, 0, 1, 499.9, 500, 1999, 2000, 2200, 2500, 2500.1, 4000, 4000.1, 1e9,
              math.nan, math.inf, -math.inf, "x", True, False):
        down, up = resolve_vs_limits({"ap_max_descent_fpm": x, "ap_max_climb_fpm": x},
                                     LOG, "who")
        assert down0 <= down < 0 < up <= up0, x


# --------------------------------------------------------------------------
# From the file config-pull writes to both layers
# --------------------------------------------------------------------------
def test_config_pulls_lines_in_preferences_yaml_custom_reach_the_limits(tmp_path):
    """VSLIM2's lines as config-pull appends them, read the way the server
    reads its preferences (preferences.yaml.custom over preferences.yaml)."""
    (tmp_path / "preferences.yaml").write_text("enabled:\n  GUIDANCE: true\n")
    (tmp_path / "preferences.yaml.custom").write_text(
        "glide_ratio: 9.5   # GLIDE4: from the aircraft profile\n"
        "ap_max_descent_fpm: 2200   # VSLIM2: from the aircraft profile\n"
        "ap_max_climb_fpm: 1200   # VSLIM2: from the aircraft profile\n")
    prefs, _ = cfg.load_file(str(tmp_path / "preferences.yaml"))
    assert resolve_vs_limits(prefs, LOG, "who") == (-2200, 1200)


def test_the_guidance_computer_holds_vssel_inside_the_profiles_limits(
        database, monkeypatch, caplog):
    monkeypatch.setattr(fixplugin, "preferences",
                        {"ap_max_descent_fpm": 2200, "ap_max_climb_fpm": 1200})
    caplog.set_level(logging.INFO)
    f = Flight(database, alt=6000.0)
    assert f.gc.vs_limits == (-2200, 1200)
    assert "guidance: VS limits 2,200 fpm down (profile), 1,200 fpm up (profile)" in \
        said(caplog, logging.INFO)
    f.set("VSSEL", -2400)
    f.step(0.2)
    assert f.r("VSSEL") == -2200
    assert f.r("APMSG") == "VS limited to 2,200 fpm down"
    f.set("VSSEL", 2200)
    f.step(0.2)
    assert f.r("VSSEL") == 1200
    assert f.r("APMSG") == "VS limited to 1,200 fpm up"


def test_the_guidance_computer_never_takes_a_limit_from_its_connection(database, monkeypatch):
    """The profile's is the one home: a connection file cannot widen it."""
    monkeypatch.setattr(fixplugin, "preferences", {})
    f = Flight(database, alt=6000.0, config={"vs_limits": (-9000, 9000),
                                             "ap_max_descent_fpm": 9000})
    assert f.gc.vs_limits == inner_loop.VS_LIMITS


def test_an_inner_loop_refuses_a_vs_target_past_the_profiles_limits(
        database, monkeypatch, caplog):
    monkeypatch.setattr(fixplugin, "preferences", {"ap_max_descent_fpm": 2200})
    caplog.set_level(logging.INFO)
    loop, _parent = standin(database, alt_ft=5000.0)
    assert loop.VS_LIMITS == (-2200, 4000)
    assert "standin: inner loop: VS limits 2,200 fpm down (profile), 4,000 fpm up (default)" \
        in said(caplog, logging.INFO)
    send(database, "ENG")
    send(database, Target("VS", (-2201, 1000)))
    loop.step(0.1)
    assert database.read("ILMSG")[0] == 'ILCMD "2 VS -2201 1000": rate -2201 past -2200 to 4000'
    assert database.read("ILVERT")[0] == ""
    send(database, Target("VS", (-2200, 1000)))
    loop.step(0.1)
    assert database.read("ILVERT")[0] == "VS -2200 1000"
    # The attitude-level bounds start from the same pair.
    loop._bounds_start(inner_loop.Own(5000.0, 0.0, 0.0, 0.0, 0.0, 0.0, 110.0, None), 0.0,
                       inner_loop.Levels(inner_loop.ATTITUDE, inner_loop.ATTITUDE))
    assert loop._bounds.vs_limits == (-2200.0, 4000.0)


def test_with_no_profile_every_side_keeps_vslim1s_defaults(database, monkeypatch):
    monkeypatch.setattr(fixplugin, "preferences", {})
    loop, _parent = standin(database, alt_ft=5000.0)
    assert loop.VS_LIMITS == inner_loop.VS_LIMITS == (-2500, 4000)
    g = Guidance(_parent, {})
    assert g.vs_limits == inner_loop.VS_LIMITS
