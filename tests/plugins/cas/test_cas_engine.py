"""CAS slice 2: engine limits (fix-gateway#468; brief section 8, FHA CAS-2,
CAS-3, CAS-5).

Each annunciated engine alarm point raises a warning in the window. Nothing
is raised at a warn point (Bill, 2026-12-23, brief decision 3), except the
fuel cautions opted in by FUELMM3 (test_cas_fuel_low.py). The limit,
its deadband and its bypasses are annunciate's; CAS reads its flag only on a
valid value.

These tests run the real annunciate plugin on the shipped annunciate.yaml,
database and init_data/default.ini, beside the cas plugin on the shipped
cas.yaml, with cas stepped by hand.

Coverage:
  - The generated entries: every cylinder and every tank, exact id, text
    and level (CAS-5)
  - annunciate.yaml and cas.yaml name the same engine keys, and every
    shipped alarm point is annunciated (CAS-2)
  - Each alarm point raises its line past the limit, on its own
  - A value dithered across each limit inside the deadband makes exactly
    one onset and no clear; dithered short of it, none (CAS-3)
  - A source that sends its own annunciate bit (CAN-FIX) does not flap
    the line, in either plugin start order
  - A failed value raises nothing, and clears a line it had raised
  - A cold start, engine stopped on the ground, raises no engine line;
    nor do minutes of cold idle after the start; a cylinder still cold
    raises its line on the take-off roll
  - Expansion: cylinder counts follow c, two engines carry ENGINE n
"""

import time

import pytest
import yaml

from fixgw import cfg
from fixgw.plugins import annunciate, cas

ANNUNCIATE_YAML = "src/fixgw/config/connections/annunciate.yaml"
CAS_YAML = "src/fixgw/config/connections/cas.yaml"
DEFAULT_INI = "src/fixgw/config/init_data/default.ini"

WARNING = cas.LEVELS["warning"]
# A line goes this long after its flag clears (cas.ANNUNCIATE_CLEAR).
HOLD = cas.ANNUNCIATE_CLEAR

# The shipped catalogue's engine lines, as a pilot reads them, with c: 6
# and t: 3 (database/variables.yaml).
EXPECTED = dict(
    [("OILP1", "OIL PRESS"), ("OILT1", "OIL TEMP"), ("TACH1", "RPM")]
    + [("CHT1{}".format(n), "CHT {}".format(n)) for n in range(1, 7)]
    + [("EGT1{}".format(n), "EGT {}".format(n)) for n in range(1, 7)]
    + [("FUELP1", "FUEL PRESS")]
    + [("FUELQ{}".format(n), "FUEL QTY {}".format(n)) for n in range(1, 4)]
    + [("FUELQT", "FUEL QTY TOTAL"), ("VOLT", "VOLTS"), ("CURRNT", "AMPS")]
)

# Annunciated keys that are not engine limits, and why.
NOT_ENGINE = {
    "OAT": "an air temperature, no shipped limit",
    "ALTSEL": "the altitude deviation item",
}
# Shipped alarm points with no line of their own, and why.
NOT_ANNUNCIATED = {
    "CHTMAX1": "the hottest cylinder: CHT n already names it",
}

# default.ini sets no electrical limits; these stand in for an install's.
ELECTRICAL = {"VOLT.lowAlarm": 11.0, "VOLT.highAlarm": 15.0,
              "CURRNT.highAlarm": 40.0}

# A running engine in cruise, every value inside its limits.
NORMAL = dict(
    [("TACH1", 2400), ("OILP1", 60.0), ("OILT1", 90.0), ("FUELP1", 40.0),
     ("FUELQT", 30.0), ("VOLT", 14.0), ("CURRNT", 10.0)]
    + [("CHT1{}".format(n), 150.0) for n in range(1, 7)]
    + [("EGT1{}".format(n), 500.0) for n in range(1, 7)]
    + [("FUELQ{}".format(n), 10.0) for n in range(1, 4)]
)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def _yaml(path):
    with open(path) as f:
        return cfg.from_yaml(f.read(), metadata=True)


@pytest.fixture
def gateway(database):
    """annunciate and cas, both on their shipped config, after the server's
    ini load. Returns (database, cas plugin, annunciate plugin)."""
    database.load_init_file(DEFAULT_INI)
    for key, value in ELECTRICAL.items():
        database.write(key, value)
    conf, meta = _yaml(ANNUNCIATE_YAML)
    ann = annunciate.Plugin("annunciate", conf["annunciate"], meta)
    ann.run()
    conf, meta = _yaml(CAS_YAML)
    p = cas.Plugin("cas", conf["cas"], meta)
    p.clock = Clock()
    p.setup()
    yield database, p, ann
    p.stop()
    ann.stop()


def step(p, dt=0.1):
    p.clock.t += dt
    p.step(now=p.clock.t)


def lines(database):
    out = {}
    for k in cas.SLOT_KEYS:
        s = database.read(k)[0]
        if s:
            level, _ack, ident, text, detail = s.split("|")
            out[ident] = (int(level), text, detail)
    return out


def engine_lines(database):
    return {i: v for i, v in lines(database).items() if i in EXPECTED}


def cruise(database, p):
    # Airspeed first: an engine "started" while IAS reads 0 would start the
    # CHT and EGT warm-up, which holds their low alarms.
    database.write("IAS", 120.0)
    for key, value in NORMAL.items():
        database.write(key, value)
    step(p)
    assert engine_lines(database) == {}


def limits():
    """(key, side, limit) for every alarm point the shipped database sets,
    the electrical stand-ins included."""
    from fixgw import database
    out = []
    for key in EXPECTED:
        item = database.get_raw_item(key)
        for side in ("lowAlarm", "highAlarm"):
            v = item.get_aux_value(side) if side in item.aux else None
            if v is not None:
                out.append((key, side, v))
    return out


def deadband(ann_items, key):
    return next(i.deadband for i in ann_items if i.key == key)


# -- the catalogue (CAS-5, CAS-2) --------------------------------------------

def test_every_engine_entry_has_its_exact_text_and_level(gateway):
    _db, p, _ann = gateway
    assert p.refused == []
    got = {m.entry.id: (m.entry.level, m.entry.text, m.entry.detail,
                        m.entry.condition.kind, m.entry.condition.key)
           for m in p.messages if m.entry.id in EXPECTED}
    assert got == {i: (WARNING, text, "", "annunciate", i)
                   for i, text in EXPECTED.items()}


def test_annunciate_and_cas_name_the_same_engine_keys(database):
    """An annunciated key with no entry is a missing alert (CAS-2); an
    entry for a key annunciate does not check never shows."""
    conf, _meta = _yaml(ANNUNCIATE_YAML)
    annunciated = set()
    for item in conf["annunciate"]["items"]:
        if "deviation_from" not in item:
            annunciated.update(database.expand_key(item["key"]))
    entries = []
    with open(CAS_YAML) as f:
        defs = yaml.safe_load(f)["cas"]["entries"]
    for defn in defs:
        entries.extend(cas.expand_entry(defn))
    watched = {d["when"]["annunciate"] for d in entries
               if "annunciate" in d["when"]}
    watched.discard("MAGMODEL")  # compute's magvar sets it, not annunciate
    assert annunciated - set(NOT_ENGINE) == watched == set(EXPECTED)


def test_every_shipped_alarm_point_is_annunciated(database):
    alarmed = set()
    with open(DEFAULT_INI) as f:
        ini = f.readlines()
    for line in ini:
        name = line.split("=")[0].strip()
        if "Alarm" in name and not name.startswith("#"):
            alarmed.update(k.split(".")[0] for k in database.expand_key(name))
    assert alarmed - set(NOT_ANNUNCIATED) <= set(EXPECTED)
    assert alarmed & set(NOT_ANNUNCIATED) == set(NOT_ANNUNCIATED)


# -- each limit, driven -------------------------------------------------------

def test_each_alarm_point_raises_its_own_line_and_clears(gateway):
    database, p, _ann = gateway
    cruise(database, p)
    checked = []
    for key, side, limit in limits():
        past = limit - 1 if side == "lowAlarm" else limit + 1
        database.write(key, past)
        step(p)
        assert engine_lines(database) == {key: (WARNING, EXPECTED[key], "")}, \
            (key, side)
        database.write(key, NORMAL[key])
        step(p)
        assert key in lines(database), (key, side, "held")
        step(p, HOLD + 0.1)
        assert engine_lines(database) == {}, (key, side)
        checked.append(key)
    # every entry was driven at least once
    assert set(checked) == set(EXPECTED)


def test_no_line_at_a_warn_point(gateway):
    """Alarm only: an excursion into the warn band colours the gauge and
    raises nothing (brief decision 3)."""
    database, p, _ann = gateway
    cruise(database, p)
    for key in EXPECTED:
        item = database.get_raw_item(key)
        for side in ("lowWarn", "highWarn"):
            warn = item.get_aux_value(side) if side in item.aux else None
            if warn is None:
                continue
            database.write(key, warn - 0.5 if side == "lowWarn" else warn + 0.5)
            step(p)
            assert engine_lines(database) == {}, (key, side)
            database.write(key, NORMAL[key])
            step(p)


def test_dither_across_each_limit_makes_one_onset_and_no_clear(gateway):
    """A value wandering across a limit by less than annunciate's deadband
    raises the line once and holds it (CAS-3): 20 swings, one transition.
    Leaving the band clears it once. Wandering just short of the limit
    raises nothing. Each sample is held past cas's clear hold, so a flag
    that cleared between swings would show here: the deadband, not the
    hold, keeps the line up."""
    database, p, ann = gateway
    ann_items = ann.items
    cruise(database, p)
    for key, side, limit in limits():
        d = deadband(ann_items, key)
        assert d > 0, key
        sign = -1 if side == "lowAlarm" else 1
        transitions = 0
        shown = False

        def sample(value):
            nonlocal transitions, shown
            database.write(key, value)
            step(p)
            step(p, HOLD + 0.1)  # outlast the clear hold
            now = key in lines(database)
            transitions += now != shown
            shown = now

        # Short of the limit, within the deadband: never past it.
        for n in range(20):
            sample(limit - sign * (d / 2 if n % 2 else d / 4))
        assert transitions == 0, (key, side, "short of the limit")
        # Across it, inside the deadband.
        for n in range(20):
            sample(limit + sign * (d / 2) * (1 if n % 2 == 0 else -1))
        assert (transitions, shown) == (1, True), (key, side, "across")
        sample(NORMAL[key])
        assert (transitions, shown) == (2, False), (key, side, "cleared")


@pytest.mark.parametrize("cas_first", [False, True])
def test_a_source_that_sends_the_annunciate_bit_does_not_flap_the_line(
        database, cas_first):
    """A CAN-FIX frame carries the device's annunciate bit, clear, so each
    write clears the flag until annunciate's callback sets it again. With
    cas's callback ahead of annunciate's it saw every frame as a clear and a
    new onset: CASSEQ climbed at the frame rate and an acknowledge never
    held. Both start orders, ten frames past the limit."""
    database.load_init_file(DEFAULT_INI)
    conf, meta = _yaml(CAS_YAML)
    p = cas.Plugin("cas", conf["cas"], meta)
    p.clock = Clock()
    aconf, ameta = _yaml(ANNUNCIATE_YAML)
    ann = annunciate.Plugin("annunciate", aconf["annunciate"], ameta)
    if cas_first:
        p.setup()
        ann.run()
    else:
        ann.run()
        p.setup()
    try:
        cruise(database, p)
        item = database.get_raw_item("OILP1")
        seqs = []
        for n in range(10):
            item.value = (5.0, False, False, False)  # value, annunc, bad, fail
            step(p)
            seqs.append(database.read("CASSEQ")[0])
            if n == 1:
                database.write("CASACK", seqs[-1])
        assert len(set(seqs[2:])) == 1  # one change: the acknowledge
        assert [(m.entry.id, m.acked) for m in p.messages
                if m.entry.id in EXPECTED and m.active] == [("OILP1", True)]
    finally:
        p.stop()
        ann.stop()


# -- failed values ------------------------------------------------------------

def test_a_failed_value_past_a_limit_raises_nothing(gateway):
    """A failed sensor is published as 0, below every low limit; old and bad
    likewise mean the number is not a reading (brief 5.1 change 2)."""
    database, p, _ann = gateway
    cruise(database, p)
    for key, side, limit in limits():
        past = limit - 1 if side == "lowAlarm" else limit + 1
        for flag in ("fail", "bad", "old"):
            item = database.get_raw_item(key)
            item.set(past, **{"old": False, "bad": False, "fail": False,
                              flag: True})
            step(p)
            assert key not in lines(database), (key, side, flag)
            database.write(key, NORMAL[key])
            item.set(NORMAL[key], old=False, bad=False, fail=False)
            step(p)


def test_a_sensor_failing_while_alarmed_clears_the_line(gateway):
    database, p, _ann = gateway
    cruise(database, p)
    database.write("OILP1", 5.0)
    step(p)
    assert "OILP1" in lines(database)
    database.get_raw_item("OILP1").fail = True
    step(p)
    step(p, HOLD + 0.1)
    assert "OILP1" not in lines(database)


# -- cold start ---------------------------------------------------------------

def test_cold_start_raises_no_engine_line(gateway, monkeypatch):
    """Power on with the engine stopped on the ground, everything cold;
    then an engine start and five minutes of cold idle and taxi. No engine
    line at any point: each cylinder's low alarm waits until it is warm
    (Bill, 2026-12-23). Under the fixed 30 s warm-up every cylinder below
    its low alarm raised a warning here."""
    database, p, _ann = gateway
    # The old rule's timer read the monotonic clock: move it on with cas's.
    now = [time.monotonic()]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    cold = dict(NORMAL, TACH1=0, OILP1=0.0, OILT1=10.0, FUELP1=0.0,
                VOLT=12.4, CURRNT=0.0)
    cold.update({k: 15.0 for k in NORMAL if k[:3] in ("CHT", "EGT")})
    for _ in range(3):
        database.write("IAS", 0.0)
        for key, value in cold.items():
            database.write(key, value)
        step(p, 1.0)
        assert engine_lines(database) == {}
    # Engine start on the ground: oil pressure comes up, cylinders cold.
    database.write("TACH1", 1000)
    database.write("OILP1", 50.0)
    for t in range(300):
        now[0] += 1.0
        database.write("TACH1", 1000)
        for key in cold:
            if key[:3] in ("CHT", "EGT"):
                database.write(key, 15.0 + t * 0.2)  # 75 degC at 300 s
        step(p, 1.0)
        assert engine_lines(database) == {}, t


def test_a_cylinder_still_cold_alarms_on_the_take_off_roll(gateway):
    """A cylinder that never warms, a dead one, is held only until IAS
    reaches IAS.Vgnd: its line comes up at the start of the take-off roll.
    The others, warm, raise nothing."""
    database, p, _ann = gateway
    database.write("IAS", 0.0)
    database.write("TACH1", 0)
    for key in NORMAL:
        if key[:3] in ("CHT", "EGT"):
            database.write(key, 15.0)
    database.write("TACH1", 1000)
    for key in NORMAL:
        if key[:3] in ("CHT", "EGT") and key not in ("CHT13", "EGT13"):
            database.write(key, NORMAL[key])
    step(p)
    assert engine_lines(database) == {}
    database.write("IAS", 45.0)  # IAS.Vgnd is 40
    database.write("CHT13", 15.0)
    database.write("EGT13", 15.0)
    step(p)
    assert engine_lines(database) == {"CHT13": (WARNING, "CHT 3", ""),
                                      "EGT13": (WARNING, "EGT 3", "")}


def test_unfitted_tank_and_unwritten_total_raise_nothing(gateway):
    """Tank 3 and the total are defined but no source writes them: no line,
    since an unwritten tank is never annunciated and an unwritten key goes
    old (both read 0, below the low alarm)."""
    database, p, _ann = gateway
    database.write("IAS", 120.0)
    for key, value in NORMAL.items():
        if key not in ("FUELQ3", "FUELQT"):
            database.write(key, value)
    for item in ("FUELQ3", "FUELQT"):
        raw = database.get_raw_item(item)
        raw.timestamp -= 10  # past its tol, as at boot plus 10 s
    database.update()  # the server's expiry pass
    step(p)
    assert engine_lines(database) == {}


# -- expansion ----------------------------------------------------------------

def test_cylinder_entries_follow_the_cylinder_count(database, monkeypatch):
    monkeypatch.setitem(database.variables, "c", 4)
    defn = {"id": "CHTec", "level": "warning", "text": "CHT %c",
            "when": {"annunciate": "CHTec"}}
    assert [(d["id"], d["text"], d["when"]["annunciate"])
            for d in cas.expand_entry(defn)] == [
        ("CHT1{}".format(n), "CHT {}".format(n), "CHT1{}".format(n))
        for n in range(1, 5)]


def test_two_engines_are_told_apart(database, monkeypatch):
    monkeypatch.setitem(database.variables, "e", 2)
    monkeypatch.setitem(database.variables, "c", 2)
    defn = {"id": "CHTec", "level": "warning", "text": "CHT %c",
            "when": {"annunciate": "CHTec"}}
    assert [(d["id"], d["text"], d["detail"])
            for d in cas.expand_entry(defn)] == [
        ("CHT11", "CHT 1", "ENGINE 1"), ("CHT12", "CHT 2", "ENGINE 1"),
        ("CHT21", "CHT 1", "ENGINE 2"), ("CHT22", "CHT 2", "ENGINE 2")]
    named = dict(defn, text="E%e CHT %c")
    assert [d["text"] for d in cas.expand_entry(named)] == [
        "E1 CHT 1", "E1 CHT 2", "E2 CHT 1", "E2 CHT 2"]
    assert all("detail" not in d for d in cas.expand_entry(named))


def test_an_entry_without_a_variable_is_unchanged(database):
    defn = {"id": "OILP1", "level": "warning", "text": "OIL PRESS",
            "when": {"annunciate": "OILP1"}}
    assert cas.expand_entry(defn) == [defn]


def test_a_value_entry_expands_its_key_only(database, monkeypatch):
    monkeypatch.setitem(database.variables, "t", 2)
    defn = {"id": "FQt", "level": "caution", "text": "TANK %t",
            "when": {"value": "FUELQt < 2"}}
    assert [d["when"]["value"] for d in cas.expand_entry(defn)] == [
        "FUELQ1 < 2", "FUELQ2 < 2"]
