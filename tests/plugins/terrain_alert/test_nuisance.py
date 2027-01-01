# TERR4 (fix-gateway#885): the nuisance replay.  The TAWS2 record's
# circuits, circling, late level-offs and published approaches (its section
# 4: 90 of its 128 cases, over the real GLO-30 terrain they cross, from
# fixtures/nuisance.npz), flown through the engine the plugin runs.  Every
# case is normal, safe flying, so every alert is a nuisance or a true alert
# on a path no pilot would fly (the record names which).  The replay must
# hold the record's counts case by case, with the exact vertical speed and
# with noise on vertical speed and track (Safety and Compliance R5), and
# count how alerts end (R4).
import pytest

from tests.plugins.terrain_alert import replay as R
from tests.plugins.terrain_alert.test_tables import REAL, TRIPLE

#: The record's alerting cases among the 90 (its section 4): Johnson
#: Creek's circuits fly into the canyon walls; KSZP 4 right meets a ridge
#: on the crosswind; KEGE 25 right's climbing turn finds the hills on the
#: straight path; KBDL's approach 0.3 nm right and 50 ft under the MDA.
ALERTING = {
    "pattern KEGE 25 right": (1, 0),
    "pattern KSZP 04 right": (0, 1),
    "pattern 3U2 35 left": (0, 1),
    "pattern 3U2 35 right": (0, 1),
    "pattern 3U2 17 left": (0, 1),
    "pattern 3U2 17 right": (0, 1),
    "approach KBDL RNAV (GPS) RWY 15, LNAV MDA 1040 to MDA-50, FTE +0.3 nm": (1, 0),
}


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
        assert (r["cautions"], r["warnings"]) == (c.cautions, c.warnings), c.name
        assert (r["cautions"], r["warnings"]) == ALERTING.get(c.name, (0, 0)), c.name
    assert kinds == {"pattern": 36, "circling": 10, "level-off": 20, "approach": 24}
    assert R.summary([r for _, r in results]) == (2, 5, 7)


def test_the_replay_holds_the_records_counts(fixture):
    # The exact vertical speed and track, as the record flew them.
    results = run(fixture)
    check_counts(results)
    for c, r in results:
        assert r["ticks"] == c.ticks, c.name
        assert r["chatter"] == 0, c.name


def test_how_the_alerts_end(fixture):
    # R4: of the alerts that end, how many end by the aircraft entering the
    # near-runway ring against how many the geometry clears.  Every warning
    # that ends here ends in the ring: all are Johnson Creek's circuits
    # (flying in and out of the canyon's ring) and KSZP's crosswind.  The
    # two cautions end by the geometry.  No warning is withdrawn from an
    # aircraft below the field: the 50 ft floor (R2, test_tables' mesa).
    results = run(fixture)
    ended = {"caution": {"ring": 0, "geometry": 0}, "warning": {"ring": 0, "geometry": 0}}
    for c, r in results:
        for level in ended:
            for how in ended[level]:
                ended[level][how] += r["ended"][level][how]
        if r["ended"]["warning"]["ring"]:
            assert c.name.startswith(("pattern 3U2", "pattern KSZP")), c.name
    assert ended == {"caution": {"ring": 0, "geometry": 2}, "warning": {"ring": 39, "geometry": 0}}


def test_the_replay_holds_its_counts_with_noise_at_the_real_level(fixture):
    # R5: TALT at 1 Hz with noise, the plugin's vertical speed its slope;
    # the track at 1 Hz with noise; at the real sources' level
    # (test_tables.REAL says where it comes from).
    results = run(fixture, REAL)
    check_counts(results)
    assert sum(r["chatter"] for _, r in results) == 0


def test_at_three_times_the_noise_two_more_cautions_and_no_more_warnings(fixture):
    # R5, bounded: at three times the real noise the turn rate's noise
    # bends the path into terrain off the route twice more (a circuit at
    # KEGE, a level-off west of it), each a caution.  No new
    # warning, no chatter, and the record's alerting cases still alert.
    results = run(fixture, TRIPLE)
    extra = {c.name: (r["cautions"], r["warnings"]) for c, r in results
             if (r["cautions"], r["warnings"]) != ALERTING.get(c.name, (0, 0))}
    assert extra == {"pattern KEGE 07 left": (1, 0),
                     "level-off Colorado W of KEGE 2000 fpm 100 kt": (1, 0)}
    assert R.summary([r for _, r in results]) == (4, 5, 9)
    assert sum(r["chatter"] for _, r in results) == 0
