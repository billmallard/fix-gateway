# TERR4 (fix-gateway#885): the nuisance replay.  The TAWS2 record's
# circuits, circling, late level-offs and published approaches (its section
# 4: 90 of its 128 cases, over the real GLO-30 terrain they cross, from
# fixtures/nuisance.npz), flown through the engine the plugin runs.  Every
# case is normal, safe flying, so every alert is a nuisance or a true alert
# on a path no pilot would fly (the record names which).  The replay pins
# its counts case by case, with the exact vertical speed and with noise on
# vertical speed and track (Safety and Compliance R5), says why each
# differs from the record's (C1), and counts how alert events end (R4, C2).
import pytest

from tests.plugins.terrain_alert import replay as R
from tests.plugins.terrain_alert.test_tables import REAL, TRIPLE

#: The record's alerting cases among the 90 (its section 4), and what this
#: build gives for each.  Only KBDL's approach (0.3 nm right and 50 ft under
#: the MDA) still alerts.  The six circuits alerted in the record only
#: because the generated circuit sits at the 1,000 ft terminal height and
#: the spike read it as cruise there (no ring, 250 ft clearance) whenever
#: it was a hair above: the flicker Safety and Compliance's C1 found.  Here
#: a circuit that dips under 1,000 ft is in the landing or takeoff phase
#: until 1,100 ft, as the TSO's phase rule reads at that height: Johnson
#: Creek's four, which fly into the canyon walls, and KSZP 4 right's
#: crosswind fall inside the 1 nm ring (D6) and are silent; KEGE 25 right's
#: climbing crosswind takes the takeoff clearance and is clear.
RECORD = {
    "pattern KEGE 25 right": (1, 0),
    "pattern KSZP 04 right": (0, 1),
    "pattern 3U2 35 left": (0, 1),
    "pattern 3U2 35 right": (0, 1),
    "pattern 3U2 17 left": (0, 1),
    "pattern 3U2 17 right": (0, 1),
    "approach KBDL RNAV (GPS) RWY 15, LNAV MDA 1040 to MDA-50, FTE +0.3 nm": (1, 0),
}
ALERTING = {"approach KBDL RNAV (GPS) RWY 15, LNAV MDA 1040 to MDA-50, FTE +0.3 nm": (1, 0)}


@pytest.fixture(scope="module")
def fixture():
    return R.load()


def run(fixture, noise=None):
    terrain, cases = fixture
    return [(c, R.replay(c, terrain, noise=None if noise is None else R.noisy(i + 1, **noise)))
            for i, c in enumerate(cases)]


def check_counts(results):
    kinds = {}
    for c, r in results:
        kinds[c.kind] = kinds.get(c.kind, 0) + 1
        assert r["unknown"] == 0, c.name              # the fixture covers every search
        assert (c.cautions, c.warnings) == RECORD.get(c.name, (0, 0)), c.name
        assert (r["cautions"], r["warnings"]) == ALERTING.get(c.name, (0, 0)), c.name
    assert kinds == {"pattern": 36, "circling": 10, "level-off": 20, "approach": 24}
    assert R.summary([r for _, r in results]) == (1, 0, 1)


def test_the_replay_holds_its_counts(fixture):
    # The exact vertical speed and track, as the record flew them: every
    # case silent but KBDL's approach (RECORD says why the record's other
    # six differ), and no level lost and regained within 5 s, the ring's
    # drops included.
    results = run(fixture)
    check_counts(results)
    for c, r in results:
        assert r["ticks"] == c.ticks, c.name
        assert r["chatter"] == 0, c.name


def test_how_the_alerts_end(fixture):
    # R4, counted by event (C2): of the events that end, how many end by
    # the aircraft entering the near-runway ring against how many the
    # geometry clears.  The one caution ends by the geometry; no warning
    # event is left to end.  No warning is withdrawn from an aircraft below
    # the field: the 50 ft floor (R2, test_tables' mesa).
    results = run(fixture)
    ended = {"caution": {"ring": 0, "geometry": 0}, "warning": {"ring": 0, "geometry": 0}}
    for c, r in results:
        for level in ended:
            for how in ended[level]:
                ended[level][how] += r["ended"][level][how]
    assert ended == {"caution": {"ring": 0, "geometry": 1}, "warning": {"ring": 0, "geometry": 0}}


def test_the_replay_holds_its_counts_with_noise_at_the_real_level(fixture):
    # R5: TALT at 1 Hz with noise, the plugin's vertical speed its slope;
    # the track at 1 Hz with noise; at the real sources' level
    # (test_tables.REAL says where it comes from).
    results = run(fixture, REAL)
    check_counts(results)
    assert sum(r["chatter"] for _, r in results) == 0


def test_at_three_times_the_noise_one_more_caution_and_no_warning(fixture):
    # R5, bounded: at three times the real noise the turn rate's noise
    # bends the path into terrain off the route once more (a level-off west
    # of KEGE), a caution.  No warning, no chatter, and KBDL's approach
    # still alerts.
    results = run(fixture, TRIPLE)
    extra = {c.name: (r["cautions"], r["warnings"]) for c, r in results
             if (r["cautions"], r["warnings"]) != ALERTING.get(c.name, (0, 0))}
    assert extra == {"level-off Colorado W of KEGE 2000 fpm 100 kt": (1, 0)}
    assert R.summary([r for _, r in results]) == (2, 0, 2)
    assert sum(r["chatter"] for _, r in results) == 0
