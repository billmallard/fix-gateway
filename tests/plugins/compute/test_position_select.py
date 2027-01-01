"""The shipped position select (SRC5a, fix-gateway#313; roadmap 9.1, "Source
selection for position").

Runs the real compute plugin on the real shipped compute.yaml against the
real shipped database. Each position source writes its own slot, GPS1 to GPS3;
the select copies one whole slot into LAT, LONG, TALT, GS, TRACK and the
GPS_* qualifiers, and POSUSED says which.
"""

import logging

import pytest

from fixgw import cfg
from fixgw.position import GROUP, slot_key
import fixgw.plugins.compute as compute

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"

# A fix per slot, far enough apart that a key copied from the wrong slot shows.
FIX = {
    1: {"LAT": 30.1, "LONG": -97.1, "TALT": 1100.0, "GS": 101.0, "TRACK": 11.0,
        "GPS_FIX_TYPE": 3, "GPS_ACCURACY_HORIZ": 10.0},
    2: {"LAT": 30.2, "LONG": -97.2, "TALT": 1200.0, "GS": 102.0, "TRACK": 22.0,
        "GPS_FIX_TYPE": 3},
    3: {"LAT": 30.3, "LONG": -97.3, "TALT": 1300.0, "GS": 103.0, "TRACK": 33.0},
}


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(compute, "_now", lambda: now[0])
    return now


@pytest.fixture
def db(database, clock):
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = compute.Plugin("compute", cc["compute"], meta)
    pl.start()  # run() adds every callback before start() returns
    yield database
    pl.shutdown()


def fly(db, n, **change):
    """Slot n writes its fix, with `change` on top (None leaves a key out)."""
    for key, value in dict(FIX[n], **change).items():
        if value is not None:
            db.write(slot_key(n, key), value)


def canonical(db):
    return {key: db.read(key)[0] for key in FIX[1]}


def flags(db, key):
    return dict(zip(("old", "bad", "fail"), db.read(key)[2:5]))


def test_the_group_is_the_select_and_one_slot_per_key():
    with open(COMPUTE_YAML) as f:
        fns = cfg.from_yaml(f.read())["compute"]["functions"]
    sel = [f for f in fns if f.get("group") and f["output"] == "POSUSED"]
    assert len(sel) == 1 and sel[0]["inputs"] == ["POSSRC"]
    assert list(sel[0]["group"]) == list(GROUP)
    for key in GROUP:
        assert sel[0]["group"][key] == [slot_key(n, key) for n in (1, 2, 3)]
    # No other function writes a group key.
    outs = [f["output"] for f in fns if f is not sel[0]]
    assert not set(GROUP) & {o for out in outs for o in ([out] if isinstance(out, str) else out)}


def test_automatic_takes_the_first_healthy_slot_and_moves_the_whole_group(db):
    fly(db, 2)
    assert db.read("POSUSED")[0] == 2
    fly(db, 1)                       # better, but not yet settled
    assert db.read("POSUSED")[0] == 2
    assert canonical(db) == pytest.approx(FIX[2] | {"GPS_ACCURACY_HORIZ": 0.0})


def test_a_pinned_slot_wins_and_every_key_comes_from_it(db):
    fly(db, 1)
    fly(db, 3)
    db.write("POSSRC", 3)
    assert db.read("POSUSED")[0] == 3
    got = canonical(db)
    for key in ("LAT", "LONG", "TALT", "GS", "TRACK"):
        assert got[key] == pytest.approx(FIX[3][key]), key
    # Slot 3 has no fix type or accuracy: they fail, never slot 1's values.
    assert flags(db, "GPS_FIX_TYPE")["fail"] and flags(db, "GPS_ACCURACY_HORIZ")["fail"]
    db.write("POSSRC", 1)
    assert db.read("POSUSED")[0] == 1
    assert canonical(db) == pytest.approx(FIX[1])
    assert not flags(db, "GPS_FIX_TYPE")["fail"]


def test_the_pilot_choice_holds_an_unhealthy_slot(db):
    fly(db, 1)
    fly(db, 2, GPS_FIX_TYPE=1)       # no fix
    db.write("POSSRC", 2)
    assert db.read("POSUSED")[0] == 2
    assert db.read("LAT")[0] == pytest.approx(FIX[2]["LAT"])
    assert db.read("GPS_FIX_TYPE")[0] == 1


def test_automatic_leaves_an_unhealthy_slot_at_once(db, clock):
    fly(db, 1)
    fly(db, 2)
    assert db.read("POSUSED")[0] == 1
    db.write("GPS1FIX_TYPE", 1)      # slot 1 loses its fix
    assert db.read("POSUSED")[0] == 2
    for key in ("LAT", "LONG", "TALT", "GS", "TRACK", "GPS_FIX_TYPE"):
        assert db.read(key)[0] == pytest.approx(FIX[2][key]), key
    # Slot 2 never wrote an accuracy, so slot 1's is not left on the bus.
    assert flags(db, "GPS_ACCURACY_HORIZ")["fail"]


def test_a_bad_position_is_unhealthy(db):
    fly(db, 1)
    fly(db, 2)
    db.get_raw_item("GPS1LAT").bad = True
    assert db.read("POSUSED")[0] == 2


def test_automatic_returns_to_a_better_slot_only_after_it_settles(db, clock):
    fly(db, 1)
    fly(db, 2)
    db.write("GPS1FIX_TYPE", 1)
    assert db.read("POSUSED")[0] == 2
    db.write("GPS1FIX_TYPE", 3)      # back, at t = 1000
    clock[0] += 9.9
    fly(db, 1)
    fly(db, 2)
    assert db.read("POSUSED")[0] == 2
    db.write("GPS1FIX_TYPE", 1)      # a flicker restarts the settle time
    db.write("GPS1FIX_TYPE", 3)
    clock[0] += 9.9
    fly(db, 1)
    assert db.read("POSUSED")[0] == 2
    clock[0] += 0.2
    fly(db, 1)
    assert db.read("POSUSED")[0] == 1
    assert canonical(db) == pytest.approx(FIX[1])


def test_with_no_healthy_slot_the_slot_in_use_holds_with_its_flags(db):
    fly(db, 1)
    assert db.read("POSUSED")[0] == 1
    db.write("GPS1FIX_TYPE", 1)
    db.get_raw_item("GPS1LAT").bad = True
    assert db.read("POSUSED")[0] == 1
    assert db.read("GPS_FIX_TYPE")[0] == 1
    assert flags(db, "LAT")["bad"]


def test_nothing_is_copied_before_a_slot_is_healthy(db):
    db.write("GPS1FIX_TYPE", 1)
    assert db.read("POSUSED")[0] == 0
    for key in GROUP:
        assert not db.get_raw_item(key).written, key


def test_a_slot_without_a_fix_type_is_judged_by_its_position(db):
    fly(db, 3)                       # slot 3 writes no fix type
    assert db.read("POSUSED")[0] == 3


def test_a_key_the_slot_never_wrote_stays_unwritten_if_it_never_was(db):
    # gdl90_out substitutes TALT for a GPS_ELLIPSOID_ALT never written.
    fly(db, 1)
    assert db.read("POSUSED")[0] == 1
    assert not db.get_raw_item("GPS_ELLIPSOID_ALT").written
    # Nor when the slot key expires, unwritten, while the slot is in use: the
    # database calls back for that too (FIXLATCH1).
    db.get_raw_item("GPS1ELLIPSOID_ALT").expire()
    db.get_raw_item("GPS1FIX_TYPE").expire()
    assert not db.get_raw_item("GPS_ELLIPSOID_ALT").written
    assert db.read("GPS_FIX_TYPE")[2]  # a written slot key's expiry is copied


def test_a_key_only_another_client_wrote_goes_back_to_unwritten(db):
    # FIXLATCH1 (fix-gateway#714): a test feed on the bench wrote
    # GPS_FIX_TYPE 3 straight onto the bus and stopped. Hours later X-Plane
    # filled slot 1, which has no fix type. The select failed the feed's
    # value, and the flight plan read a receiver that went silent.
    db.write("GPS_FIX_TYPE", 3)
    fly(db, 3)                       # slot 3 writes no fix type
    assert db.read("POSUSED")[0] == 3
    item = db.get_raw_item("GPS_FIX_TYPE")
    assert not item.written
    assert flags(db, "GPS_FIX_TYPE") == {"old": True, "bad": False, "fail": False}
    # A slot that does write it is copied as before.
    fly(db, 1)
    db.write("POSSRC", 1)
    assert db.read("GPS_FIX_TYPE")[0] == 3 and item.written
    assert flags(db, "GPS_FIX_TYPE") == {"old": False, "bad": False, "fail": False}


def test_a_never_written_selector_is_automatic(db):
    assert not db.get_raw_item("POSSRC").written
    fly(db, 2)
    assert db.read("POSUSED")[0] == 2


def test_a_database_without_the_slots_is_a_start_up_error(database, caplog, monkeypatch):
    real = compute.missing_keys

    def without_slots(parent, keys):
        return [k for k in keys if k.startswith("GPS1")] + real(parent, keys)

    monkeypatch.setattr(compute, "missing_keys", without_slots)
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = compute.Plugin("compute", cc["compute"], meta)
    with caplog.at_level(logging.ERROR):
        pl.start()
    try:
        errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
        assert any("select POSUSED off" in e and "GPS1LAT" in e and "position.yaml" in e
                   for e in errors), errors
        # The other functions still run.
        database.write("GPSSRC", 0)
        database.write("FPLCRS", 123.0)
        assert database.read("GPSCRS")[0] == pytest.approx(123.0)
        database.write("GPS1LAT", 30.0)
        assert not database.get_raw_item("LAT").written
    finally:
        pl.shutdown()


@pytest.mark.parametrize("auto, msg", [
    ({"priority": [1, 1]}, "priority"),
    ({"priority": [4]}, "priority"),
    ({"healthy": ["ALT"]}, "not in the group"),
    ({"hysteresis": 3}, "auto takes only"),
])
def test_the_group_select_refuses_a_bad_auto(auto, msg):
    with pytest.raises(ValueError, match=msg):
        compute.selectFunction(["POSSRC"], "POSUSED", False,
                               group={"LAT": ["A", "B", "C"]}, auto=auto)


def test_the_group_select_refuses_ragged_slots():
    with pytest.raises(ValueError, match="one key per slot"):
        compute.selectFunction(["POSSRC"], "POSUSED", False,
                               group={"LAT": ["A", "B", "C"], "LONG": ["D", "E"]})
