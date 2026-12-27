"""VNAV2b (fix-gateway#663): LNAV/VNAV and LNAV+V on the coded vertical
angle, with hold and flag.

The keys and their rules are VNAV2a's, ratified by Bill on 2026-12-23
(doc/vertical_guidance_keys.md). Hold and flag is Bill's ruling of
2026-12-15 (AER-7987) on AIM 1-1-18.d.2: the level is chosen at activation
and held, lost integrity raises the vertical flag, and the level never
changes on its own.

The golden numbers are worked by hand from the fixture's path (3.00 deg
through 605 ft MSL at RW28, a 40 ft TCH over its 565 ft threshold,
vnav_fixture.py) and VNAV2a section 4's full scale (d x tan 0.75 deg, d to
the GPIP, clamped 492.13 ft outer and 147.64 ft inner). The GPIP is
40 / tan 3.00 deg = 763.25 ft beyond the threshold (AER-9165):

    nm before RW28   path (ft MSL)   d (ft)     full scale (ft)
    8.0              3152.49         49372.21   646.32 -> 492.13 (outer clamp)
    4.0              1878.74         25067.73   328.15 (angular)
    1.0               923.44          6839.37    89.53 -> 147.64 (inner clamp)

A pack with no TCH measures d to the threshold: 318.16 ft at 4.0 nm.
"""

import pytest

import fixgw.plugins.flightplan.engine as engine
import fixgw.plugins.flightplan.vertical as vertical

from . import vnav_fixture as fx
from .routes import load

VPL_GOOD = vertical.Inputs(vpl=vertical.VPL_OK, vpl_ft=100.0, alt_ft=None)  # under the 164 ft VAL
GOOD_ACC_NM = 0.01


def inputs(alt_ft, vpl=vertical.VPL_OK, vpl_ft=100.0):
    return vertical.Inputs(vpl=vpl, vpl_ft=vpl_ft if vpl == vertical.VPL_OK else None, alt_ft=alt_ft)


class Flight:
    """The fixture approach loaded into a real Engine, TO = BEFOR (the FAF),
    flown east along the final course."""

    def __init__(self, path=fx.coded_path(), aprtype="RNAV", levels=None):
        cfg = {} if levels is None else {"vertical_levels": levels}
        self.e = engine.Engine(cfg)
        load(self.e, fx.route(), "R28", 1, fx.segments(), aprtype=aprtype, dbcyc=fx.CYCLE)
        self.e.set_vertical_path(path)
        self.e.handle_command("1 ACT 2", (0.0, fx.lon_before_map(9.0), True))
        self.t = 1000.0

    def at(self, nm_before_map, vin, fix_ok=True, acc_nm=GOOD_ACC_NM):
        self.t += 1.0
        return self.e.update(0.0, fx.lon_before_map(nm_before_map), 120.0, 0.0, True, fix_ok, acc_nm, self.t,
                             vertical_inputs=vin)

    def activate(self, vin):
        """Armed at 8 nm, active from 6 nm (1 nm before the FAF), on to 4 nm
        past it. Returns the 4 nm output."""
        out = self.at(8.0, vin)
        assert out["apr"] == engine.APR_ARMED
        out = self.at(6.0, vin)
        assert out["apr"] == engine.APR_ACTIVE
        return self.at(4.0, vin)


def vertical_keys(out):
    return {k: out[k] for k in ("aprlvl", "vmode", "vdev", "vdevfs", "vdevv", "vflgc", "gsi", "gsv")}


# ---------------------------------------------------------------------------
# Golden points, one level at a time
# ---------------------------------------------------------------------------


def test_lnav_vnav_golden_points_armed_active_and_close_in():
    f = Flight()
    # Armed, 8 nm out, 100 ft above the path: outer clamp.
    out = f.at(8.0, inputs(3252.49))
    assert out["apr"] == engine.APR_ARMED
    assert out["aprlvl"] == "LNAV/VNAV"
    assert out["vmode"] == "GP"
    assert out["vdev"] == pytest.approx(100.0, abs=0.05)
    assert out["vdevfs"] == pytest.approx(492.13, abs=0.01)
    assert out["gsi"] == pytest.approx(-100.0 / 492.13, abs=1e-4)   # above the path: negative, diamond down
    assert (out["vdevv"], out["gsv"], out["vflgc"]) == (1.0, 1.0, 0)

    # Active, 4 nm out, 78.74 ft below: angular.
    f.at(6.0, inputs(2515.0))
    out = f.at(4.0, inputs(1800.0))
    assert out["apr"] == engine.APR_ACTIVE
    assert out["act_leg"] == 3          # past the FAF, TO = LANDD
    assert out["aprlvl"] == "LNAV/VNAV"
    assert out["vdev"] == pytest.approx(-78.74, abs=0.05)
    assert out["vdevfs"] == pytest.approx(328.15, abs=0.05)
    assert out["gsi"] == pytest.approx(78.74 / 328.15, abs=1e-3)    # below: positive, diamond up
    assert (out["vdevv"], out["gsv"], out["vflgc"]) == (1.0, 1.0, 0)

    # 1 nm out, 200 ft high: inner clamp, needle pinned.
    f.at(2.5, inputs(1100.0))
    out = f.at(1.0, inputs(1123.44))
    assert out["act_leg"] == 4          # TO = RW28
    assert out["vdev"] == pytest.approx(200.0, abs=0.05)
    assert out["vdevfs"] == pytest.approx(147.64, abs=0.01)
    assert out["gsi"] == -1.0


def test_lnav_plus_v_golden_point_when_the_approach_does_not_authorize_lnav_vnav():
    # PAMR R08-Y's W record: "ALPV       N          ALNAV", LNAV/VNAV not
    # authorized. The coded angle gives advisory guidance on the LNAV line.
    f = Flight(path=fx.coded_path(lnav_vnav=False))
    out = f.activate(inputs(1800.0))
    assert out["aprlvl"] == "LNAV+V"
    assert out["vmode"] == "GP"
    assert out["vdev"] == pytest.approx(-78.74, abs=0.05)
    assert out["vdevfs"] == pytest.approx(328.15, abs=0.05)
    assert out["gsi"] == pytest.approx(78.74 / 328.15, abs=1e-3)
    assert (out["vdevv"], out["gsv"], out["vflgc"]) == (1.0, 1.0, 0)


def test_the_full_scale_is_measured_to_the_gpip_beyond_the_threshold():
    # AER-9165: d runs to the GPIP, 40 / tan 3.00 deg = 763.25 ft beyond
    # RW28. At 2.5 nm: (15190.30 + 763.25) x tan 0.75 deg = 208.84 ft. To
    # the threshold it would be 198.85 ft, the needle 5.0% more sensitive.
    assert vertical.gpip_beyond_map_ft(fx.coded_path()) == pytest.approx(763.25, abs=0.01)
    f = Flight()
    f.activate(inputs(1800.0))
    out = f.at(2.5, inputs(1451.09))       # the path at 2.5 nm, 1401.09 ft, plus 50
    assert out["act_leg"] == 3             # TO = LANDD
    assert out["vdev"] == pytest.approx(50.0, abs=0.05)
    assert out["vdevfs"] == pytest.approx(208.84, abs=0.05)
    assert out["gsi"] == pytest.approx(-50.0 / 208.84, abs=1e-3)


def test_a_pack_with_no_tch_measures_the_full_scale_to_the_threshold():
    # A pack from before AER-9164, or a TCH not plausible: d to the
    # threshold, as before AER-9165. The path itself does not move.
    assert vertical.gpip_beyond_map_ft(fx.coded_path(tch_ft=None)) == 0.0
    f = Flight(path=fx.coded_path(tch_ft=None))
    out = f.activate(inputs(1800.0))
    assert out["vdev"] == pytest.approx(-78.74, abs=0.05)
    assert out["vdevfs"] == pytest.approx(318.16, abs=0.05)
    out = f.at(2.5, inputs(1451.09))
    assert out["vdev"] == pytest.approx(50.0, abs=0.05)
    assert out["vdevfs"] == pytest.approx(198.85, abs=0.05)
    # The clamps hold either way: 8 nm is outside, 1 nm inside.
    for path in (fx.coded_path(), fx.coded_path(tch_ft=None)):
        f = Flight(path=path)
        assert f.at(8.0, inputs(3152.49))["vdevfs"] == pytest.approx(492.13, abs=0.01)
        f.activate(inputs(1800.0))
        f.at(2.5, inputs(1100.0))
        assert f.at(1.0, inputs(923.44))["vdevfs"] == pytest.approx(147.64, abs=0.01)


def test_lnav_plus_v_is_offered_when_the_vpl_is_over_the_lnav_vnav_val():
    f = Flight()
    out = f.at(8.0, inputs(3152.49, vpl_ft=200.0))
    assert out["aprlvl"] == "LNAV+V"
    assert out["vdev"] == pytest.approx(0.0, abs=0.05)


def test_a_source_with_no_vertical_integrity_data_gets_the_lateral_level_only():
    # Every shipped position source today: no VPL has ever been written.
    f = Flight()
    out = f.activate(inputs(1800.0, vpl=vertical.VPL_NEVER))
    assert vertical_keys(out) == {"aprlvl": "LNAV", "vmode": "", "vdev": 0.0, "vdevfs": 0.0, "vdevv": 0.0,
                                  "vflgc": 0, "gsi": 0.0, "gsv": 0.0}


def test_no_coded_path_gives_lnav_on_an_rnav_approach_and_nothing_on_an_ils():
    out = Flight(path=None).activate(inputs(1800.0))
    assert (out["aprlvl"], out["vmode"]) == ("LNAV", "")
    out = Flight(path=None, aprtype="ILS").activate(inputs(1800.0))
    assert (out["aprlvl"], out["vmode"]) == ("", "")


def test_the_configured_cap_limits_the_levels_offered():
    assert Flight(levels=[]).activate(inputs(1800.0))["aprlvl"] == "LNAV"
    assert Flight(levels=["LNAV+V"]).activate(inputs(1800.0))["aprlvl"] == "LNAV+V"


def test_no_level_and_no_path_before_the_approach_arms():
    f = Flight()
    out = f.at(40.0, inputs(5000.0))
    assert out["apr"] == engine.APR_NONE
    assert (out["aprlvl"], out["vmode"], out["gsv"]) == ("", "", 0.0)


# ---------------------------------------------------------------------------
# Hold and flag
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("vin, cause", [
    (inputs(1800.0, vpl_ft=200.0), vertical.FLAG_VPL_OVER_VAL),
    (inputs(1800.0, vpl=vertical.VPL_INVALID), vertical.FLAG_NO_VPL),
    (inputs(None), vertical.FLAG_ALTITUDE_LOST),
])
def test_integrity_lost_after_activation_flags_and_the_level_does_not_change(vin, cause):
    f = Flight()
    out = f.activate(inputs(1800.0))
    assert (out["aprlvl"], out["vflgc"], out["vdevv"]) == ("LNAV/VNAV", 0, 1.0)

    out = f.at(3.9, vin)
    assert out["apr"] == engine.APR_ACTIVE
    assert out["aprlvl"] == "LNAV/VNAV"     # held: no fail-down to LNAV+V or LNAV
    assert out["vmode"] == "GP"
    assert out["vflgc"] == cause
    assert (out["vdevv"], out["gsv"]) == (0.0, 0.0)

    # Integrity back: the flag clears, the same level.
    out = f.at(3.8, inputs(1750.0))
    assert (out["aprlvl"], out["vflgc"], out["vdevv"], out["gsv"]) == ("LNAV/VNAV", 0, 1.0, 1.0)


def test_lateral_integrity_lost_holds_the_level_through_the_drop_to_armed():
    # The lateral gate drops FPLAPR from active to armed on LOI (FP2). The
    # vertical flag rises with it (VNAV2a section 3), and the level holds.
    f = Flight()
    f.activate(inputs(1800.0))
    out = f.at(3.9, inputs(1790.0), acc_nm=0.5)     # over the 0.3 nm LNAV HAL
    assert out["integ"] is False
    assert out["apr"] == engine.APR_ARMED
    assert out["aprlvl"] == "LNAV/VNAV"
    assert out["vflgc"] == vertical.FLAG_LATERAL_INTEGRITY
    assert (out["vdevv"], out["gsv"]) == (0.0, 0.0)

    out = f.at(3.8, inputs(1750.0))
    assert out["apr"] == engine.APR_ACTIVE
    assert (out["aprlvl"], out["vflgc"], out["vdevv"]) == ("LNAV/VNAV", 0, 1.0)


def test_a_lost_3d_fix_flags_cause_1_and_holds_the_level():
    f = Flight()
    f.activate(inputs(1800.0))
    out = f.at(3.9, inputs(1790.0), fix_ok=False)
    assert out["fail"] is True
    assert out["aprlvl"] == "LNAV/VNAV"
    assert out["vflgc"] == vertical.FLAG_NO_3D_FIX
    assert (out["vdevv"], out["gsv"]) == (0.0, 0.0)


def test_a_fix_lost_during_an_integrity_loss_still_holds_the_level():
    f = Flight()
    f.activate(inputs(1800.0))
    f.at(3.9, inputs(1790.0), acc_nm=0.5)
    out = f.at(3.8, inputs(1750.0), fix_ok=False)
    assert (out["aprlvl"], out["vflgc"]) == ("LNAV/VNAV", vertical.FLAG_NO_3D_FIX)
    out = f.at(3.7, inputs(1720.0))
    assert (out["apr"], out["aprlvl"], out["vflgc"], out["vdevv"]) == (engine.APR_ACTIVE, "LNAV/VNAV", 0, 1.0)


def test_lnav_plus_v_is_never_flagged_for_the_vpl():
    # Advisory levels have no VAL: causes 3 and 4 never apply (VNAV2a section 5).
    f = Flight(path=fx.coded_path(lnav_vnav=False))
    f.activate(inputs(1800.0))
    out = f.at(3.9, inputs(1790.0, vpl=vertical.VPL_INVALID))
    assert (out["aprlvl"], out["vflgc"], out["vdevv"]) == ("LNAV+V", 0, 1.0)


def test_before_activation_a_short_level_is_not_offered_and_nothing_is_flagged():
    f = Flight()
    assert f.at(8.0, inputs(3152.49))["aprlvl"] == "LNAV/VNAV"
    out = f.at(7.9, inputs(3100.0, vpl_ft=200.0))
    assert (out["aprlvl"], out["vflgc"]) == ("LNAV+V", 0)
    out = f.at(7.8, inputs(3100.0, vpl=vertical.VPL_INVALID))
    assert (out["aprlvl"], out["vmode"], out["vflgc"]) == ("LNAV", "", 0)


# ---------------------------------------------------------------------------
# Never steps up
# ---------------------------------------------------------------------------


def test_a_level_latched_as_lnav_never_steps_up_when_vertical_integrity_appears():
    f = Flight()
    out = f.activate(inputs(1800.0, vpl=vertical.VPL_NEVER))
    assert out["aprlvl"] == "LNAV"
    for nm in (3.9, 3.0, 2.0, 1.0):
        out = f.at(nm, inputs(605.0 + nm * 318.0))
        assert (out["aprlvl"], out["vmode"], out["gsv"]) == ("LNAV", "", 0.0)


def test_a_level_latched_as_lnav_plus_v_never_steps_up_to_lnav_vnav():
    f = Flight()
    f.at(8.0, inputs(3152.49, vpl_ft=200.0))
    f.at(6.0, inputs(2515.0, vpl_ft=200.0))
    out = f.at(4.0, inputs(1878.74, vpl_ft=200.0))
    assert out["aprlvl"] == "LNAV+V"
    out = f.at(3.0, inputs(1560.0, vpl_ft=50.0))      # now well inside LNAV/VNAV's VAL
    assert out["aprlvl"] == "LNAV+V"


# ---------------------------------------------------------------------------
# When the hold ends
# ---------------------------------------------------------------------------


def test_the_missed_approach_releases_the_level():
    f = Flight()
    f.activate(inputs(1800.0))
    f.at(1.0, inputs(923.0))
    f.at(-0.01, inputs(605.0))                        # just past the MAP: suspended
    assert f.e._map_suspended is True
    f.e.handle_command("2 RESUME", (0.0, fx.lon_before_map(-0.01), True))
    out = f.at(-0.5, inputs(800.0))
    assert out["apr"] == engine.APR_MISSED
    assert vertical_keys(out) == {"aprlvl": "", "vmode": "", "vdev": 0.0, "vdevfs": 0.0, "vdevv": 0.0,
                                  "vflgc": 0, "gsi": 0.0, "gsv": 0.0}


def test_re_arming_from_before_the_faf_releases_the_level():
    f = Flight()
    out = f.activate(inputs(1800.0, vpl=vertical.VPL_NEVER))
    assert out["aprlvl"] == "LNAV"
    f.e.handle_command("2 ACT 2", (0.0, fx.lon_before_map(8.0), True))    # TO = BEFOR again
    out = f.at(8.0, inputs(3152.49))
    assert out["apr"] == engine.APR_ARMED
    assert out["aprlvl"] == "LNAV/VNAV"     # offered afresh, latched at the next activation


def test_the_held_level_survives_a_restart():
    f = Flight()
    f.activate(inputs(1800.0, vpl=vertical.VPL_NEVER))
    saved = f.e.to_persisted_dict()
    assert saved["vlevel_held"] == "LNAV"

    e2 = engine.Engine()
    e2.restore_from_dict(saved)
    e2.set_vertical_path(fx.coded_path(), restoring=True)
    out = e2.update(0.0, fx.lon_before_map(3.9), 120.0, 0.0, True, True, GOOD_ACC_NM, 2000.0,
                    vertical_inputs=inputs(1800.0))
    assert out["apr"] == engine.APR_ACTIVE
    assert out["aprlvl"] == "LNAV"          # not re-chosen as LNAV/VNAV after the restart


def test_a_different_approach_releases_the_held_level():
    v = vertical.Vertical()
    v.set_path(fx.coded_path())
    v.held = "LNAV"
    v.set_path(fx.coded_path())             # the same approach, recommitted
    assert v.held == "LNAV"
    v.set_path(fx.coded_path(lnav_vnav=False))
    assert v.held is None
