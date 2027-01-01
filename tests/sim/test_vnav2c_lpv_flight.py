"""VNAV2c (fix-gateway#664) in the synthetic tier: an LPV approach flown end
to end through the real ``flightplan`` plugin (plugin_replay).

The lateral flight is QA1's KSSF RNAV (GPS) RWY 28 profile
(qa1-missed-coded-turn-kssf-r28.yaml): XTEND, GEARE, BEFOR (the FAF),
LANDD, RW28, then the missed approach to the GANLE hold. The generator flies
no glidepath, so the vertical half is laid over its rows here, as a WAAS
receiver would report it:

- ``GPS_ELLIPSOID_ALT``: the generator's altitude less the geoid
  separation (25.5 m at KSSF) until the FAF, then the FAS glidepath's own
  height from kssf_fas.path_height_ft (the fixture's formula, not the
  engine's geometry) down to the LTP, then the generator's again;
- ``GPS_PROTECTION_HORIZ`` 60 ft (18 m) and ``GPS_PROTECTION_VERT`` 100 ft
  (30 m), inside the block's 40 m HAL and 50 m VAL;
- one scripted event: for 20 s on the final, 3.0 nm before the GPIP, the
  VPL rises to 200 ft (61 m), over the VAL.

The pack holds KSSF R28 with its real FAS block (CRC A433594C), so the
engine's on-load CRC check runs on the FAA's own bytes.
"""

import math
from pathlib import Path

import pytest

import fixgw.geo as geo
from fixgw.plugins.flightplan.engine import APR_ACTIVE, APR_ARMED, APR_MISSED
from fixgw.sim import generator
from fixgw.sim.profile import load_profile

from ..plugins.flightplan import kssf_fas as kf
from . import plugin_replay

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "src/fixgw/sim/profiles/qa1-missed-coded-turn-kssf-r28.yaml"
HPL_FT = 60.0
VPL_FT = 100.0
VPL_EVENT_FT = 200.0
EVENT_NM = 3.0          # before the GPIP
EVENT_S = 20.0


@pytest.fixture(scope="module")
def run():
    return generator.generate(load_profile(str(PROFILE)))


_ONE_NM_OUT = kf.before_gpip(1.0)     # 1 nm on WGS-84 (Vincenty)
#: The sphere's along-track distance runs short of WGS-84's on this course
#: (0.17% here); uncorrected, that is 1.6 ft of glidepath at 3 nm.
_WGS84_PER_SPHERE = 1.0 / geo.distance_nm(kf.GPIP[0], kf.GPIP[1], *_ONE_NM_OUT)


def _nm_before_gpip(row):
    """Along the final course from the GPIP, on WGS-84; positive before it."""
    return geo.along_track_nm(kf.GPIP[0], kf.GPIP[1], _ONE_NM_OUT[0], _ONE_NM_OUT[1],
                              row["LAT"], row["LONG"]) * _WGS84_PER_SPHERE


def _waas_rows(run, protection=True):
    """The generated rows with the WAAS receiver's keys laid over them.

    Order: the receiver's keys first, then LONG, then LAT. The plugin runs a
    guidance cycle on a position write, rate limited to 5 Hz, so in a
    replay the second half of a row's position is skipped and the cycle
    sees the other half from the row before. With LONG first, the cycle on
    LAT sees this row's whole position and height; with the generator's
    order (LAT, then LONG) the westbound final would read the path 0.2 s
    behind, about 2 ft. On the final (FAF passed, LTP not yet) the aircraft
    is on the glidepath."""
    rows, passed_faf, event_t = [], False, None
    for t, row in run.rows:
        passed_faf = passed_faf or row.get("REFWPT") == "LANDD"
        d = _nm_before_gpip(row)
        on_final = passed_faf and d > kf.GPIP_BEYOND_LTP_NM
        waas = {}
        if on_final:
            waas["GPS_ELLIPSOID_ALT"] = kf.path_height_ft(d)
            waas["ALT"] = waas["GPS_ELLIPSOID_ALT"] + kf.GEOID_SEP_FT
        else:
            waas["GPS_ELLIPSOID_ALT"] = row["ALT"] - kf.GEOID_SEP_FT
        if protection:
            waas["GPS_PROTECTION_HORIZ"] = HPL_FT
            vpl = VPL_FT
            if on_final and d <= EVENT_NM and (event_t is None or t - event_t < EVENT_S):
                event_t = t if event_t is None else event_t
                vpl = VPL_EVENT_FT
            waas["GPS_PROTECTION_VERT"] = vpl
        # The generator reports its own protection levels (VNAV4); this
        # receiver's replace them, or there are none.
        rest = {k: v for k, v in row.items()
                if k not in waas and k not in ("LAT", "LONG", "GPS_PROTECTION_HORIZ", "GPS_PROTECTION_VERT")}
        rows.append((t, dict(waas, **rest, LONG=row["LONG"], LAT=row["LAT"])))
    return rows


def _fly(run, tmp_path, protection=True):
    pack = kf.write_pack(tmp_path / "procedures.sqlite")
    config = {"procedures_pack": pack, "integrity_key": "GPS_PROTECTION_HORIZ", "stand_in_key": "GPS_ACCURACY_HORIZ"}
    return plugin_replay.replay(_waas_rows(run, protection), config=config)


def test_an_lpv_approach_flown_end_to_end(run, tmp_path):
    rows = _fly(run, tmp_path)
    armed = [r for _t, r in rows if r["FPLAPR"] == APR_ARMED]
    active = [(t, r) for t, r in rows if r["FPLAPR"] == APR_ACTIVE]
    assert armed and active

    # Offered while armed, from the first armed row (both levels inside the limits).
    assert all(r["FPLAPRLVL"] == "LPV" and r["FPLVMODE"] == "GP" for r in armed)
    # Latched at activation and held to the MAP, the scripted VPL event included.
    assert all(r["FPLAPRLVL"] == "LPV" for _t, r in active)

    on_final = [(t, r) for t, r in active if 0.5 < _nm_before_gpip(r) < 6.0]
    assert len(on_final) > 500
    event = [(t, r) for t, r in on_final if r["GPS_PROTECTION_VERT"] == VPL_EVENT_FT]
    calm = [(t, r) for t, r in on_final if r["GPS_PROTECTION_VERT"] == VPL_FT]
    assert event and calm

    # On the glidepath: centred, valid, unflagged.
    for t, r in calm:
        assert abs(r["FPLVDEV"]) < 0.5, (t, r["FPLVDEV"])
        assert abs(r["FPLGSI"]) < 0.01, (t, r["FPLGSI"], r["FPLVDEV"])
        assert (r["FPLGSV"], r["FPLVDEVV"], r["FPLVFLGC"]) == (1.0, 1.0, 0), t
    # The VPL over the VAL: flagged (cause 4), invalid, the level unchanged.
    for t, r in event:
        assert (r["FPLAPRLVL"], r["FPLVFLGC"], r["FPLGSV"], r["FPLVDEVV"]) == ("LPV", 4, 0.0, 0.0), t
    # The flag clears the cycle after the VPL comes back.
    t_end = event[-1][0]
    after = next(r for t, r in on_final if t > t_end + 0.5)
    assert (after["FPLVFLGC"], after["FPLGSV"]) == (0, 1.0)

    # The scale: angular (d x tan 0.75 deg) inside 6.2 nm, the 15 m (49.21 ft)
    # inner clamp inside 0.62 nm. 1 ft: a row that ends on the plugin's 1 s
    # tick shows the cycle the tick ran before the row's own position, 37 ft
    # back along the final.
    for t, r in active:
        d_ft = _nm_before_gpip(r) * 6076.12
        if d_ft > 0.0:
            want = min(492.13, max(49.21, d_ft * math.tan(math.radians(0.75))))
            assert r["FPLVDEVFS"] == pytest.approx(want, abs=1.0), t

    # The missed approach releases the level.
    missed = [r for _t, r in rows if r["FPLAPR"] == APR_MISSED]
    assert missed
    assert all((r["FPLAPRLVL"], r["FPLVMODE"], r["FPLGSV"]) == ("", "", 0.0) for r in missed)


def test_the_same_flight_with_no_protection_level_never_offers_lpv(run, tmp_path):
    rows = _fly(run, tmp_path, protection=False)
    levels = {r["FPLAPRLVL"] for _t, r in rows if r["FPLAPR"] in (APR_ARMED, APR_ACTIVE)}
    assert levels == {"LNAV"}
