"""RAIM3 (AER-8027) in the synthetic tier: a whole flight with a recorded
almanac and a scripted outage.

The demo5 profile, flown through the real ``flightplan`` plugin
(plugin_replay): KSBA RW07 climb-out, V27, then the KSMX RNAV (GPS) RWY 30
through the MAP into the missed approach. The clock is set so the flight
leaves at 2026-11-28T15:00Z, inside the recorded NAVCEN pack's almanac
(tests/fixtures/raim/gnss/). The scripted outage is a NANU window that takes
every satellite out for 5 minutes around the moment the generated flight
actually crosses CIMSO, the FAF.

The prediction at activation is made from the planned ETA, 51 minutes ahead
along a route the generator then flies with a climb-out and turns, so this
also shows how far that ETA is from the crossing it predicts. Bench note:
X-Plane has no satellites, so this tier is where RAIM3 is exercised in
flight (brief 3.3.2, "Sim").
"""

import calendar
import json
from pathlib import Path

import pytest

from fixgw.plugins.flightplan import raim_predict as rp
from fixgw.plugins.flightplan.engine import APR_ACTIVE, APR_ARMED
from fixgw.sim import generator
from fixgw.sim.profile import load_profile

from . import plugin_replay

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "src/fixgw/sim/profiles/demo5-ksba-v27-ksmx-rnav30-missed.yaml"
PACK = ROOT / "tests/fixtures/raim/gnss/gnss_navcen-20261127.json"
T0 = calendar.timegm((2026, 11, 28, 15, 0, 0))


@pytest.fixture(scope="module")
def run():
    return generator.generate(load_profile(str(PROFILE)))


def _faf_crossing_s(run):
    """Stream time the reference navigator passes CIMSO (to ANIBY)."""
    prev = None
    for t, row in run.rows:
        wpt = row.get("REFWPT", prev)
        if prev == "CIMSO" and wpt == "ANIBY":
            return t
        prev = wpt
    raise AssertionError("the flight never passed CIMSO")


def _scripted_pack(tmp_path, start, stop):
    doc = json.loads(PACK.read_text())
    for prn in range(1, 33):
        doc["nanu"]["outages"].append({"nanu": 2026900 + prn, "prn": prn, "ref": None, "svn": 0,
                                       "type": "FCSTMX", "start": _iso(start), "stop": _iso(stop)})
    path = tmp_path / "gnss.json"
    path.write_text(json.dumps(doc))
    return path


def _iso(t):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _fly(run, tmp_path, outage=None):
    path = _scripted_pack(tmp_path, *outage) if outage else PACK
    return plugin_replay.replay(run.rows, t0=T0, config={"raim": {"pack": str(path)}})


def _first(rows, pred):
    return next(((t, row) for t, row in rows if pred(row)), (None, None))


def test_the_whole_flight_with_no_outage_predicts_available(run, tmp_path):
    rows = _fly(run, tmp_path)
    t, row = _first(rows, lambda r: r["FPLCMDACK"] == 1)
    assert row["RAIMAUTO"] == rp.RAIM_AVAILABLE
    assert all(r["RAIMAUTO"] in (rp.RAIM_NONE, rp.RAIM_AVAILABLE) for _t, r in rows)


def test_an_outage_at_the_faf_is_predicted_and_the_approach_still_flies(run, tmp_path):
    faf_s = _faf_crossing_s(run)
    crossing = T0 + faf_s
    rows = _fly(run, tmp_path, (crossing - 150, crossing + 150))

    # Predicted at activation, 51 minutes out, with the advisory.
    t_act, row = _first(rows, lambda r: r["FPLCMDACK"] == 1)
    assert t_act < 1.0
    assert row["RAIMAUTO"] == rp.RAIM_UNAVAILABLE
    assert row["FPLMSG"] == rp.MSG_FAF

    # Predicted again when the approach arms, and the advisory repeated.
    t_arm, row = _first(rows, lambda r: r["FPLAPR"] == APR_ARMED)
    assert t_arm is not None and t_arm < faf_s
    assert row["RAIMAUTO"] == rp.RAIM_UNAVAILABLE
    assert row["FPLMSG"] == rp.MSG_FAF

    # Annunciate, never restrict: the approach goes active at the FAF and
    # flies LNAV with the live gate satisfied, as it does with no prediction.
    t_active, row = _first(rows, lambda r: r["FPLAPR"] == APR_ACTIVE)
    assert t_active is not None and t_active < faf_s
    assert row["FPLPHASE"] == "LNAV" and row["FPLINTEG"] is True


def test_the_planned_faf_eta_against_the_flown_crossing(run, tmp_path):
    # The ETA the activation prediction centres its FAF window on, against
    # the generated flight's own crossing: the window is +-15 min, so the
    # prediction covers the crossing only while the ETA is closer than that.
    from fixgw.plugins.flightplan.engine import Engine
    from . import engine_replay

    t, row = run.rows[0]
    wps, segs = engine_replay._route(row)
    e = Engine()
    e.load_route(wps, row["FPLNAME"], int(row["FPLSEQ"]), segs)
    e.handle_command("1 ACT 3", (row["LAT"], row["LONG"], True, 70.0))
    plan = rp.build_plan(e, (row["LAT"], row["LONG"]))
    faf = rp.etas(plan, T0, row["GS"], rp.Settings())[plan.faf]
    error_s = faf - (T0 + _faf_crossing_s(run))
    print(f"planned FAF ETA error: {error_s:+.0f} s at GS {row['GS']:.0f} kt")
    assert abs(error_s) < 5 * 60
