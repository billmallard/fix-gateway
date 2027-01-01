# PROV1 (AER-7016): an install's coverage from writers.yaml alone.  EFB5 and
# EFB5b found gdl90_out's need for GPS_ACCURACY_HORIZ and
# GPS_ACCURACY_VERTICAL by bench trial on an iPad; the static join prints
# both from the bench's enabled set.  tools/check_provider_coverage.py.

import os
import subprocess
import sys

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_key_writers as ckw  # noqa: E402
import check_provider_coverage as cpc  # noqa: E402

ACCURACY = ["GPS_ACCURACY_HORIZ", "GPS_ACCURACY_VERTICAL"]
EFB5_BENCH = ("XPLANE", "GDL90_OUT", "FLIGHTPLAN", "COMPUTE")
GPSD_SET = ("GPSD", "GDL90_OUT")


@pytest.fixture(scope="module")
def catalog():
    return ckw.load_catalog(ROOT)


@pytest.fixture(scope="module")
def register():
    return ckw.load_yaml(ROOT, ckw.REGISTER)


def install(tmp_path, on, gdl90_settings=None):
    """An install directory: preferences.yaml.custom turning on exactly
    `on`, and, given settings, its own connections/gdl90_out.yaml."""
    flags = ckw.load_yaml(os.path.join(ROOT, cpc.SHIPPED), "preferences.yaml")["enabled"]
    prefs = tmp_path / "preferences.yaml.custom"
    prefs.write_text(yaml.safe_dump({"enabled": {k: k in on for k in flags}}))
    if gdl90_settings is not None:
        shipped = ckw.load_yaml(os.path.join(ROOT, cpc.SHIPPED), "connections/gdl90_out.yaml")
        shipped["gdl90_out"].update(gdl90_settings)
        (tmp_path / "connections").mkdir()
        (tmp_path / "connections" / "gdl90_out.yaml").write_text(yaml.safe_dump(shipped))
    return str(prefs)


def rows_for(path, register, catalog):
    prefs, d = cpc.load_install(path)
    conns = cpc.connections(prefs, d)
    on = cpc.enabled_modules(prefs, conns)
    settings = {m: cfg for m, (_load, cfg) in conns.items()}
    return on, cpc.coverage(register, catalog, on, settings)


def test_the_efb5_bench_set_prints_both_accuracy_keys(tmp_path, register, catalog):
    on, rows = rows_for(install(tmp_path, EFB5_BENCH), register, catalog)
    assert {"xplane", "gdl90_out", "flightplan", "compute"} <= on and "demo" not in on
    assert cpc.gaps(rows)["gdl90_out"] == ACCURACY
    # The geo altitude is covered: X-Plane writes its slot's ellipsoid
    # height, its MSL height plus the geoid (VNAV4), through the select.
    by = {(m, k): r for m, k, r in rows}
    assert by[("gdl90_out", "GPS_ELLIPSOID_ALT")]["covered_by"] == "writer"
    assert by[("gdl90_out", "LAT")]["writers"] == ["xplane"]


def test_assumed_accuracy_set_as_the_declared_substitute_covers_both(tmp_path, register, catalog):
    path = install(tmp_path, EFB5_BENCH, {"assumed_accuracy_ft": 16})
    _on, rows = rows_for(path, register, catalog)
    assert "gdl90_out" not in cpc.gaps(rows)
    by = {(m, k): r for m, k, r in rows}
    for k in ACCURACY:
        assert by[("gdl90_out", k)]["covered_by"] == "substitute"
        assert by[("gdl90_out", k)]["substitute"] == "assumed_accuracy_ft"
    # The setting counts only because the register declares it the
    # substitute: without the declaration, both are gaps again.
    bare = {k: dict(e) for k, e in register.items()}
    for k in ACCURACY:
        bare[k].pop("substitute")
    _on, rows = rows_for(path, bare, catalog)
    assert cpc.gaps(rows)["gdl90_out"] == ACCURACY


def test_gpsd_and_gdl90_out_prints_neither(tmp_path, register, catalog):
    _on, rows = rows_for(install(tmp_path, GPSD_SET), register, catalog)
    assert "gdl90_out" not in cpc.gaps(rows)
    by = {(m, k): r for m, k, r in rows}
    for k in ACCURACY:
        assert by[("gdl90_out", k)]["writers"] == ["gpsd"]


def test_the_panel_counts_only_through_netfix(tmp_path, register, catalog):
    on, _rows = rows_for(install(tmp_path, EFB5_BENCH), register, catalog)
    assert ckw.PANEL not in on
    (tmp_path / "netfix").mkdir()
    on, _rows = rows_for(install(tmp_path / "netfix", EFB5_BENCH + ("NETFIX",)), register, catalog)
    assert ckw.PANEL in on


def test_the_command_line_names_the_gaps_and_exits_1(tmp_path):
    out = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "check_provider_coverage.py"),
                          install(tmp_path, EFB5_BENCH)],
                         cwd=ROOT, capture_output=True, text=True,
                         env=dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src")))
    assert out.returncode == 1, out.stderr
    gdl = out.stdout.split("gdl90_out requires, and no enabled module writes:\n")[1]
    assert [line.split()[0] for line in gdl.splitlines() if line.startswith("  ")] == ACCURACY


# BRF42 (AER-7829): the setting is for sim and FMS sources only.  Beside a
# live position writer it speaks for a real receiver, and the tool warns.
NAVIGATOR_SET = ("NAVIGATOR", "GDL90_OUT")


def run_cli(path):
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "check_provider_coverage.py"), path],
                          cwd=ROOT, capture_output=True, text=True,
                          env=dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src")))


def test_the_setting_beside_a_navigator_is_a_warning(tmp_path, register, catalog):
    path = install(tmp_path, NAVIGATOR_SET, {"assumed_accuracy_ft": 16})
    _on, rows = rows_for(path, register, catalog)
    assert "gdl90_out" not in cpc.gaps(rows)
    assert cpc.warnings(rows) == [("gdl90_out", k) for k in ACCURACY]
    out = run_cli(path)
    assert out.returncode == 1, out.stderr
    for k in ACCURACY:
        assert ("warning: gdl90_out %s " % k) in out.stdout
        assert ("note: gdl90_out %s " % k) not in out.stdout
    assert "but navigator_adapter writes a live position" in out.stdout


def test_the_setting_beside_a_sim_stays_a_note(tmp_path):
    out = run_cli(install(tmp_path, ("XPLANE", "GDL90_OUT"), {"assumed_accuracy_ft": 16}))
    assert out.returncode == 0, out.stdout + out.stderr
    for k in ACCURACY:
        assert ("note: gdl90_out %s " % k) in out.stdout
    assert "warning:" not in out.stdout


def test_a_navigator_without_the_setting_is_a_gap_not_a_warning(tmp_path, register, catalog):
    _on, rows = rows_for(install(tmp_path, NAVIGATOR_SET), register, catalog)
    assert cpc.gaps(rows)["gdl90_out"] == ACCURACY
    assert cpc.warnings(rows) == []
