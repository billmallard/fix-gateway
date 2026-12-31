"""FPLTHREAD1: one lock around the engine.

A route commit (FPLSEQ, on the editor's netfix thread) and a guidance cycle
(the 1 Hz loop, or a LAT/LONG writer's thread) both drive the engine. Before
FPLTHREAD1 only the commit held the plugin's lock: a cycle landing inside
load_route, after the new route was swapped in and before the active leg was
moved onto it, flew the wrong slot or raised. The database logs a raising
callback and drops it, so FPLLDSEQ was never written for a commit the engine
then flew.
"""

import logging
import sys
import threading
import time

import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.flightplan.engine as engine

from .test_plugin import make_config, write_route

# The active leg is C -> D in both routes; it sits in slot 4 of the long one
# and slot 2 of the short one, so every commit moves it.
LONG = [engine.Waypoint(n, 0.0, float(i)) for i, n in enumerate("ABCDE")]
SHORT = LONG[2:]
COMMIT_SECONDS = 2.0


class _Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []

    def emit(self, record):
        self.records.append(record.getMessage())


def test_a_route_commit_and_a_guidance_cycle_on_two_threads_never_interleave(database, tmp_path):
    pl = flightplan.Plugin("flightplan", make_config(tmp_path), {})
    pl.thread._restore()  # no state file: persistence opens, as in flight
    database.write("GPS_FIX_TYPE", 3)
    database.write("GS", 120.0)
    database.write("MAGVAR", 0.0)
    database.write("LAT", 0.0)
    database.write("LONG", 2.5)
    write_route(database, LONG, seq=1)
    database.write("FPLCMD", "1 ACT 4")
    assert pl.thread.engine.route[pl.thread.engine.act_leg - 1].id == "D"

    errors = _Errors()
    logging.getLogger("database").addHandler(errors)
    cycle_errors = []
    bad_commits = []
    done = threading.Event()

    def cycles():
        while not done.is_set():
            try:
                pl.thread._run_update_cycle()
            except Exception as e:  # the 1 Hz loop has no handler either
                cycle_errors.append(repr(e))

    def commits():
        seq = 1
        deadline = time.monotonic() + COMMIT_SECONDS
        while time.monotonic() < deadline:
            seq += 1
            route = SHORT if seq % 2 == 0 else LONG
            write_route(database, route, seq=seq)
            e = pl.thread.engine
            loaded = e.seq == seq
            moved = database.read("FPLLDSEQ")[0] == seq
            flying = e.mode == "LEG" and 0 < e.act_leg <= e.count and e.route[e.act_leg - 1].id == "D"
            # Every route here is valid, so each commit is fully loaded: the
            # route, FPLLDSEQ and the active leg on its new slot. Never a
            # partial load, and never a commit dropped by a raise.
            if not (loaded and moved and flying):
                bad_commits.append((seq, loaded, moved, e.mode, e.act_leg, e.count))
        return seq

    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        cycler = threading.Thread(target=cycles)
        cycler.start()
        try:
            last = commits()
        finally:
            done.set()
            cycler.join(10.0)
    finally:
        sys.setswitchinterval(old_interval)
        logging.getLogger("database").removeHandler(errors)

    assert not cycler.is_alive()
    assert last > 3
    found = (len(errors.records), len(cycle_errors), len(bad_commits))
    assert found == (0, 0, 0), (
        f"{last - 1} commits: {found[0]} callback errors {errors.records[:3]}, "
        f"{found[1]} cycle errors {cycle_errors[:3]}, {found[2]} partial commits {bad_commits[:3]}"
    )
