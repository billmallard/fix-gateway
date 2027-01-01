"""The sim sources' geoid (VNAV4): EGM96 on 30-minute nodes, bilinear.

Reference values: EGM96 at the poles, +13.61 m north and -29.53 m south
(NGA's EGM96 grid, the rows every model agrees on, one value each), and the
geoid's lowest point, about -107 m south of India. KSSF: -26.46 m at the
RWY 28 LTP, against the 25.5 m the FAS block's heights give, the 1 m
residual fixgw.sim.geoid states.
"""

import pytest

from fixgw.sim import fix_quality, geoid
from fixgw.sim.profile import ProfileError, load_profile

from ..plugins.flightplan import kssf_fas as kf


def test_the_poles_and_the_deepest_point():
    assert geoid.separation_m(90.0, 0.0) == pytest.approx(13.61, abs=0.01)
    assert geoid.separation_m(90.0, 123.0) == pytest.approx(13.61, abs=0.01)
    assert geoid.separation_m(-90.0, -45.0) == pytest.approx(-29.53, abs=0.01)
    low = min(geoid.separation_m(lat / 4.0, lon / 4.0) for lat in range(0, 41) for lon in range(280, 361))
    assert low == pytest.approx(-107.0, abs=1.5)


def test_kssf_is_within_a_metre_of_the_faas_separation():
    """At the RWY 28 LTP: the FAS block's orthometric less its ellipsoid
    height is 25.5 m, so N = -25.5 m on NAVD 88's geoid; EGM96 is 0.96 m
    lower."""
    fas = kf.KSSF_FAS
    n = geoid.separation_m(fas["ltp_lat"], fas["ltp_lon"])
    assert n == pytest.approx(-26.46, abs=0.01)
    assert -n - kf.GEOID_SEP_FT * 0.3048 == pytest.approx(0.96, abs=0.01)


def test_the_nodes_are_returned_as_stored_and_the_seam_is_continuous():
    assert geoid.separation_m(30.0, -98.5) == pytest.approx(geoid.separation_m(30.0, 261.5), abs=1e-9)
    for lat in (-60.0, 0.0, 45.5):
        east, west = geoid.separation_m(lat, 359.999), geoid.separation_m(lat, 0.0)
        assert east == pytest.approx(west, abs=0.01)
    # Between two nodes the value lies between them.
    a, b = geoid.separation_m(30.0, -98.5), geoid.separation_m(30.0, -98.0)
    assert min(a, b) <= geoid.separation_m(30.0, -98.25) <= max(a, b)


def test_ellipsoid_height_is_msl_plus_the_geoid():
    assert geoid.ellipsoid_ft(29.33667, -98.40511, 1000.0) == pytest.approx(
        1000.0 + geoid.separation_m(29.33667, -98.40511) / 0.3048)


@pytest.mark.parametrize("bad", [float("nan"), 91.0])
def test_no_geoid_off_the_earth(bad):
    with pytest.raises(ValueError):
        geoid.separation_m(bad, 0.0)


def test_the_fix_quality_block_parses_and_refuses():
    assert fix_quality.parse(None) == {"fix_type": 3, "hpl_ft": fix_quality.HPL_FT, "vpl_ft": fix_quality.VPL_FT}
    assert fix_quality.parse({"vpl_ft": 200})["vpl_ft"] == 200.0
    for bad in ({"vpl": 1}, {"vpl_ft": -1}, {"fix_type": 2.5}, {"fix_type": 6}, {"hpl_ft": True}, [1]):
        with pytest.raises(ValueError):
            fix_quality.parse(bad)


PROFILE = """
name: x
description: x
cifp: {cycle: "2611", file: cifp/FAACIFP18-2611-KSSF-R28}
aircraft: {tas_kt: 110, climb_fpm: 700, descent_fpm: 600, bank_max_deg: 25}
environment: {magvar_deg: -3.0, wind: {from_deg: 0, kt: 0}}
start: {fix: GEARE, before_nm: 2.0, alt_ft: 3100, heading: on_course}
route:
  - procedure: {airport: KSSF, approach: R28, transition: XTEND, missed: true}
events:
  - id: bad
    at: {leg: GEARE-BEFOR, after_s: 0}
    do: %s
end: {after_event: bad}
"""


def _load(tmp_path, do):
    path = tmp_path / "p.yaml"
    path.write_text(PROFILE % do)
    return load_profile(str(path))


def test_a_degraded_event_needs_a_field_and_fields_need_the_event(tmp_path):
    assert _load(tmp_path, "{gps_degraded_s: 20, vpl_ft: 200}").events[0].do["vpl_ft"] == 200
    for do, says in (("{gps_degraded_s: 20}", "needs one of"),
                     ("{gps_loss_s: 20, vpl_ft: 200}", "goes with gps_degraded_s"),
                     ("{gps_degraded_s: 20, vpl_ft: -5}", "not a number")):
        with pytest.raises(ProfileError, match=says):
            _load(tmp_path, do)
