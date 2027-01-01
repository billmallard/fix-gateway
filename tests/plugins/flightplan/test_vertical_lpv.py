"""VNAV2c (fix-gateway#664): LPV and LP from the FAS data block, gated on
the protection levels, with hold and flag.

KSSF RNAV (GPS) RWY 28 with its real FAS block (kssf_fas.py): 3.00 deg,
TCH 40 ft, HAL 40 m (131.23 ft), VAL 50 m (164.04 ft). Positions are
given as nm before the GPIP, on the final course; the GPIP is 0.1256 nm
beyond the LTP, the FAF (BEFOR) 6.25 nm before the LTP.

Golden points. The path height is the fixture's independent formula
(h = LTP height + D tan 3.00 deg + (D - G)^2 / 2R); the full scale is
VNAV2a section 4's, D x tan 0.75 deg clamped 492.13 ft outer and, for
LPV, 49.21 ft (15 m) inner:

    D before GPIP   path (ft, ellipsoid)   full scale (ft)
    9.0             3416.8                 715.9 -> 492.13 (outer clamp)
    4.0             1768.3                 318.16 (angular)
    1.0              800.4                  79.54 (angular)
    0.3              576.9                  23.86 -> 49.21 (inner clamp)

The engine measures D in 3-D, so it reads up to 0.4 ft and 0.04% off
these; the tolerances below allow that and no more. A flat-earth path
(the coded path's form) would read 13.3 ft high at 4.0 nm and fail.
"""

import pytest

import fixgw.plugins.flightplan.engine as engine
import fixgw.plugins.flightplan.vertical as vertical
from fixgw.plugins.flightplan import procedures_pack

from . import kssf_fas as fx
from .routes import load

FT_PER_NM = vertical.FT_PER_NM
HPL_GOOD = 60.0     # ft, 18 m, inside the 40 m HAL
VPL_GOOD = 100.0    # ft, 30 m, inside the 50 m VAL


def lpv_fas():
    return procedures_pack.fas_path(fx.KSSF_FAS)


def inputs(h_ft, hpl_ft=HPL_GOOD, vpl_ft=VPL_GOOD, vpl=vertical.VPL_OK, talt=None):
    return vertical.Inputs(vpl=vpl, vpl_ft=vpl_ft if vpl == vertical.VPL_OK else None, alt_ft=talt,
                           hpl_ft=hpl_ft, ell_alt_ft=h_ft)


class Flight:
    """KSSF R28 loaded into a real Engine with its FAS block, TO = BEFOR
    (the FAF), flown along the final course."""

    def __init__(self, fas=None, path=None, levels=None):
        cfg = {} if levels is None else {"vertical_levels": levels}
        self.e = engine.Engine(cfg)
        load(self.e, fx.route(), "R28", 1, fx.segments(), aprtype="RNAV", dbcyc=fx.CYCLE)
        self.e.set_vertical_path(path, fas=fas if fas is not None else lpv_fas())
        lat, lon = fx.before_gpip(12.0)
        self.e.handle_command("1 ACT 2", (lat, lon, True))
        self.t = 1000.0

    def at(self, nm_before_gpip, vin, fix_ok=True, acc_ft=None):
        """One cycle. The integrity gate's bound is the HPL in vin, as the
        plugin gives it, unless acc_ft says otherwise."""
        self.t += 1.0
        lat, lon = fx.before_gpip(nm_before_gpip)
        acc_ft = vin.hpl_ft if acc_ft is None else acc_ft
        return self.e.update(lat, lon, 120.0, 0.0, True, fix_ok, None if acc_ft is None else acc_ft / FT_PER_NM,
                             self.t, vertical_inputs=vin, integrity_monitored=vin.hpl_ft is not None)

    def on_path(self, nm, offset_ft=0.0, **kw):
        """On the FAS glidepath (plus offset_ft); TALT, for the coded path's
        levels, is the same height above the geoid (25.5 m above the
        ellipsoid here) unless kw gives one."""
        h = fx.path_height_ft(nm) + offset_ft
        kw.setdefault("talt", h + fx.GEOID_SEP_FT)
        return self.at(nm, inputs(h, **kw))

    def activate(self, **kw):
        """Armed at 9 nm, active from 7 nm (0.6 nm before the FAF), on to
        4 nm. Returns the 4 nm output."""
        out = self.on_path(9.0, **kw)
        assert out["apr"] == engine.APR_ARMED
        out = self.on_path(7.0, **kw)
        assert out["apr"] == engine.APR_ACTIVE
        for nm in (6.0, 5.0):
            self.on_path(nm, **kw)
        return self.on_path(4.0, **kw)


def vkeys(out):
    return {k: out[k] for k in ("aprlvl", "vmode", "vdev", "vdevfs", "vdevv", "vflgc", "gsi", "gsv")}


# ---------------------------------------------------------------------------
# Golden points
# ---------------------------------------------------------------------------
def test_lpv_golden_points_armed_active_and_close_in():
    f = Flight()
    out = f.on_path(9.0, offset_ft=100.0)
    assert out["apr"] == engine.APR_ARMED
    v = vkeys(out)
    assert (v["aprlvl"], v["vmode"], v["vdevv"], v["vflgc"]) == ("LPV", "GP", 1.0, 0)
    assert v["vdev"] == pytest.approx(100.0, abs=0.5)
    assert v["vdevfs"] == pytest.approx(492.13, abs=0.01)
    assert v["gsi"] == pytest.approx(-100.0 / 492.13, abs=1e-3)

    f.on_path(7.0)
    for nm in (6.0, 5.0):
        f.on_path(nm)
    v = vkeys(f.on_path(4.0, offset_ft=-50.0))
    assert (v["aprlvl"], v["vdevv"], v["vflgc"], v["gsv"]) == ("LPV", 1.0, 0, 1.0)
    assert v["vdev"] == pytest.approx(-50.0, abs=0.5)
    assert v["vdevfs"] == pytest.approx(318.16, abs=0.15)
    assert v["gsi"] == pytest.approx(50.0 / 318.16, abs=2e-3)

    for nm in (3.0, 2.0):
        f.on_path(nm)
    v = vkeys(f.on_path(1.0, offset_ft=20.0))
    assert v["vdev"] == pytest.approx(20.0, abs=0.5)
    assert v["vdevfs"] == pytest.approx(79.54, abs=0.05)
    assert v["gsi"] == pytest.approx(-20.0 / 79.54, abs=7e-3)

    v = vkeys(f.on_path(0.3, offset_ft=100.0))
    assert v["vdevfs"] == pytest.approx(49.21, abs=0.01)
    assert v["gsi"] == -1.0


def test_on_the_glidepath_reads_zero_all_the_way_down():
    f = Flight()
    f.activate()
    for nm in (3.5, 3.0, 2.0, 1.0, 0.5, 0.2):
        out = f.on_path(nm)
        assert out["vdev"] == pytest.approx(0.0, abs=0.5), nm
        assert out["vdevv"] == 1.0


def test_over_the_ltp_the_path_is_the_tch_up():
    f = Flight()
    f.activate()
    for nm in (3.0, 2.0, 1.0, 0.5):
        f.on_path(nm)
    gip = fx.GPIP_BEYOND_LTP_NM
    out = f.at(gip, inputs(fx.LTP_H_FT + fx.TCH_FT))
    assert out["vdev"] == pytest.approx(0.0, abs=0.1)


# ---------------------------------------------------------------------------
# The gate: offered only inside the block's HAL and VAL
# ---------------------------------------------------------------------------
def test_lpv_is_offered_with_both_protection_levels_inside_the_limits():
    out = Flight().on_path(9.0, hpl_ft=fx.HAL_FT - 1.0, vpl_ft=fx.VAL_FT - 1.0)
    assert out["aprlvl"] == "LPV"


def test_an_hpl_over_the_hal_offers_lnav_vnav_not_lpv():
    # 42 m: over LPV's 40 m HAL, well inside the terminal 1 nm.
    out = Flight(path=coded()).on_path(9.0, hpl_ft=fx.HAL_FT + 7.0)
    assert out["integ"] is True
    assert out["aprlvl"] == "LNAV/VNAV"


def test_a_vpl_over_the_val_offers_lnav_plus_v_not_lpv():
    # Over LPV's 50 m VAL, which is also LNAV/VNAV's.
    out = Flight(path=coded()).on_path(9.0, vpl_ft=fx.VAL_FT + 5.0)
    assert out["aprlvl"] == "LNAV+V"


def test_a_source_with_no_protection_level_gets_no_lpv():
    # An accuracy stand-in (HFOM 30 ft, unmonitored) is never a protection
    # level, and no VPL was ever written.
    f = Flight(path=coded())
    h = fx.path_height_ft(9.0)
    out = f.at(9.0, vertical.Inputs(vpl=vertical.VPL_NEVER, hpl_ft=None, ell_alt_ft=h), acc_ft=30.0)
    assert out["aprlvl"] == "LNAV"
    # A VPL with no HPL is no better: LPV needs both.
    out = f.at(9.0, vertical.Inputs(vpl=vertical.VPL_OK, vpl_ft=VPL_GOOD, hpl_ft=None, ell_alt_ft=h,
                                    alt_ft=3400.0), acc_ft=30.0)
    assert out["aprlvl"] == "LNAV/VNAV"


def test_no_height_above_the_ellipsoid_gives_no_lpv():
    out = Flight(path=coded()).at(9.0, inputs(None, talt=3400.0))
    assert out["aprlvl"] == "LNAV/VNAV"


def test_the_cap_can_leave_lpv_out():
    out = Flight(path=coded(), levels=["LNAV/VNAV", "LNAV+V"]).on_path(9.0)
    assert out["aprlvl"] == "LNAV/VNAV"


def coded():
    return vertical.CodedPath(angle_deg=3.0, map_id="RW28", map_alt_ft=605.0, lnav_vnav=True, lnav=True, tch_ft=40.0)


# ---------------------------------------------------------------------------
# Hold and flag after activation
# ---------------------------------------------------------------------------
def test_vpl_over_val_after_activation_flags_and_holds_lpv():
    f = Flight(path=coded())
    assert f.activate()["aprlvl"] == "LPV"
    v = vkeys(f.on_path(3.9, vpl_ft=fx.VAL_FT + 1.0))
    assert (v["aprlvl"], v["vmode"], v["vflgc"], v["vdevv"], v["gsv"]) == ("LPV", "GP", 4, 0.0, 0.0)
    v = vkeys(f.on_path(3.8))
    assert (v["aprlvl"], v["vflgc"], v["vdevv"]) == ("LPV", 0, 1.0)


@pytest.mark.parametrize("kw, cause", [
    ({"vpl": vertical.VPL_INVALID}, vertical.FLAG_NO_VPL),
], ids=["vpl-failed"])
def test_a_lost_vpl_after_activation_flags_cause_3(kw, cause):
    f = Flight()
    f.activate()
    v = vkeys(f.on_path(3.9, **kw))
    assert (v["aprlvl"], v["vflgc"], v["vdevv"]) == ("LPV", cause, 0.0)


def test_a_lost_ellipsoid_height_after_activation_flags_cause_5():
    f = Flight()
    f.activate()
    v = vkeys(f.at(3.9, inputs(None, talt=1800.0)))
    assert (v["aprlvl"], v["vflgc"], v["vdevv"]) == ("LPV", vertical.FLAG_ALTITUDE_LOST, 0.0)


def test_hpl_over_the_hal_after_activation_is_a_lateral_loss_and_lpv_is_held():
    # 45 m: inside the LNAV HAL (0.3 nm) but over the block's 40 m. Once
    # LPV is held its HAL is the lateral gate's (VNAV2a section 3).
    f = Flight()
    f.activate()
    out = f.on_path(3.9, hpl_ft=45.0 * vertical.FT_PER_M)
    assert out["integ"] is False
    assert out["phase"] == "LOI"
    assert out["apr"] == engine.APR_ARMED
    v = vkeys(out)
    assert (v["aprlvl"], v["vflgc"], v["vdevv"]) == ("LPV", vertical.FLAG_LATERAL_INTEGRITY, 0.0)
    out = f.on_path(3.8)
    assert (out["integ"], out["apr"], out["aprlvl"], out["vflgc"]) == (True, engine.APR_ACTIVE, "LPV", 0)


def test_the_same_hpl_on_lnav_vnav_is_no_lateral_loss():
    # The block's HAL applies to LP and LPV only: held as LNAV/VNAV (no
    # HPL inside 40 m at activation), 45 m passes the LNAV HAL.
    hpl = 45.0 * vertical.FT_PER_M
    f = Flight(path=coded())
    out = f.on_path(9.0, hpl_ft=hpl, talt=3400.0)
    assert out["aprlvl"] == "LNAV/VNAV"
    out = f.on_path(7.0, hpl_ft=hpl, talt=2500.0)
    assert out["apr"] == engine.APR_ACTIVE
    out = f.on_path(6.0, hpl_ft=hpl, talt=2200.0)
    assert (out["integ"], out["aprlvl"]) == (True, "LNAV/VNAV")


def test_lpv_never_steps_down_to_lp_or_lnav():
    f = Flight(path=coded())
    f.activate()
    for kw in ({"vpl": vertical.VPL_INVALID}, {"vpl_ft": 500.0}, {"hpl_ft": 200.0}):
        assert f.on_path(3.5, **kw)["aprlvl"] == "LPV"


def test_a_level_latched_below_lpv_never_steps_up_to_it():
    f = Flight(path=coded())
    f.activate(vpl_ft=fx.VAL_FT + 5.0)     # LNAV+V at activation
    assert f.on_path(3.9)["aprlvl"] == "LNAV+V"


def test_the_held_lpv_survives_a_restart():
    f = Flight()
    f.activate()
    saved = f.e.to_persisted_dict()
    assert saved["vlevel_held"] == "LPV"
    e2 = engine.Engine()
    e2.restore_from_dict(saved)
    e2.set_vertical_path(None, restoring=True, fas=lpv_fas())
    assert e2.vertical.held == "LPV"
    assert e2.vertical.lateral_hal_nm() == pytest.approx(40.0 / 1852.0)


def test_a_restart_onto_a_pack_without_the_block_flags_cause_6():
    f = Flight()
    f.activate()
    f.e.set_vertical_path(None, restoring=True, fas=None)
    v = vkeys(f.on_path(3.9))
    assert (v["aprlvl"], v["vflgc"], v["vdevv"]) == ("LPV", vertical.FLAG_OTHER, 0.0)


def test_the_missed_approach_releases_lpv():
    f = Flight()
    f.activate()
    for nm in (3.0, 2.0, 1.0, 0.5, 0.2):
        f.on_path(nm)
    past = fx.GPIP_BEYOND_LTP_NM - 0.01
    f.on_path(past)
    assert f.e._map_suspended is True
    lat, lon = fx.before_gpip(past)
    f.e.handle_command("2 RESUME", (lat, lon, True))
    out = f.on_path(-0.5)
    assert out["apr"] == engine.APR_MISSED
    assert (out["aprlvl"], out["vmode"]) == ("", "")
    assert f.e.vertical.lateral_hal_nm() is None


# ---------------------------------------------------------------------------
# LP: lateral only, from an LP block
# ---------------------------------------------------------------------------
def lp_fas():
    return vertical.FasPath(**dict(vars(lpv_fas()), level="LP", val_m=0.0))


def test_lp_is_offered_on_an_lp_block_with_the_hpl_inside_its_hal():
    out = Flight(fas=lp_fas()).on_path(9.0, vpl=vertical.VPL_NEVER)
    v = vkeys(out)
    assert (v["aprlvl"], v["vmode"], v["vflgc"], v["gsv"]) == ("LP", "", 0, 0.0)


def test_lp_with_the_hpl_over_its_hal_is_not_offered():
    out = Flight(fas=lp_fas()).on_path(9.0, hpl_ft=fx.HAL_FT + 7.0)
    assert out["aprlvl"] == "LNAV"


def test_a_held_lp_uses_its_hal_for_the_lateral_gate():
    f = Flight(fas=lp_fas())
    assert f.activate(vpl=vertical.VPL_NEVER)["aprlvl"] == "LP"
    out = f.on_path(3.9, vpl=vertical.VPL_NEVER, hpl_ft=45.0 * vertical.FT_PER_M)
    assert (out["integ"], out["aprlvl"], out["vflgc"]) == (False, "LP", 0)


def test_the_vpl_is_gated_on_the_blocks_own_val():
    # An LPV with minima below 250 ft has a 35 m VAL (AIM 2026-07-09
    # 1-1-18.d.1): a 40 m VPL, inside LNAV/VNAV's 50 m, is over it.
    fas = vertical.FasPath(**dict(vars(lpv_fas()), val_m=35.0))
    vpl = 40.0 * vertical.FT_PER_M
    assert Flight(fas=fas, path=coded()).on_path(9.0, vpl_ft=vpl)["aprlvl"] == "LNAV/VNAV"
    f = Flight(fas=fas, path=coded())
    assert f.activate()["aprlvl"] == "LPV"
    out = f.on_path(3.9, vpl_ft=vpl)
    assert (out["aprlvl"], out["vflgc"]) == ("LPV", vertical.FLAG_VPL_OVER_VAL)
