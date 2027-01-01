"""ROLLIN1 (fix-gateway#719): a fly-by turn starts the roll-in lead before its
arc, so an airplane rolling in at the guidance computer's rate joins the arc.

The arc, and the map's drawing of it, do not move. Turn start does: the
course pointer moves to the next leg GS * bank / (2 rate) earlier, and from
there to the arc's start the needle reads from the leg into the fix, the
path still flown, never from the next leg's line.
"""

import pytest

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.plugins.guidance import laws
from fixgw.sim import refnav

from .routes import load
from .test_engine import _turn_route, nm_to_deg_lon

R_120 = 0.7831
LEAD_120 = 120.0 / 3600.0 * 15.0 / 5.0 / 2.0    # 0.05 nm


def test_the_engine_reference_and_guidance_computer_share_one_roll_rate():
    assert engine.ROLL_RATE_DPS_DEFAULT == laws.ROLL_RATE_DPS == refnav.ROLL_RATE_DPS


@pytest.mark.parametrize("gs,bank,rate,want", [
    (120.0, 15.0, 5.0, 0.05),
    (130.0, 15.0, 5.0, 0.0542),
    (120.0, 15.0, 3.0, 0.0833),
    (120.0, 15.0, 0.0, 0.0),
])
def test_roll_in_lead_is_half_the_roll_in_distance(gs, bank, rate, want):
    assert engine.roll_in_lead_nm(gs, 5.0, bank, rate) == pytest.approx(want, abs=1e-4)
    assert refnav.roll_in_lead_nm(gs, 5.0, bank, rate) == pytest.approx(want, abs=1e-4)


def test_roll_in_lead_is_never_more_than_the_turns_own_lead():
    assert engine.roll_in_lead_nm(120.0, 0.02) == 0.02
    assert engine.roll_in_lead_nm(120.0, 0.0) == 0.0


def _fly_straight(e, lon0, seconds, gs_kt=120.0, dt=0.25):
    """Due east along the _turn_route A->B leg, never turning."""
    rows, lon, t = [], lon0, 1000.0
    while t < 1000.0 + seconds:
        out = e.update(0.0, lon, gs_kt, 0.0, True, None, None, t)
        rows.append((t, lon, out))
        lon += nm_to_deg_lon(gs_kt * dt / 3600.0)
        t += dt
    return rows


@pytest.mark.parametrize("rate,lead", [(5.0, LEAD_120), (0.0, 0.0)])
def test_turn_start_leads_the_arc_by_the_roll_in(rate, lead):
    e = engine.Engine({"roll_rate_dps": rate})
    route = _turn_route()
    load(e, route, "T", 1)
    e.handle_command("1 ACT 2", (0.0, 0.0, True))
    b = route[1]
    start = b.lon - nm_to_deg_lon(3.0)
    e.update(0.0, start, 120.0, 0.0, True, None, None, 999.0)
    rows = _fly_straight(e, start, 85.0)
    i_turn = next(i for i, r in enumerate(rows) if r[2]["crs"] < 45.0)
    _, lon_turn, _ = rows[i_turn]
    # Within one 0.25 s step (0.008 nm).
    assert geo.distance_nm(0.0, lon_turn, b.lat, b.lon) == pytest.approx(R_120 + lead, abs=0.01)
    # The arc is the one d_ta gives: tangent R_120 before B, radius R_120.
    assert e._turn_arc["r_nm"] == pytest.approx(R_120, abs=0.001)
    # From turn start to the arc's start, on the leg in: a centred needle.
    for _, lon, out in rows[i_turn:]:
        if geo.distance_nm(0.0, lon, b.lat, b.lon) < R_120 - 0.005:
            break
        assert out["crs"] == pytest.approx(0.0, abs=0.5)
        assert abs(out["xtk"]) < 0.002


def test_before_rollin1_a_turn_started_early_read_the_next_legs_line():
    """What the leg-in rule replaces: the B->C line, 0.8 nm off, at the same
    point. A NAV law fed that would bank to its 45 deg intercept at once."""
    route = _turn_route()
    b, c = route[1], route[2]
    lon = b.lon - nm_to_deg_lon(R_120 + LEAD_120)
    assert geo.cross_track_nm(b.lat, b.lon, c.lat, c.lon, 0.0, lon) == pytest.approx(
        -(R_120 + LEAD_120), abs=0.01)
