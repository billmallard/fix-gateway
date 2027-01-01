"""X-Plane reports the fix quality a WAAS receiver would (VNAV4,
fix-gateway#277).

With each new position in a slot the plugin writes, the fix_quality adapter
writes the slot's fix type and height above the ellipsoid, and the two
protection levels. The flight plan engine then offers an approach's vertical
levels on X-Plane's data as on a receiver's, with no sim case: the last test
flies KSSF RNAV (GPS) RWY 28 on what this adapter writes and is offered LPV.
"""

import logging
import struct
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from fixgw.plugins.flightplan.engine import APR_ACTIVE, APR_ARMED
from fixgw.plugins.xplane import MainThread
from fixgw.plugins.xplane import fixq
from fixgw.sim import fix_quality, generator, geoid
from fixgw.sim.profile import load_profile

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "src/fixgw/config"
PROFILE = ROOT / "src/fixgw/sim/profiles/qa1-missed-coded-turn-kssf-r28.yaml"
# On KSSF R28's final, between BEFOR and LANDD; elevation in metres.
LAT, LON, ELE_M = 29.33667, -98.40511, 300.0
FT_PER_M = 1.0 / 0.3048


class Item:
    def __init__(self):
        self.written = False
        self.timestamp = 0.0
        self.flags = [False, False, False, False, False]   # annunciate, old, bad, fail, secfail
        self.v = 0.0

    @property
    def value(self):
        return (self.v, *self.flags)


class Parent:
    """The plugin as the adapter sees it: a database of items, its log, and
    the position slots it holds."""

    def __init__(self, config):
        self.config = config
        self.log = logging.getLogger("test.xplane.fixq")
        self.items = {}
        self.writes = []
        self.slots = [1]
        self.now = 1000.0

    def db_get_item(self, key):
        return self.items.setdefault(key, Item())

    def db_write(self, key, value):
        item = self.db_get_item(key)
        self.now += 0.001
        item.v, item.written, item.timestamp = value, True, self.now
        self.writes.append((key, value))

    def keys(self):
        return [k for k, _v in self.writes]

    def __getattr__(self, name):
        # What the other adapters ask of the plugin (db_read, callbacks):
        # not this adapter's business.
        if name.startswith("__"):
            raise AttributeError(name)
        return MagicMock(name=name)


def shipped():
    with open(CONFIG / "connections" / "xplane.yaml") as f:
        return yaml.safe_load(f)["xplane"]


def thread(config=None):
    config = dict({"rpos_hz": 20}, **(config or {}))
    with patch("socket.socket"):
        return MainThread(Parent(config))


def rpos_packet(lon, lat, ele):
    return b"RPOS4" + struct.pack("<ddd10f", lon, lat, ele, 30.0, 2.5, 271.0, -1.0,
                                  -60.0, -1.5, 0.5, 0.0, 0.01, 0.0)


def position(xp, lat=LAT, lon=LON, ele_m=ELE_M):
    xp.parent.writes.clear()
    xp._ingest_rpos(rpos_packet(lon, lat, ele_m))
    xp.fix_quality.poll()
    return {k: v for k, v in xp.parent.writes if k not in ("GPS1LAT", "GPS1LONG", "GPS1TALT")}


def test_the_adapter_is_on_in_the_shipped_config_and_asks_for_the_gps_failure():
    assert "fix_quality" not in shipped()
    xp = thread()
    assert xp.fix_quality is not None
    assert (fixq.FIXQ_RREF_BASE, fixq.GPS_FAIL_DREF) in xp.subscriptions()
    indices = [i for i, _d in xp.subscriptions()]
    assert len(indices) == len(set(indices))


def test_a_new_position_is_reported_as_a_waas_fix():
    xp = thread()
    got = position(xp)
    want_ell = ELE_M * FT_PER_M + geoid.separation_m(LAT, LON) * FT_PER_M
    assert got == {"GPS1PROTECTION_HORIZ": fix_quality.HPL_FT, "GPS1PROTECTION_VERT": fix_quality.VPL_FT,
                   "GPS1ELLIPSOID_ALT": pytest.approx(want_ell, abs=1e-6), "GPS1FIX_TYPE": 3}
    # KSSF: the geoid 26.4 m below the ellipsoid, 87 ft.
    assert ELE_M * FT_PER_M - want_ell == pytest.approx(86.8, abs=0.5)


def test_no_new_position_no_report():
    xp = thread()
    position(xp)
    xp.parent.writes.clear()
    xp.fix_quality.poll()
    assert xp.parent.writes == []


def test_an_old_position_is_not_reported():
    xp = thread()
    position(xp)
    xp.parent.writes.clear()
    xp._ingest_rpos(rpos_packet(LON, LAT, ELE_M))
    xp.parent.db_get_item("GPS1TALT").flags[1] = True     # old
    xp.parent.writes.clear()
    xp.fix_quality.poll()
    assert xp.parent.writes == []


def test_x_planes_gps_failure_reports_no_fix_and_nothing_else_until_it_is_back(caplog):
    xp = thread()
    with caplog.at_level(logging.WARNING, logger="test.xplane.fixq"):
        assert xp.fix_quality.feed(fixq.FIXQ_RREF_BASE, 6.0)
        assert position(xp) == {"GPS1FIX_TYPE": fix_quality.NO_FIX}
        assert xp.fix_quality.feed(fixq.FIXQ_RREF_BASE, 0.0)
        assert set(position(xp)) == {"GPS1PROTECTION_HORIZ", "GPS1PROTECTION_VERT", "GPS1ELLIPSOID_ALT",
                                     "GPS1FIX_TYPE"}
    said = [r.getMessage() for r in caplog.records]
    assert "xplane: X-Plane's GPS is failed: fix type 1" in said
    assert "xplane: X-Plane's GPS is back: fix type 3" in said
    assert not xp.fix_quality.feed(fixq.FIXQ_RREF_BASE + 1, 6.0)


def test_the_block_degrades_the_report_from_the_start():
    xp = thread({"fix_quality": {"vpl_ft": 200, "hpl_ft": 150.5, "fix_type": 4}})
    got = position(xp)
    assert (got["GPS1PROTECTION_VERT"], got["GPS1PROTECTION_HORIZ"], got["GPS1FIX_TYPE"]) == (200.0, 150.5, 4)


def test_a_bad_block_turns_the_report_off_and_says_so(caplog):
    with caplog.at_level(logging.ERROR, logger="test.xplane.fixq"):
        xp = thread({"fix_quality": {"vpl": 200}})
    assert xp.fix_quality is None
    assert any("fix_quality: unknown vpl" in r.getMessage() for r in caplog.records)


def test_enabled_false_reports_nothing():
    xp = thread({"fix_quality": {"enabled": False}})
    assert xp.fix_quality is None
    assert fixq.GPS_FAIL_DREF not in [d for _i, d in xp.subscriptions()]


def test_each_slot_reports_its_own_protection_levels():
    """Every GPS qualifier moves with its slot, so compute's position select
    never pairs one source's levels with another's position (roadmap 9.1,
    "Source selection for position", decision (b))."""
    xp = thread()
    xp.parent.slots = [1, 2]
    for key, value in (("GPS2LAT", LAT), ("GPS2LONG", LON), ("GPS2TALT", 900.0)):
        xp.parent.db_write(key, value)
    got = position(xp)
    assert {k for k in got if "PROTECTION" in k} == {"GPS1PROTECTION_HORIZ", "GPS1PROTECTION_VERT",
                                                     "GPS2PROTECTION_HORIZ", "GPS2PROTECTION_VERT"}
    assert got["GPS2ELLIPSOID_ALT"] == pytest.approx(900.0 + geoid.separation_m(LAT, LON) * FT_PER_M)
    assert got["GPS2FIX_TYPE"] == 3


def _xplane_rows(run, *, failed_between=None):
    """The generated flight as X-Plane would put it on the bus: its position
    through RPOS, and the fix quality this adapter writes for it, in place of
    the generator's own."""
    xp = thread()
    rows = []
    for t, row in run.rows:
        row = {k: v for k, v in row.items() if k not in ("GPS_FIX_TYPE", "GPS_ELLIPSOID_ALT",
                                                         "GPS_PROTECTION_HORIZ", "GPS_PROTECTION_VERT")}
        if "LAT" in row and "LONG" in row:
            if failed_between:
                xp.fix_quality.feed(fixq.FIXQ_RREF_BASE, 6.0 if failed_between[0] <= t < failed_between[1] else 0.0)
            got = position(xp, row["LAT"], row["LONG"], row["ALT"] / FT_PER_M)
            # compute's position select, slot 1 in use: GPS1X to GPS_X.
            quality = {"GPS_" + k[4:]: v for k, v in got.items()}
            lat, lon = row.pop("LAT"), row.pop("LONG")
            row = dict(quality, **row, TALT=row["ALT"], LONG=lon, LAT=lat)
        rows.append((t, row))
    return rows


def _replay(rows, tmp_path):
    from tests.plugins.flightplan import kssf_fas as kf
    from tests.sim import plugin_replay
    pack = kf.write_pack(tmp_path / "procedures.sqlite")
    config = {"procedures_pack": pack, "integrity_key": "GPS_PROTECTION_HORIZ",
              "stand_in_key": "GPS_ACCURACY_HORIZ"}
    return plugin_replay.replay(rows, config=config)


def test_kssf_rwy_28_on_x_planes_report_is_offered_lpv_and_holds_it_through_a_gps_failure(tmp_path):
    run = generator.generate(load_profile(str(PROFILE)))
    t_final = next(e["t"] for e in run.timeline if e.get("to") == "LANDD") + 20.0
    rows = _replay(_xplane_rows(run, failed_between=(t_final, t_final + 10.0)), tmp_path)
    armed = {r["FPLAPRLVL"] for _t, r in rows if r["FPLAPR"] == APR_ARMED}
    active = [(t, r) for t, r in rows if r["FPLAPR"] == APR_ACTIVE]
    assert armed == {"LPV"}
    assert active[0][0] < t_final
    assert {r["FPLAPRLVL"] for _t, r in active} == {"LPV"}
    # X-Plane's GPS failed on the final: no 3-D fix, cause 1, LPV held.
    failed = [r for t, r in active if t_final + 0.5 < t < t_final + 10.0]
    assert failed and all((r["FPLVFLGC"], r["FPLGSV"]) == (1, 0.0) for r in failed)
    back = [r for t, r in active if t > t_final + 12.0]
    assert back and all((r["FPLVFLGC"], r["FPLGSV"]) == (0, 1.0) for r in back)
