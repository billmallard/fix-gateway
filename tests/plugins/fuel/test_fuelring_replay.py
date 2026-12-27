# FUELRING2 (AER-8913, fix-gateway#680): the fuel plugin on the shipped
# database, replaying the FUELRING1 spike's X-Plane run 2 (pyEfis
# docs/fuel_range_rings.md section 1.3; session e5d1276a0355, X-Plane 12
# SR22, a 115 KIAS climb to 8,500 ft, cruise, and a 500 fpm descent; 72 nm,
# 7.5 gal burned).  The recording is data/fuelring1_run2_fuel.jsonl.gz,
# copied byte for byte from pyEfis dev (data/README.md).
#
# Each second the test writes what the bus would carry: FUELF1 and TACH1,
# GS, TAS, VS, TRACK, and the flight plan engine's FPLDESTDIS and FPLDESTETE
# (the distance along the route the hook flew, and that distance at this
# instant's GS, as the engine computes it).  The error is FUELDEST minus the
# fuel X-Plane had aboard at the destination: negative reads low, positive
# reads high, the unsafe direction.
#
# On dev (FUELDEST = FUELREM - FUELFT * FPLDESTETE / 3600) the one-minute
# point reads 6.3 gal low and this test fails; with the settled basis the
# figure stays within -1.6 to +0.0 gal for the whole flight.
import gzip
import json
import math
import os

import pytest

from tests.plugins.fuel.test_plugin import Clock, command, flags, make

DATA = os.path.join(os.path.dirname(__file__), "data", "fuelring1_run2_fuel.jsonl.gz")
KG_PER_GAL = 6.0 * 0.45359237      # avgas at 6.0 lb/gal, X-Plane's fuel load
SKIP_S = 28.8                      # the air start: to the hook's CLIMB line
HYP = (37.21943255, -120.40021836)
DEST = (36.96344135, -120.20460410)
HYP_DEST_NM = 18.0
# The spike's plan numbers for run 2: its own measured cruise.
PLAN = {"cruise_ff_gph": 16.7, "cruise_tas_kt": 159.0}


def nm_between(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 2 * 3440.065 * math.asin(math.sqrt(h))


def recording():
    """The spike tool's load_xplane (pyEfis tools/fuelring_replay.py), with
    the track and RPM kept: rows from the climb to the closest approach to
    the destination, distance to go along the route via HYP."""
    rows = []
    with gzip.open(DATA, "rt") as fh:
        for line in fh:
            r = json.loads(line)
            if "fuel_kg" not in r or r.get("paused", 0) > 0.5:
                continue
            p = (r["lat"], r["lon"])
            dist = nm_between(p, HYP) + HYP_DEST_NM if p[0] > HYP[0] else nm_between(p, DEST)
            rows.append({"t": r["t"], "vs": r["vs_fpm"], "gs": r["gs_ms"] * 1.943844,
                         "tas": r["tas_ms"] * 1.943844, "trk": r["trk"] % 360.0,
                         "rpm": r["rpm"], "ff": r["ff_kgs"] * 3600.0 / KG_PER_GAL,
                         "fob": r["fuel_kg"] / KG_PER_GAL, "dist": dist,
                         "past": p[0] <= HYP[0]})
    t0 = rows[0]["t"] + SKIP_S
    rows = [r for r in rows if r["t"] >= t0]
    arrival = min((i for i, r in enumerate(rows) if r["past"]), key=lambda i: rows[i]["dist"])
    rows = rows[:arrival + 1]
    for r in rows:
        r["t"] -= t0
        r["dist"] = max(0.0, r["dist"] - rows[-1]["dist"])
    return rows


def each_second(rows):
    """The latest row at each whole second: what a 1 s tick sees."""
    i = 0
    for s in range(int(rows[-1]["t"]) + 1):
        while i + 1 < len(rows) and rows[i + 1]["t"] <= s:
            i += 1
        yield s, rows[i]


@pytest.fixture
def flown(database, tmp_path):
    rows = recording()
    truth = rows[-1]["fob"]
    clock = Clock()
    p = make(tmp_path, clock, **PLAN)
    p.start()
    try:
        database.write("FPLSTATE", 1)
        database.write("FPLPHASE", "ENR")
        assert command(database, "1 SET %.3f" % rows[0]["fob"])[0] == 1
        out = []
        for s, r in each_second(rows):
            clock.t = 1000.0 + s
            database.write("FUELF1", r["ff"])
            database.write("TACH1", r["rpm"])
            database.write("GS", r["gs"])
            database.write("TAS", r["tas"])
            database.write("VS", r["vs"])
            database.write("TRACK", r["trk"])
            database.write("FPLDESTDIS", r["dist"])
            database.write("FPLDESTETE", int(r["dist"] / max(1.0, r["gs"]) * 3600.0))
            p.tick()
            v = database.read("FUELDEST")
            out.append({"t": s, "err": v[0] - truth, "fail": v[4],
                        "est": database.read("FUELEST")[0] if "FUELEST" in database.listkeys() else None})
        yield out
    finally:
        p.shutdown()


def test_the_one_minute_point_is_not_the_climbs_fuel_per_mile(flown):
    """Spike section 1.3, run 2: as shipped, 6.3 gal low at one minute."""
    at60 = flown[60]
    assert not at60["fail"]
    assert at60["err"] == pytest.approx(-0.4, abs=0.3), at60


def test_fuel_over_the_destination_stays_within_the_spikes_band(flown):
    errs = [f["err"] for f in flown if not f["fail"]]
    assert len(errs) == len(flown), "FUELDEST failed somewhere in the flight"
    lo, hi = min(errs), max(errs)
    # -1.6 to +0.0 gal (section 1.3), with 0.05 gal for the integrator: the
    # replay tool used X-Plane's own fuel on board, this test FUELREM.
    assert lo >= -1.65 and hi <= 0.05, (lo, hi)


def test_planned_then_settled(flown, database):
    states = [f["est"] for f in flown]
    assert states[0] == 0x04                       # PLANNED from the start
    first = states.index(0x01)                     # SETTLED after the climb
    assert 0x08 not in states and all(s in (0x01, 0x02) for s in states[first:])
    assert not flags(database, "FUELEST")["fail"]
