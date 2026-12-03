# The demo tests' shared fixtures: the flights, each flown once, and the real
# database with the generator replaced by one of them.
#
# CIFAST3 (AER-7223): a loop of the shipped route is about 20,000 rows, and
# the demo writes each of them to the real database, so a test that flew two
# loops of it spent most of a minute in database.set. A test now flies the
# shortest flight that has what it checks:
#
# - ``db``: the first 180 s of profiles/demo-short.yaml, the KSMX RNAV 30
#   final from 1.5 nm before ANIBY. A route commit, the pilot's ACT, every
#   sensor and engine key, and a descent.
# - ``approach_db``: all of demo-short.yaml, about 700 s. The missed
#   approach's climb, with its CHT event, and the WINCH hold the traffic
#   orbits.
#
# The shipped route, about 67 minutes, is ``flown``: test_engine.py checks
# the engine model on every phase of it, without the database.
#
# Each test still gets a fresh database, built from database.yaml; only the
# parse of the YAML, a couple of seconds a test, is done once.

import copy
import dataclasses
import os

import pytest

import fixgw.database as database
import fixgw.plugins.demo as demo
from fixgw import cfg

SHORT_PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles", "demo-short.yaml")
SHORT_S = 180.0
DATABASE_YAML = "src/fixgw/config/database.yaml"
_parsed = {}


@pytest.fixture(scope="session")
def flown():
    pytest.importorskip("geographiclib")
    from fixgw.sim import generator

    return generator.generate(demo.Plugin._profile_path(demo.DEFAULT_PROFILE))


@pytest.fixture(scope="session")
def approach():
    pytest.importorskip("geographiclib")
    from fixgw.sim import generator

    return generator.generate(SHORT_PROFILE)


@pytest.fixture(scope="session")
def short(approach):
    return dataclasses.replace(approach, rows=[(t, row) for t, row in approach.rows if t <= SHORT_S])


def _db(run, monkeypatch):
    from fixgw.sim import generator

    if DATABASE_YAML not in _parsed:
        _parsed[DATABASE_YAML] = cfg.from_yaml(DATABASE_YAML)
    with monkeypatch.context() as m:
        m.setattr(cfg, "from_yaml", lambda f: copy.deepcopy(_parsed[f]))
        database.init(DATABASE_YAML)
    database._stop_update_thread()
    monkeypatch.setattr(generator, "generate", lambda *a, **k: run)


@pytest.fixture
def db(short, monkeypatch):
    _db(short, monkeypatch)
    yield
    database._stop_update_thread()


@pytest.fixture
def approach_db(approach, monkeypatch):
    _db(approach, monkeypatch)
    yield
    database._stop_update_thread()
