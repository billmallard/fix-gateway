"""The shipped ADF1 bearing wiring, end to end (ADF1, AER-6955).

Runs the real compute plugin on the real shipped compute.yaml against the real
shipped database: ADF1BRG = wrap360(HEAD + ADF1RB) with the flags of both
inputs, and ADF1BRG as source 4 of the BRG1/BRG2 selects (roadmap 9.1's ADF
block).
"""

import pytest

from fixgw import cfg

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"


def _functions():
    with open(COMPUTE_YAML) as f:
        return cfg.from_yaml(f.read())["compute"]["functions"]


@pytest.fixture
def plugin(database):
    import fixgw.plugins.compute

    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = fixgw.plugins.compute.Plugin("compute", cc["compute"], meta)
    pl.start()  # run() adds every callback before start() returns
    yield database
    pl.shutdown()


def _set(db, key, value, old=False, bad=False, fail=False):
    db.get_raw_item(key).set(value, old=old, bad=bad, fail=fail, secfail=False)


def _flags(db, key):
    """(value, old, bad, fail) as the bus reads them."""
    r = db.read(key)
    return (round(r[0], 3), r[2], r[3], r[4])


def test_adf_keys_are_the_ratified_block(database):
    spans = {
        "ADF1FREQ": (190.0, 1799.5, "kHz"),
        "ADF1RB": (0.0, 359.9, "deg"),
        "ADF1MODE": (0, 3, None),
        "ADF1BRG": (0.0, 359.9, "deg"),
        "BRG1SRC": (0.0, 4.0, None),
        "BRG2SRC": (0.0, 4.0, None),
    }
    for key, (lo, hi, units) in spans.items():
        item = database.get_raw_item(key)
        assert (item.min, item.max) == (lo, hi), key
        if units:
            assert item.units == units, key
    assert database.get_raw_item("ADF1MODE").dtype is int
    with pytest.raises(KeyError):
        database.get_raw_item("ADF1IDENT")       # frozen decision (c): no ident key


def test_adf1brg_has_one_writer_and_brg_selects_carry_it_at_4():
    funcs = _functions()
    writers = [f for f in funcs if f["output"] == "ADF1BRG"]
    assert writers == [{
        "function": "wrap360",
        "inputs": ["HEAD", "ADF1RB"],
        "output": "ADF1BRG",
        "require_leader": False,
    }]
    # A two-output function (wind_triangle) names a list; no BRG is one.
    by_output = {f["output"]: f["inputs"] for f in funcs if isinstance(f["output"], str)}
    for n in (1, 2):
        inputs = by_output[f"BRG{n}"]
        assert inputs[0] == f"BRG{n}SRC"
        # Source index = position after the selector: 0 VOR1, 1 VOR2, 2 GPS,
        # 3 GPS2 (reserved: GPSBRG, as the clamp gave it), 4 ADF1.
        assert inputs[1:] == ["VOR1BRG", "VOR2BRG", "GPSBRG", "GPSBRG", "ADF1BRG"]


def test_adf1brg_wraps_at_360(plugin):
    db = plugin
    for head, rb, want in ((350.0, 20.0, 10.0), (90.0, 270.0, 0.0),
                           (10.0, 30.0, 40.0), (359.0, 0.5, 359.5),
                           (180.0, 359.0, 179.0)):
        _set(db, "HEAD", head)
        _set(db, "ADF1RB", rb)
        assert _flags(db, "ADF1BRG") == (want, False, False, False), (head, rb)


def test_adf1brg_inherits_the_flags_of_both_inputs(plugin):
    db = plugin
    _set(db, "HEAD", 100.0)
    _set(db, "ADF1RB", 45.0)
    assert _flags(db, "ADF1BRG") == (145.0, False, False, False)
    _set(db, "ADF1RB", 45.0, bad=True)              # no station heard
    assert _flags(db, "ADF1BRG") == (145.0, False, True, False)
    _set(db, "ADF1RB", 45.0)
    _set(db, "HEAD", 100.0, bad=True)               # heading bad
    assert _flags(db, "ADF1BRG") == (145.0, False, True, False)
    _set(db, "HEAD", 100.0, fail=True)              # heading failed
    assert _flags(db, "ADF1BRG") == (0.0, False, False, True)
    _set(db, "HEAD", 100.0)
    _set(db, "ADF1RB", 45.0, old=True)              # receiver went quiet
    assert _flags(db, "ADF1BRG") == (145.0, True, False, False)
    _set(db, "ADF1RB", 45.0)
    assert _flags(db, "ADF1BRG") == (145.0, False, False, False)


def test_ant_or_off_fails_the_pointer(plugin):
    """The receiver writes ADF1RB failed in ANT and OFF (the X-Plane adapter's
    tests prove that side); the computed bearing and the pointer fail with it."""
    db = plugin
    _set(db, "HEAD", 100.0)
    _set(db, "ADF1RB", 45.0)
    db.write("BRG2SRC", 4)
    assert _flags(db, "BRG2") == (145.0, False, False, False)
    _set(db, "ADF1RB", 0.0, fail=True)
    assert _flags(db, "ADF1BRG")[3] is True
    assert _flags(db, "BRG2")[3] is True
    _set(db, "ADF1RB", 45.0)
    assert _flags(db, "BRG2") == (145.0, False, False, False)


def test_brgsrc_4_routes_adf1brg_and_the_others_are_unchanged(plugin):
    db = plugin
    _set(db, "VOR1BRG", 10.0)
    _set(db, "VOR2BRG", 20.0)
    _set(db, "GPSBRGT", 30.0)
    _set(db, "MAGVAR", 0.0)                         # GPSBRG = 30
    _set(db, "HEAD", 200.0)
    _set(db, "ADF1RB", 300.0)                       # ADF1BRG = 140
    for n in (1, 2):
        for src, want in ((0, 10.0), (1, 20.0), (2, 30.0), (3, 30.0), (4, 140.0)):
            db.write(f"BRG{n}SRC", src)
            assert _flags(db, f"BRG{n}") == (want, False, False, False), (n, src)
        db.write(f"BRG{n}SRC", 4)
        _set(db, "HEAD", 210.0)                     # the pointer follows heading
        assert _flags(db, f"BRG{n}")[0] == 150.0
        _set(db, "HEAD", 200.0)
