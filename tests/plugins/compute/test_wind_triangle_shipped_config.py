"""Every shipped wind_triangle feeds it a magnetic track (fix-gateway#423).

windTriangle subtracts the air vector, built from HEAD (magnetic), from the
ground vector built from its second input, so that input must be a magnetic
track too. A true TRACK there reads as a phantom wind of about
2 x TAS x sin(MAGVAR / 2) in calm air. This scans every config under
src/fixgw/config/ so the next config that wires the function is held to it,
then runs the one shipped wiring end to end against the real database.
"""

import pathlib

import pytest
import yaml

CONFIG_DIR = pathlib.Path("src/fixgw/config")
DEMO_WINDOWS = CONFIG_DIR / "examples" / "demo_windows.yaml"
# Ground-track keys in the magnetic frame (database/ahrs.yaml). TRACK is true.
MAGNETIC_TRACK_KEYS = {"TRACKM"}


def _wind_triangles(node):
    if isinstance(node, dict):
        if node.get("function") == "wind_triangle":
            yield node
        for v in node.values():
            yield from _wind_triangles(v)
    elif isinstance(node, list):
        for v in node:
            yield from _wind_triangles(v)


def _wirings():
    found = []
    for path in sorted(CONFIG_DIR.rglob("*.yaml")):
        for fn in _wind_triangles(yaml.safe_load(path.read_text())):
            found.append((path, fn))
    return found


def test_the_scan_sees_the_shipped_wiring():
    # Guards the guard: a scan that finds nothing would pass vacuously.
    assert DEMO_WINDOWS in [path for path, _ in _wirings()]


def test_every_wind_triangle_reads_a_magnetic_track(database):
    for path, fn in _wirings():
        gs, track, tas, head = fn["inputs"]
        assert track in MAGNETIC_TRACK_KEYS, (
            f"{path}: wind_triangle reads {track} as its track; HEAD is "
            f"magnetic, so the track must be one of {sorted(MAGNETIC_TRACK_KEYS)}")
        assert head == "HEAD", f"{path}: wind_triangle heading is {head}"
        assert "Magnetic" in database.get_raw_item(track).description


@pytest.fixture
def demo_windows_compute(database):
    import fixgw.plugins.compute

    functions = yaml.safe_load(DEMO_WINDOWS.read_text())["connections"]["compute"]["functions"]
    pl = fixgw.plugins.compute.Plugin("compute", {"functions": functions}, {})
    pl.start()  # run() adds every callback before start() returns
    yield database
    pl.shutdown()


def test_demo_windows_reads_calm_air_as_calm(demo_windows_compute):
    # The wiring makes its own TRACKM from TRACK and MAGVAR, so a true track
    # of 100 with 10 deg of variation closes against HEAD 090 magnetic.
    db = demo_windows_compute
    db.write("MAGVAR", -10.0)
    db.write("TRACK", 100.0)
    db.write("GS", 120.0)
    db.write("TAS", 120.0)
    db.write("HEAD", 90.0)
    assert db.read("TRACKM")[0] == pytest.approx(90.0)
    assert db.read("WINDSPD")[0] < 1.0
