"""ROLLIN1 (AER-8980, fix-gateway#719): a 90 deg HDG turn and NAV through the
fly-by turns of tests/plugins/guidance/test_nav.py's route, on the stand-in
inner loop given ArduPlane's GUIDED heading law (0.87 deg of bank per degree
of error, clamped to the limit) and the SR22's roll under SITL (30 deg/s).

The same file runs on dev and on the branch: it names nothing the branch
added, and sets the branch's rates only as plain attributes and config, which
dev ignores. Run from the repository root:

    PYTHONPATH=.:src python3 doc/evidence/aer-8980-rollin1/standin_turns.py OUT.csv [ENGINE_RATE [TAS ...]]

ENGINE_RATE (default 5) is the flight plan engine's roll_rate_dps: 0 starts
the turns at the arc, as on dev. TAS, kt, one NAV flight each (default 130).
Writes one row per 0.1 s: case, tas, t, bank, ILROLL, XTRACK, act_leg, APLAT.
"""

import csv
import importlib
import sys
import time

import fixgw.database as fixdb
from fixgw import quorum
from tests.plugins.flightplan.routes import load  # noqa: F401  (NavFlight's)
from tests.plugins.guidance.test_guidance import Flight
from tests.plugins.guidance.test_nav import NavFlight, route_two_turns
from tests.standin_inner_loop import StandIn


class Brisk(StandIn):
    ROLL_RATE = 30.0
    BANK_GAIN = 0.87


def fresh_db():
    importlib.reload(fixdb)
    importlib.reload(quorum)
    quorum.nodeid = 1
    quorum.vote_key = "QVOTE1"
    fixdb.init("src/fixgw/config/database.yaml")
    for _ in range(300):        # the fixture's wait for the whole database
        try:
            if fixdb.get_raw_item("ZZLOADER") is not None:
                break
        except Exception:
            pass
        time.sleep(0.1)
    return fixdb


def hdg_case(rows):
    f = Flight(fresh_db(), heading=0.0, tas=130.0, standin=Brisk)
    f.set("HEADBUG", 0.0)
    f.engage()
    f.press("HDG")
    f.step(3.0)
    f.set("HEADBUG", 90.0)
    for i in range(600):
        f.step()
        rows.append(("hdg90", 130, round(i * 0.1, 1), round(f.il.bank, 2), f.r("ILROLL"),
                     "", "", f.r("APLAT")))
    f.gc.close()        # each claims its keys; the next case claims them again
    f.il.close()


def nav_case(rows, engine_rate, tas):
    """Through all three turns: 90 deg left, 60 deg right, 90 deg right."""
    f = NavFlight(fresh_db(), route_two_turns(), standin=Brisk, tas=tas)
    f.engine.roll_rate_dps = engine_rate
    f.engage()
    f.nav()
    for i in range(int(36.0 * 3600.0 / tas / 0.1)):
        f.step()
        rows.append(("nav", tas, round(i * 0.1, 1), round(f.il.bank, 2), f.r("ILROLL"),
                     round(f.xtk(), 4), f.leg(), f.r("APLAT")))
        if f.leg() >= 5:
            break
    f.gc.close()
    f.il.close()


def main():
    out = sys.argv[1]
    engine_rate = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
    speeds = [float(v) for v in sys.argv[3:]] or [130.0]
    rows = []
    hdg_case(rows)
    for tas in speeds:
        nav_case(rows, engine_rate, tas)
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(("case", "tas", "t", "bank", "ILROLL", "XTRACK", "act_leg", "APLAT"))
        w.writerows(rows)


if __name__ == "__main__":
    main()
