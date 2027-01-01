"""Render pyEfis's mode strip and autopilot panel in each APR state that
doc/coupled_approaches.md proposes (APRILS1, fix-gateway#900).

The widgets are pyEfis's shipped ones, unchanged: the strip names whatever
APLAT, APLATARM, APVERT and APVERTARM carry, so LOC and GS need no display
change. Nothing here is built in fix-gateway: the states are the design's,
set by hand. Run from a pyEfis checkout (README.md in this directory):

    cp <fix-gateway>/doc/evidence/aprils1/render_strip.py docs/images/autopilot/
    GENERATE_SCREENSHOTS=1 PYTHONPATH=src QT_QPA_PLATFORM=offscreen \\
        APRILS1_OUT=<fix-gateway>/doc/evidence/aprils1 \\
        python -m pytest docs/images/autopilot/render_strip.py --no-cov -q -s
"""

import os

import pytest

from pyefis.instruments import autopilot as ap
from pyefis.instruments.autopilot import fma
from tests.instruments.autopilot.conftest import Clock
from tests.instruments.autopilot.test_autopilot_panel import CONTRACT
from tests.screenshots import generate_screenshots as gs

OUT = os.environ.get("APRILS1_OUT", os.path.dirname(__file__))
KEYS = dict(CONTRACT, APALTREF=("int", -1000, 60000, 0, 2000))
CAPS = "AP,FD,LVL,HDG,NAV,APR,IAS,VS,ALT,DISC"

BASE = {
    "APCAPS": CAPS, "APENG": True, "FDENG": True, "YDENG": False,
    "APLAT": "GPS", "APLATARM": "", "APVERT": "ALT", "APVERTARM": "",
    "APALTCAP": False, "APALTREF": 3800, "APMSG": "", "APDISC": False,
    "HEADBUG": 241.0, "VSSEL": -700, "IASSEL": 0.0, "ALTSEL": 3000,
}

# (file, the state before, the state shown). A state that differs from the
# one before in APLAT or APVERT is drawn boxed and flashing, as the strip
# draws a fresh capture or reversion for its first 10 s.
STATES = [
    ("1_apr_armed_on_gps", None,
     {"APLAT": "GPS", "APLATARM": "LOC", "APVERT": "ALT", "APVERTARM": "GS",
      "APMSG": "APR: LOC and GS armed on NAV1"}),
    ("2_loc_captured", {"APLAT": "GPS", "APLATARM": "LOC", "APVERTARM": "GS"},
     {"APLAT": "LOC", "APLATARM": "", "APVERT": "ALT", "APVERTARM": "GS",
      "APMSG": "LOC captured: HSI to NAV1"}),
    ("3_gs_captured", {"APLAT": "LOC", "APVERT": "ALT", "APVERTARM": "GS"},
     {"APLAT": "LOC", "APVERT": "GS", "APVERTARM": ""}),
    ("4_gps_on_hsi_no_switch", None,
     {"APLAT": "GPS", "APLATARM": "LOC", "APVERT": "ALT", "APVERTARM": "GS",
      "APMSG": "APR: select NAV1 on the HSI for LOC"}),
    ("5_loc_only_no_glideslope", None,
     {"APLAT": "LOC", "APVERT": "VS", "APVERTARM": "", "VSSEL": -700,
      "APMSG": "APR: no glideslope on NAV1, LOC only"}),
    ("6_gs_lost", {"APLAT": "LOC", "APVERT": "GS"},
     {"APLAT": "LOC", "APVERT": "VS", "VSSEL": -600,
      "APMSG": "GS lost: no NAV1 glideslope"}),
    ("7_loc_lost", {"APLAT": "LOC", "APVERT": "GS"},
     {"APLAT": "ROL", "APVERT": "VS", "VSSEL": -600,
      "APMSG": "LOC lost: no NAV1 signal"}),
    ("8_gs_armed_above", None,
     {"APLAT": "LOC", "APVERT": "ALT", "APVERTARM": "GS",
      "APMSG": "GS armed: above the glideslope"}),
]


def _seed(fix, state):
    for key, (dtype, lo, hi, initial, tol) in KEYS.items():
        try:
            fix.db.get_item(key)
        except KeyError:
            fix.db.define_item(key, key, dtype, lo, hi, "", tol, "")
        fix.db.set_value(key, initial)
    for key, value in dict(BASE, **state).items():
        fix.db.set_value(key, value)
    for key in KEYS:
        item = fix.db.get_item(key)
        item.old = item.bad = item.fail = False


def _grab(qtbot, widget, size, name):
    widget.resize(*size)
    widget.show()
    qtbot.waitExposed(widget)
    qtbot.wait(300)
    out = os.path.join(OUT, name)
    assert widget.grab().save(out), f"failed to save {out}"
    print(f"wrote {out} {size}")


@pytest.mark.skipif(not gs.GENERATE, reason="set GENERATE_SCREENSHOTS=1 to render")
@pytest.mark.parametrize("name,before,state", STATES, ids=[s[0] for s in STATES])
def test_render_state(fix, qtbot, name, before, state):
    gs._load_fonts()
    _seed(fix, before if before is not None else state)
    # 1000.0 is in the "on" half of the strip's 0.5 s blink.
    strip = fma.ModeAnnunciator(clock=Clock(1000.0))
    qtbot.addWidget(strip)
    strip.resize(600, 44)
    strip.show()
    qtbot.waitExposed(strip)
    if before is not None:
        # Only the keys that change, so the strip sees one transition.
        now = dict(BASE, **state)
        was = dict(BASE, **before)
        for key, value in now.items():
            if was.get(key) != value:
                fix.db.set_value(key, value)
    _grab(qtbot, strip, (600, 44), f"strip_{name}.png")
    panel = ap.AutopilotPanel()
    qtbot.addWidget(panel)
    _grab(qtbot, panel, (600, 260), f"panel_{name}.png")
