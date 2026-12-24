"""The shipped traffic select (TFCNET4, fix-gateway#659; roadmap 9.1,
"Source selection for position, then attitude and air data", decision (f)).

Runs the real compute plugin on the real shipped compute.yaml against the
real shipped database, fed by two real TrafficWriters on fake clocks: an
ADS-B receiver on traffic source slot 1 and internet traffic on slot 2. The
select copies one whole slot into the TFC block; TFCUSED says which slot,
and TFCSRC, copied with it, which kind of source.
"""

import logging
import threading
from types import SimpleNamespace

import pytest

from fixgw import cfg
from fixgw.plugins.stratux import traffic
from fixgw.plugins.stratux.traffic import FIELDS, TrafficWriter
import fixgw.plugins.compute as compute

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"
RECEIVER = 0xA00001, 0xA00002   # what the receiver hears
INTERNET = 0xB00001,            # what the internet has


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def now(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(compute, "_now", clock)
    return clock


def load_compute():
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    return compute.Plugin("compute", cc["compute"], meta)


@pytest.fixture
def db(database, now):
    pl = load_compute()
    pl.start()  # run() adds every callback before start() returns
    yield database
    pl.shutdown()


def target(address, lat):
    return SimpleNamespace(
        address=address, atype=0, lat=lat, lon=-97.0, pos_bad=False,
        alt=3000.0, alt_bad=False, gs=120.0, gs_bad=False, vs=0.0, vs_bad=False,
        trk=90.0, trk_bad=False, ttype=1, extrapolated=False, airborne=True,
        nic=8, nacp=9, cat=1, callsign="T%06X" % address, alert=0, emergency=0)


class Source:
    """One traffic source writing its slot on its own fake clock."""

    def __init__(self, db, slot, kind, addresses, timeout=3.0):
        self.clock = Clock()
        self.addresses = addresses
        self.writer = TrafficWriter(db.get_raw_item, logging.getLogger("t"), clock=self.clock,
                                    heartbeat_timeout=timeout, source=kind, slot=slot)

    def second(self, live=True, heard=True):
        """One second: a heartbeat if live, a report of each target if heard,
        then the writer's tick."""
        self.clock.t += 1.0
        if live:
            self.writer.heartbeat()
        if heard:
            for i, a in enumerate(self.addresses):
                self.writer.report(target(a, 30.0 + i / 100.0))
        self.writer.tick()


def receiver(db):
    return Source(db, 1, traffic.SOURCE_RECEIVER, RECEIVER)


def internet(db):
    return Source(db, 2, traffic.SOURCE_INTERNET, INTERNET, timeout=7.0)


def drawn(db):
    """The identities the TFC block holds, as a display reads it: TGT not
    -1, not old, not failed."""
    out = set()
    for n in range(1, 33):
        v = db.read("TFC%dTGT" % n)
        if v[0] != -1 and not v[2] and not v[4]:
            out.add(int(v[0]) & 0xFFFFFF)
    return out


def test_the_select_covers_the_whole_block_from_both_slots(database):
    with open(COMPUTE_YAML) as f:
        fns = cfg.from_yaml(f.read())["compute"]["functions"]
    (sel,) = [f for f in fns if f.get("output") == "TFCUSED"]
    assert sel["inputs"] == ["TFCSEL"]
    group = compute._expand_group(sel["group"])
    block = ["TFC%d%s" % (n, f) for f in FIELDS + ("TGT",) for n in range(1, 33)]
    assert list(group) == block + ["TFCCOUNT", "TFCDROP", "TFCSRC"]
    for key, slots in group.items():
        assert slots == [traffic.slot_key(1, key), traffic.slot_key(2, key)], key
    assert compute._expand_empty(sel["empty"]) == {"TFC%dTGT" % n: -1 for n in range(1, 33)}
    assert sel["auto"] == {"priority": [1, 2], "healthy": ["TFCCOUNT"], "settle": 10.0}
    # No other function writes a block key.
    outs = [f["output"] for f in fns if f is not sel]
    outs = {o for out in outs for o in ([out] if isinstance(out, str) else out)}
    assert not outs & (set(group) | {"TFCUSED"})


def test_a_live_receiver_is_drawn_and_labelled(db):
    rx, net = receiver(db), internet(db)
    rx.second()
    net.second()
    assert db.read("TFCUSED")[0] == 1
    assert drawn(db) == set(RECEIVER)
    assert db.read("TFCSRC")[0] == traffic.SOURCE_RECEIVER
    assert db.read("TFCCOUNT")[0] == 2


def test_internet_alone_is_drawn(db):
    net = internet(db)
    net.second()
    assert db.read("TFCUSED")[0] == 2
    assert drawn(db) == set(INTERNET)
    assert db.read("TFCSRC")[0] == traffic.SOURCE_INTERNET


def test_a_receiver_that_goes_quiet_falls_back_to_the_internet(db):
    rx, net = receiver(db), internet(db)
    for _ in range(3):
        rx.second()
        net.second()
    assert db.read("TFCUSED")[0] == 1
    # No Heartbeat for more than 3 s: the receiver's slot fails.
    for _ in range(4):
        rx.second(live=False, heard=False)
        net.second()
    assert db.read("TFCUSED")[0] == 2
    assert db.read("TFCSRC")[0] == traffic.SOURCE_INTERNET
    # Never merged: none of the receiver's targets is left in the block.
    assert drawn(db) == set(INTERNET)
    held = {int(db.read("TFC%dTGT" % n)[0]) & 0xFFFFFF for n in range(1, 33)}
    assert not held & set(RECEIVER)
    assert not db.read("TFCCOUNT")[4] and db.read("TFCCOUNT")[0] == 1


def test_it_returns_to_the_receiver_once_it_has_stayed_live(db, now):
    rx, net = receiver(db), internet(db)
    rx.second()
    for _ in range(4):
        rx.second(live=False, heard=False)
        net.second()
    assert db.read("TFCUSED")[0] == 2
    # Back, but not settled: the internet stays drawn.
    for _ in range(9):
        now.t += 1.0
        rx.second()
        net.second()
        assert db.read("TFCUSED")[0] == 2
        assert db.read("TFCSRC")[0] == traffic.SOURCE_INTERNET
    now.t += 2.0   # live for 10 s since its first good second
    rx.second()
    assert db.read("TFCUSED")[0] == 1
    assert db.read("TFCSRC")[0] == traffic.SOURCE_RECEIVER
    assert drawn(db) == set(RECEIVER)


def test_a_receiver_that_stops_writing_goes_old_and_falls_back(db):
    # The receiver's plugin gone: nothing writes its slot, and its COUNT
    # ages past its 3 s tol on the database's own clock.
    rx, net = receiver(db), internet(db)
    rx.second()
    net.second()
    assert db.read("TFCUSED")[0] == 1
    stop = threading.Event()
    stop.wait(3.3)
    net.second()
    assert db.read("TFCUSED")[0] == 2
    assert drawn(db) == set(INTERNET)


def test_a_pinned_slot_holds_a_quiet_receiver(db):
    rx, net = receiver(db), internet(db)
    rx.second()
    db.write("TFCSEL", 1)
    for _ in range(4):
        rx.second(live=False, heard=False)
        net.second()
    assert db.read("TFCUSED")[0] == 1
    assert db.read("TFCCOUNT")[4]           # the receiver's failure shows
    assert drawn(db) == set()
    db.write("TFCSEL", 2)
    assert db.read("TFCUSED")[0] == 2 and drawn(db) == set(INTERNET)


def test_with_neither_live_the_slot_in_use_holds_with_its_flags(db):
    rx, net = receiver(db), internet(db)
    rx.second()
    net.second()
    # The receiver fails at 3 s, and the select moves to the internet; it
    # fails at 7 s, and with neither live the select holds it.
    for _ in range(8):
        rx.second(live=False, heard=False)
        net.second(live=False, heard=False)
    assert db.read("TFCUSED")[0] == 2
    assert db.read("TFCCOUNT")[4] and db.read("TFCSRC")[0] == traffic.SOURCE_INTERNET


def test_a_change_of_slot_empties_every_target_before_it_copies(db):
    rx, net = receiver(db), internet(db)
    rx.second()
    net.second()
    events = []
    keys = ["TFC%d%s" % (n, f) for n in range(1, 33) for f in FIELDS + ("TGT",)] + ["TFCSRC"]
    for k in keys:
        db.callback_add("rec", k, lambda key, v, u: events.append((key, v[0])), None)
    for _ in range(4):
        rx.second(live=False, heard=False)
    net.second()
    assert db.read("TFCUSED")[0] == 2
    first_field = next(i for i, (k, _) in enumerate(events) if not k.endswith(("TGT", "SRC")))
    emptied = {k for k, v in events[:first_field] if v == -1}
    assert emptied == {"TFC%dTGT" % n for n in range(1, 33)}
    # Then each target's fields before its commit key, up to TFCSRC, the
    # copy's last key.
    copy = events[first_field:events.index(("TFCSRC", traffic.SOURCE_INTERNET))]
    for n in range(1, 33):
        mine = [k for k, _ in copy if k.startswith("TFC%d" % n)
                and not k[len("TFC%d" % n)].isdigit()]
        assert mine[-1] == "TFC%dTGT" % n and set(mine[:-1]) <= {"TFC%d%s" % (n, f) for f in FIELDS}


def test_the_writer_empties_its_slot_at_start(database):
    for n in range(1, 33):
        database.write(traffic.slot_key(2, "TFC%dTGT" % n), 5)
    TrafficWriter(database.get_raw_item, logging.getLogger("t"), slot=2)
    assert all(database.read(traffic.slot_key(2, "TFC%dTGT" % n))[0] == -1 for n in range(1, 33))
    assert database.read("TFS1_1TGT")[0] == -1 and not database.get_raw_item("TFC1TGT").written


def test_a_database_without_the_slots_is_a_start_up_error(database, caplog, monkeypatch):
    real = compute.missing_keys

    def without_slots(parent, keys):
        return [k for k in keys if k.startswith("TFS")] + real(parent, keys)

    monkeypatch.setattr(compute, "missing_keys", without_slots)
    pl = load_compute()
    with caplog.at_level(logging.ERROR):
        pl.start()
    try:
        errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
        assert any("select TFCUSED off" in e and "TFS1_1ADDR" in e and "more" in e
                   and "traffic_slots.yaml" in e for e in errors), errors
        # The position select still runs.
        database.write("GPS1LAT", 30.0)
        database.write("GPS1LONG", -97.0)
        assert database.read("POSUSED")[0] == 1
    finally:
        pl.shutdown()


def test_a_group_row_that_expands_unevenly_is_refused():
    with pytest.raises(ValueError, match="one key per slot"):
        compute._expand_group({"TFCkTGT": ["TFS1_kTGT", "TFS2_TGT"]})


def test_empty_names_a_group_key():
    with pytest.raises(ValueError, match="not in the group"):
        compute.selectFunction(["S"], "U", False, group={"A": ["A1", "A2"]}, empty={"B": -1})
    with pytest.raises(ValueError, match="need a group"):
        compute.selectFunction(["S", "A1"], "U", False, empty={"A": -1})


def test_each_slot_is_a_copy_of_the_block_definition():
    # database/traffic_slots.yaml's header: a slot key has its TFC key's type,
    # range, units, initial and tol.
    import yaml
    with open("src/fixgw/config/database/traffic.yaml") as f:
        block = {i["key"]: i for i in yaml.safe_load(f)["items"]}
    with open("src/fixgw/config/database/traffic_slots.yaml") as f:
        slots = {i["key"]: i for i in yaml.safe_load(f)["items"]}
    block = {k: v for k, v in block.items() if k not in ("TFCSEL", "TFCUSED")}
    assert len(slots) == 2 * len(block)
    for n in (1, 2):
        for key, item in block.items():
            s = slots[traffic.slot_key(n, key)]
            for field in ("type", "min", "max", "units", "initial", "tol"):
                assert s.get(field) == item.get(field), (key, n, field)


def test_an_edited_compute_config_without_the_select_says_so_at_start(database, caplog):
    # An installation's compute.yaml edited before TFCNET4 is kept as it is,
    # with the new one beside it as compute.yaml.dist.  Its traffic sources
    # fill the slots and nothing copies them: compute says so at start.
    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    old = dict(cc["compute"], functions=[f for f in cc["compute"]["functions"]
                                         if f.get("output") != "TFCUSED"])
    pl = compute.Plugin("compute", old, meta)
    with caplog.at_level(logging.ERROR):
        pl.start()
    try:
        errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
        assert any("no traffic select" in e and "TFCUSED" in e and "compute.yaml.dist" in e
                   for e in errors), errors
        assert not any("no position select" in e for e in errors), errors
    finally:
        pl.shutdown()


def test_the_shipped_compute_config_has_every_required_select(database, caplog):
    pl = load_compute()
    with caplog.at_level(logging.ERROR):
        pl.start()
    try:
        assert not [r for r in caplog.records
                    if r.levelno == logging.ERROR and "select" in r.getMessage()]
    finally:
        pl.shutdown()
