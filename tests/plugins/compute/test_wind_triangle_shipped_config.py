"""Every shipped wind_triangle feeds it a magnetic track (fix-gateway#423),
and the stock compute config wires one, behind its validity gate (WIND2,
fix-gateway#546).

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
STOCK = CONFIG_DIR / "connections" / "compute.yaml"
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
    # Until WIND2 (fix-gateway#546) the stock config wired nothing.
    paths = [path for path, _ in _wirings()]
    assert DEMO_WINDOWS in paths
    assert STOCK in paths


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


# --- The stock compute config (WIND2, fix-gateway#546) ---------------------


def _stock_functions():
    return yaml.safe_load(STOCK.read_text())["compute"]["functions"]


def test_the_stock_config_wires_both_wind_stages_after_trackm():
    funcs = _stock_functions()
    outputs = [f["output"] for f in funcs]
    trackm = outputs.index("TRACKM")
    triangle = outputs.index(["WINDSPD", "WINDDIR"])
    components = outputs.index(["HWIND", "XWIND"])
    assert trackm < triangle < components
    assert funcs[triangle]["function"] == "wind_triangle"
    assert funcs[triangle]["inputs"] == ["GS", "TRACKM", "TAS", "HEAD"]
    assert funcs[components]["function"] == "wind_components"
    assert funcs[components]["inputs"] == ["WINDSPD", "WINDDIR", "HEAD"]
    # A turn (bank) and a slip (lateral acceleration) both close the gate.
    assert {"ROLL", "ALAT"} <= set(funcs[triangle]["gate"])
    assert all(f["require_leader"] is False for f in (funcs[triangle], funcs[components]))


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def stock_wind(database, monkeypatch):
    """The stock TRACKM, wind_triangle and wind_components stages, as shipped,
    on the real database, with a clock the test steps."""
    import fixgw.plugins.compute

    clock = Clock()
    monkeypatch.setattr(fixgw.plugins.compute, "_now", clock)
    wanted = ("TRACKM", ["WINDSPD", "WINDDIR"], ["HWIND", "XWIND"])
    functions = [f for f in _stock_functions() if f["output"] in wanted]
    assert len(functions) == 3
    pl = fixgw.plugins.compute.Plugin("compute", {"functions": functions}, {})
    pl.start()
    yield database, clock
    pl.shutdown()


# 270 at 20 kt, heading 360 magnetic at 120 KTAS, 10 deg of variation (TRACKM =
# TRACK + MAGVAR): the air vector is 120 kt north, the wind 20 kt east, so the
# ground vector is 121.7 kt along 009.5 magnetic, 019.5 true.
GS_270_20 = (120.0 ** 2 + 20.0 ** 2) ** 0.5
TRACKM_270_20 = 9.462322208025617


def _fly(db, clock, seconds, roll=0.0, alat=None, tas=120.0, dt=0.5):
    """Straight flight in the 270/20 wind, every input written each dt."""
    end = clock.t + seconds
    while clock.t < end:
        clock.t += dt
        db.write("MAGVAR", -10.0)
        db.write("TRACK", TRACKM_270_20 + 10.0)
        db.write("GS", GS_270_20)
        db.write("TAS", tas)
        db.write("HEAD", 0.0)
        db.write("ROLL", roll)
        if alat is not None:
            db.write("ALAT", alat(clock.t) if callable(alat) else alat)


def _bad(db):
    return [k for k in ("WINDSPD", "WINDDIR", "HWIND", "XWIND") if db.read(k)[3]]


def test_steady_straight_flight_reads_the_set_wind(stock_wind):
    db, clock = stock_wind
    _fly(db, clock, 2.0, alat=0.0)
    assert _bad(db) == ["WINDSPD", "WINDDIR", "HWIND", "XWIND"]  # settling
    _fly(db, clock, 4.0, alat=0.0)
    assert _bad(db) == []
    assert db.read("WINDSPD")[0] == pytest.approx(20.0, abs=2.0)
    assert db.read("WINDDIR")[0] == pytest.approx(270.0, abs=5.0)
    assert db.read("HWIND")[0] == pytest.approx(0.0, abs=2.0)
    assert db.read("XWIND")[0] == pytest.approx(-20.0, abs=2.0)  # from the left


def test_a_30_degree_bank_turn_marks_the_wind_bad_until_it_settles(stock_wind):
    db, clock = stock_wind
    _fly(db, clock, 6.0, alat=0.0)
    assert _bad(db) == []
    _fly(db, clock, 0.5, roll=30.0, alat=0.0)
    assert _bad(db) == ["WINDSPD", "WINDDIR", "HWIND", "XWIND"]
    _fly(db, clock, 10.0, roll=-30.0, alat=0.0)
    assert _bad(db) == ["WINDSPD", "WINDDIR", "HWIND", "XWIND"]
    # Rolled out: still bad until 5 s of wings level, then good.
    _fly(db, clock, 4.0, alat=0.0)
    assert len(_bad(db)) == 4
    _fly(db, clock, 1.5, alat=0.0)
    assert _bad(db) == []


def test_a_sustained_slip_marks_the_wind_bad(stock_wind):
    db, clock = stock_wind
    _fly(db, clock, 6.0, alat=0.0)
    assert _bad(db) == []
    _fly(db, clock, 3.0, alat=0.1)  # the 2 s filter passes 0.05 g at 1.4 s
    assert _bad(db) == ["WINDSPD", "WINDDIR", "HWIND", "XWIND"]


def test_side_gusts_in_light_turbulence_do_not_flicker_the_wind(stock_wind):
    # +-0.1 g each half second averages to zero; unsmoothed it would close
    # the gate every other sample.
    db, clock = stock_wind
    _fly(db, clock, 6.0, alat=0.0)
    flips = []
    for _ in range(40):
        _fly(db, clock, 0.5, alat=lambda t: 0.1 if int(t * 2) % 2 else -0.1)
        flips.append(bool(_bad(db)))
    assert flips == [False] * 40


def test_no_alat_source_leaves_the_slip_check_out(stock_wind):
    # The demo writes no ALAT: the gate skips a key nothing writes rather than
    # holding the wind bad for ever.
    # Its tol (300 ms) passes at boot, so it reads old, and fires the
    # callback with the old flag, as database.update() makes it.
    db, clock = stock_wind
    db.get_raw_item("ALAT").expire()
    assert db.read("ALAT")[2] is True
    _fly(db, clock, 6.0)
    assert _bad(db) == []
    assert db.get_raw_item("ALAT").written is False


def test_a_slip_sensor_that_stops_reporting_marks_the_wind_bad(stock_wind):
    # Written once, then silent: the slip can no longer be checked.
    db, clock = stock_wind
    _fly(db, clock, 6.0, alat=0.0)
    assert _bad(db) == []
    db.get_raw_item("ALAT").expire()
    _fly(db, clock, 0.5)
    assert _bad(db) == ["WINDSPD", "WINDDIR", "HWIND", "XWIND"]


def test_below_40_ktas_the_wind_is_bad(stock_wind):
    db, clock = stock_wind
    _fly(db, clock, 6.0, alat=0.0, tas=30.0)
    assert _bad(db) == ["WINDSPD", "WINDDIR", "HWIND", "XWIND"]


def test_a_failed_input_still_writes_zero_and_fail(stock_wind):
    # Today's behaviour, kept until SAFETY rules on the fail behaviour (WIND2
    # DoD 4): the outputs read 0.0 with fail set.
    db, clock = stock_wind
    _fly(db, clock, 6.0, alat=0.0)
    db.get_raw_item("TAS").fail = True
    for key in ("WINDSPD", "WINDDIR", "HWIND", "XWIND"):
        value, _, _, _, fail, _ = db.read(key)
        assert (value, fail) == (0.0, True), key
