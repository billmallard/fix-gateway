# Two lanes, each fed through its own aircraft protocol, one misleading
# (LRIG0, AER-7293).
#
# The lanes are the CERT13a pair from test_two_lanes.py: two real gateways
# from the shipped two-lane configs, quorum and canfix on a pty bus.  Each
# lane now has its own source, as in the aircraft: lane 1 the mavlink plugin
# (an ArduPilot flight controller), lane 2 the onspeed plugin with its
# attitude, airspeed and altitude outputs on (CERT13h).  fixgw.tools.lanesim
# plays both units from one synthetic truth, over ptys.
#
# Lane 2's roll drifts at a scripted rate with every validity it has set
# good.  Both lanes stay valid and the leader does not move: nothing in the
# gateway notices.  That is the case the comparator (CERT13c) must catch.

import time

import pytest

from fixgw.tools.lanesim.faults import FaultSet
from fixgw.tools.lanesim.lane import LaneEmulator
from fixgw.tools.lanesim.scenario import lane_connection
from fixgw.tools.lanesim.truth import SyntheticTruth
# pytestmark: Linux ptys only, as in test_two_lanes.py.
from tests.integration.test_two_lanes import (  # noqa: F401
    POLL,
    STARTUP_LIMIT,
    TWO_LANE_MAP,
    Hub,
    Lane,
    pytestmark,
)
from tests.waiting import wait_until

DRIFT = 0.5  # deg/s
OBSERVE = 12.0  # s of drift watched
# Per-sample tolerance: the two lanes are read one after the other through
# different plugin paths, while the gentle profile rolls at up to 1.6 deg/s.
TOL = 0.6


def connections(protocol, em):
    name, conn = lane_connection(protocol, em.port_path)
    return {name: conn}


@pytest.fixture
def rig(tmp_path):
    truth = SyntheticTruth("gentle")
    ems = [LaneEmulator("mavlink", truth), LaneEmulator("onspeed", truth)]
    hub = Hub(2)
    started = []
    clock = time.monotonic()
    for em in ems:
        em.start(clock)
    try:
        for n, (protocol, em) in enumerate(zip(("mavlink", "onspeed"), ems), 1):
            started.append(
                Lane(n, tmp_path, hub, TWO_LANE_MAP, connections=connections(protocol, em))
            )
        yield truth, clock, ems, started
    finally:
        for lane in started:
            lane.stop()
        for em in ems:
            em.close()
        hub.close()


def test_drifting_lane_diverges_by_the_scripted_amount_and_stays_valid(rig):
    truth, clock, (_em1, em2), (one, two) = rig

    def fresh(lane):
        _v, old, bad, fail = lane.fix.read("ROLL")
        return not (old or bad or fail)

    # The mavlink plugin waits 5 s after opening its port, then for a heartbeat.
    wait_until(lambda: fresh(one) and fresh(two), STARTUP_LIMIT, POLL,
               "both lanes' ROLL from their own sources")
    start = time.monotonic() - clock + 1.0
    em2.faults = FaultSet([{"type": "drift", "channel": "roll", "rate": DRIFT, "start": start}])

    rows = []
    end = time.monotonic() + 1.0 + OBSERVE
    while time.monotonic() < end:
        r1 = one.fix.read("ROLL")
        r2 = two.fix.read("ROLL")
        t = time.monotonic() - clock
        rows.append((t, float(r1[0]), float(r2[0]), r1[1:], r2[1:]))
        time.sleep(0.1)  # Behaviour under test: both lanes sampled at 10 Hz through the drift.

    flagged = [r for r in rows if any(r[3]) or any(r[4])]
    assert not flagged, f"{len(flagged)} of {len(rows)} samples old, bad or failed"
    assert one.leader() and not two.leader(), "the drift moved the lead"

    errors1, errors_diff = [], []
    for t, r1, r2, _f1, _f2 in rows:
        errors1.append(r1 - truth.sample(t)["roll"])
        if t > start + 0.5:
            errors_diff.append((r2 - r1) - DRIFT * (t - start))
    worst1 = max(abs(e) for e in errors1)
    worst = max(abs(e) for e in errors_diff)
    print(f"{len(rows)} samples; lane 1 vs truth worst {worst1:.2f} deg; "
          f"lane 2 - lane 1 vs scripted worst {worst:.2f} deg; "
          f"final divergence {rows[-1][2] - rows[-1][1]:.2f} deg")
    assert worst1 <= TOL, "lane 1 does not track truth"
    assert worst <= TOL, "the divergence is not the scripted drift"
    # The lanes end several degrees apart, both valid.
    assert rows[-1][2] - rows[-1][1] == pytest.approx(DRIFT * (rows[-1][0] - start), abs=TOL)
    assert DRIFT * (rows[-1][0] - start) > 5.0
