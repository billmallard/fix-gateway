"""FIXLATCH1 (fix-gateway#714): a test feed that wrote GPS_FIX_TYPE once must
not leave the flight plan engine without guidance until a restart.

The Beelink bench, 2026-12-25: a display-performance feed wrote GPS_FIX_TYPE 3
straight onto the bus for 40 minutes and stopped. Three hours later X-Plane,
which sends no fix type, filled position slot 1. The select failed the feed's
leftover value, the engine read a receiver that went silent, and every
guidance output stayed failed: NAV refused.

The real compute plugin on the shipped compute.yaml and the real flight plan
plugin share the real database, as in the gateway.
"""

import pytest

from fixgw import cfg
import fixgw.plugins.compute as compute

from .test_plugin import _flying

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"


@pytest.fixture
def select(database):
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = compute.Plugin("compute", cc["compute"], meta)
    pl.start()
    yield
    pl.shutdown()


def _slot1(database, lon, fix_type=None):
    # One epoch from the source in slot 1; X-Plane writes no fix type.
    if fix_type is not None:
        database.write("GPS1FIX_TYPE", fix_type)
    database.write("GPS1GS", 120.0)
    database.write("GPS1TRACK", 90.0)
    database.write("GPS1LAT", 0.0)
    database.write("GPS1LONG", lon)


def _fly(pl, database, clock, seconds, fix_type=None, step=0.2):
    """Slot 1 writes every step; the seconds of the first failed FPLCRS, or None."""
    t0 = clock.t
    for i in range(int(round(seconds / step))):
        clock.t += step
        _slot1(database, 0.0001 * (clock.t - t0), fix_type)
        pl.thread._run_update_cycle()
        if database.get_raw_item("FPLCRS").fail:
            return clock.t - t0
    return None


def test_a_feeds_one_fix_type_then_silence_leaves_guidance_up(database, tmp_path, monkeypatch, select):
    pl, clock = _flying(database, tmp_path, monkeypatch)
    # The feed: GPS_FIX_TYPE and the position, straight onto the bus.
    database.write("GPS_FIX_TYPE", 3)
    database.write("LAT", 0.0)
    database.write("LONG", 0.0)
    # It stops. Long after, X-Plane starts and the select takes slot 1.
    clock.t += 3 * 3600.0
    assert database.read("GPS_FIX_TYPE")[2]  # old
    assert _fly(pl, database, clock, 1.0) is None
    assert database.read("POSUSED")[0] == 1

    assert _fly(pl, database, clock, 30.0) is None
    assert not database.get_raw_item("GPS_FIX_TYPE").written


def test_a_receiver_whose_fix_type_goes_silent_still_fails_guidance(database, tmp_path, monkeypatch, select):
    # AER-4217's rule, through the select: slot 1 reports a 3-D fix, then its
    # fix type stops while its position keeps coming (mavlink's two streams).
    pl, clock = _flying(database, tmp_path, monkeypatch)
    assert _fly(pl, database, clock, 3.0, fix_type=3) is None
    assert database.read("POSUSED")[0] == 1

    flagged = _fly(pl, database, clock, 30.0)

    tol_s = database.get_raw_item("GPS_FIX_TYPE").tol / 1000.0
    assert flagged is not None
    assert flagged <= tol_s + 0.2 + 1e-6


def test_a_feed_after_a_real_receiver_still_fails_guidance(database, tmp_path, monkeypatch, select):
    # Only a value no slot wrote goes back to unwritten. A fix type the
    # select copied from a receiver and then lost still reads as lost.
    pl, clock = _flying(database, tmp_path, monkeypatch)
    assert _fly(pl, database, clock, 3.0, fix_type=3) is None
    database.write("GPS_FIX_TYPE", 3)  # a stray write on top

    assert _fly(pl, database, clock, 30.0) is not None
