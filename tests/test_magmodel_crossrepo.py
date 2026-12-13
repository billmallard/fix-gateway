"""The magmodel pack across the two repos that define it (MAGVAR2b, AER-7919).

`mp-magmodel/1` is written by makerplane-data (`packtools/magmodel.py`, the
builder) and read here (`fixgw.magmodel.load_pack`).  This builds the pack the
way makerplane-data does, from NCEI's WMM2025 zip recorded in that repo, with
that repo's own code, and loads it here.  A change to the format on either
side that the other does not make turns this red.

makerplane-data is named by MAKERPLANE_DATA_DIR, a checkout of it; CI checks
out its `dev` (the `magmodel-format` step in ci.yml).  Without the variable
the module skips, so a plain local run needs no second checkout.  With it set
and the builder missing, the tests fail rather than skip.  makerplane-data is
Apache-2.0: its code is imported from the checkout, never copied here.
"""

import importlib
import os
import pathlib
import sys

import pytest

from fixgw import magmodel

MPD = os.environ.get("MAKERPLANE_DATA_DIR")
pytestmark = pytest.mark.skipif(
    not MPD, reason="MAKERPLANE_DATA_DIR is not set (a makerplane-data checkout)")

FIXTURE = pathlib.PurePosixPath("tests/fixtures/magmodel/WMM2025COF.zip")
RETRIEVED = "2026-12-12T00:00:00Z"  # the fixture's download date, its README


@pytest.fixture(scope="module")
def mpd():
    """makerplane-data's builder and pack metadata modules, from the checkout."""
    root = pathlib.Path(MPD)
    if not (root / "packtools" / "magmodel.py").is_file():
        pytest.fail("no packtools/magmodel.py under MAKERPLANE_DATA_DIR={}".format(MPD))
    sys.path.insert(0, str(root))
    try:
        builder = importlib.import_module("packtools.magmodel")
        packmeta = importlib.import_module("packtools.packmeta")
    finally:
        sys.path.remove(str(root))
    return builder, packmeta


@pytest.fixture(scope="module")
def installed(mpd, tmp_path_factory):
    """The file the updater installs, <root>/magmodel/current/magmodel.json:
    the builder's document with its pack metadata embedded, as build-pack
    writes it."""
    builder, packmeta = mpd
    data = (pathlib.Path(MPD) / FIXTURE).read_bytes()
    doc = builder.build(data, url=builder.COF_ZIP_URL, retrieved=RETRIEVED)
    path = tmp_path_factory.mktemp("pack") / "magmodel.json"
    builder.write(doc, path)
    cycle, effective, expires = builder.currency(doc)
    packmeta.embed_json(path, packmeta.PackMeta(
        id="magmodel-wmm", kind="magmodel", cycle=cycle, effective=effective,
        expires=expires, attribution=builder.ATTRIBUTION, license=builder.LICENSE))
    return path, doc


def test_both_repos_name_the_same_schema(mpd):
    builder, _ = mpd
    assert builder.SCHEMA == magmodel.PACK_SCHEMA


def test_the_pack_makerplane_data_builds_loads_here(installed):
    path, _doc = installed
    model = magmodel.load_pack(str(path))
    assert (model.label(), model.epoch, model.valid_until, model.source) == (
        "WMM2025", 2025.0, 2030.0, "pack")


def test_the_loaded_model_reproduces_the_checks_the_builder_wrote(installed):
    path, doc = installed
    model = magmodel.load_pack(str(path))
    assert len(doc["checks"]) == 100  # every row of NCEI's test values
    for c in doc["checks"]:
        decl, _h = model.field(c["lat"], c["lon"], c["alt_km"], c["year"])
        assert decl == pytest.approx(c["decl"], abs=0.006), c


def test_the_pack_of_wmm2025_is_the_built_in_model(installed):
    # The same coefficients by both routes: the pack's model agrees with the
    # built-in one everywhere NCEI tested, and is not chosen over it.
    path, doc = installed
    model = magmodel.load_pack(str(path))
    builtin = magmodel.model()
    for c in doc["checks"]:
        args = (c["lat"], c["lon"], c["alt_km"], c["year"])
        assert model.field(*args)[0] == pytest.approx(builtin.field(*args)[0], abs=1e-9)
    chosen, note = magmodel.select(builtin, str(path), 2026.9)
    assert chosen is builtin
    assert note == "WMM2025 is not newer than the built-in WMM2025"  # loaded, not refused
