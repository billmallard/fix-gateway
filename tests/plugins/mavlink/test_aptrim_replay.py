"""AP TRIM on the 2026-12-25 flight (APTRIM1, AER-8979; fix-gateway#718;
doc/flight_guidance.md section 9.9).

The X-Plane SR22 on ArduPlane SITL flew a loop when the autopilot let go:
it had held 53% of its elevator travel nose down for 27 minutes against a
trim near full nose up. This replays that flight's elevator output through
the path the bus takes, ArduPlane's PWM to ``ILPEFF``
(``mavlink.inner_loop.elevator_effort``) to the guidance computer's verdict
(``guidance.trim.Trim``), and shows the caution would have been up, saying
which way to trim, long before the release.

The rows are ``data/aptrim_sr22_20261225.csv`` under tests/plugins/guidance,
from the dataflash log on the Beelink:

    ~/pyefis-venv/bin/python3 doc/evidence/aer-8979-aptrim/extract_replay.py \
        ~/sitlbench/run/logs/00000005.BIN

with pymavlink's ``recv_match(type=["RCOU", "ATT", "MODE", "BARO", "ARSP"])``,
one row a second (0.2 s from 1870 s to 1882 s), the last of each message
type at the row's time. Here because ``elevator_effort`` needs pymavlink,
which nothing under tests/plugins/guidance may import (section 3.5).
"""

import csv
import os

from fixgw.plugins.guidance import trim
from fixgw.plugins.mavlink.inner_loop import elevator_effort

DATA = os.path.join(os.path.dirname(__file__), "..", "guidance", "data",
                    "aptrim_sr22_20261225.csv")
GUIDED = "15"
SERVO2 = (1100, 1500, 1900, False)      # MIN, TRIM, MAX, REVERSED, as logged
RELEASE_S = 1777.0                      # MANUAL at the pause (the log's MODE)


def rows():
    with open(DATA) as f:
        return list(csv.DictReader(line for line in f if not line.startswith("#")))


def replay():
    """[(t, engaged, effort, verdict)] for each row."""
    m = trim.Trim()
    out = []
    for r in rows():
        t, engaged = float(r["t"]), r["mode"] == GUIDED
        effort = elevator_effort(int(r["elevator_us"]), *SERVO2)
        out.append((t, engaged, effort, m.update(effort, float(r["roll_deg"]), engaged, t)))
    return out


def test_the_flight_is_what_the_issue_says():
    # The premise, read off the rows: cruise at about -53%, the release in
    # the pause, and the nose 27 deg up within a second of the unpause.
    cruise = [e for t, eng, e, _v in replay() if eng and 300 <= t <= 1700]
    assert -56.0 < sum(cruise) / len(cruise) < -50.0
    pitch = {float(r["t"]): float(r["pitch_deg"]) for r in rows()}
    after = [p for t, p in pitch.items() if 1874.7 <= t <= 1875.8]
    assert max(after) > 27.0
    assert max(p for t, p in pitch.items() if 1874.7 <= t <= 1879.0) > 76.0


def test_ap_trim_says_trim_nose_down_within_a_minute_of_the_engage():
    out = replay()
    engaged_at = next(t for t, eng, _e, _v in out if eng)
    raised_at = next(t for t, _eng, _e, v in out if v != trim.NONE)
    assert next(v for t, _eng, _e, v in out if t == raised_at) == trim.NOSE_DOWN
    assert raised_at - engaged_at < 60.0, (engaged_at, raised_at)
    # So it was up for more than 25 minutes before the release.
    assert RELEASE_S - raised_at > 25 * 60


def test_ap_trim_stays_up_to_the_release_and_goes_with_the_autopilot():
    out = replay()
    raised_at = next(t for t, _eng, _e, v in out if v != trim.NONE)
    held = [v for t, eng, _e, v in out if eng and raised_at <= t < RELEASE_S]
    assert set(held) == {trim.NOSE_DOWN}, "never cleared or reversed in 27 minutes"
    after = [v for t, eng, _e, v in out if not eng and t >= RELEASE_S]
    assert set(after) == {trim.NONE}, "nothing to say with the autopilot off"


def test_the_half_second_reengage_after_the_unpause_raises_nothing():
    # Engaged 0.5 s, the effort swinging as the nose rose: no steady effort.
    out = [(t, v) for t, eng, _e, v in replay() if 1874.0 <= t <= 1875.0]
    assert out and all(v == trim.NONE for _t, v in out)
