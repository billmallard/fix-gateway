"""The shipped XPDRSPECIAL wiring, end to end (XPDR1, AER-8407).

Runs the real compute plugin on the real shipped compute.yaml against the
real shipped database: XPDRSPECIAL = xpdr_special(XPDRCODE), 0 none, 1 7500,
2 7600-7677, 3 7700-7776, 4 7777 (AIM 4-1-20.e), with XPDRCODE's flags, so a
stale code is annunciated as neither an emergency nor none.
"""

import pytest

from fixgw import cfg

COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"


@pytest.fixture
def plugin(database):
    import fixgw.plugins.compute

    with open(COMPUTE_YAML) as f:
        cc, meta = cfg.from_yaml(f.read(), metadata=True)
    pl = fixgw.plugins.compute.Plugin("compute", cc["compute"], meta)
    pl.start()  # run() adds every callback before start() returns
    yield database
    pl.shutdown()


def _code(db, value, old=False, bad=False, fail=False):
    db.get_raw_item("XPDRCODE").set(value, old=old, bad=bad, fail=fail,
                                    secfail=False)


def _special(db):
    """(value, old, bad, fail) as the bus reads XPDRSPECIAL."""
    r = db.read("XPDRSPECIAL")
    return (r[0], r[2], r[3], r[4])


def test_xpdrspecial_has_one_writer_the_shipped_xpdr_special():
    with open(COMPUTE_YAML) as f:
        funcs = cfg.from_yaml(f.read())["compute"]["functions"]
    assert [f for f in funcs if f["output"] == "XPDRSPECIAL"] == [{
        "function": "xpdr_special",
        "inputs": ["XPDRCODE"],
        "output": "XPDRSPECIAL",
        "require_leader": False,
    }]


def test_each_code_names_its_series(plugin):
    db = plugin
    for code, want in ((1200, 0), (7500, 1), (7600, 2), (7677, 2),
                       (7700, 3), (7776, 3), (7777, 4),
                       # the neighbours stay none
                       (7477, 0), (7501, 0), (7577, 0), (0, 0)):
        _code(db, code)
        assert _special(db) == (want, False, False, False), code


def test_a_stale_code_is_annunciated_as_neither(plugin):
    db = plugin
    _code(db, 7700)
    assert _special(db) == (3, False, False, False)
    _code(db, 7700, old=True)
    assert _special(db)[1] is True       # old: the heads show the stale look
    _code(db, 1200, old=True)
    assert _special(db)[1] is True       # nor "no emergency" from a stale code
    _code(db, 1200)
    assert _special(db) == (0, False, False, False)


def test_a_failed_code_fails_xpdrspecial(plugin):
    db = plugin
    _code(db, 7700, fail=True)
    assert _special(db) == (0, False, False, True)
    _code(db, 7700)
    assert _special(db) == (3, False, False, False)


def test_a_code_that_outlives_its_tol_turns_xpdrspecial_old(plugin):
    db = plugin
    _code(db, 7600)
    assert _special(db) == (2, False, False, False)
    item = db.get_raw_item("XPDRCODE")
    item.timestamp -= 3.0  # 3 s ago, past its 2 s tol
    db.update()  # the expiry fires XPDRCODE's callbacks
    assert _special(db)[1] is True
