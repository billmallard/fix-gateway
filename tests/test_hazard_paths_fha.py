"""doc/safety/hazard_paths.yaml against the hazard assessment it cites.

The assessment lives in pyEfis (`docs/safety/fha_avionics_stack.md`), so this runs
against a checkout of it: FIXGW_PYEFIS_FHA names the file, and CI checks out pyEfis's
copy at the same tier as the run (the pyEfis checkout step in ci.yml). Without the
variable the module skips, so a plain local run needs no second checkout. With it set
and the file missing, the tests fail rather than skip.

Two things are pinned: every row the list cites is a row of the assessment, so a row
renamed or removed there turns this red; and every gateway row (GW-n) is placed, on a
listed module or under not_listed, so a gateway row added there cannot go unplaced.
"""

import importlib.util
import os
from pathlib import Path

import pytest
import yaml

FHA = os.environ.get("FIXGW_PYEFIS_FHA")
pytestmark = pytest.mark.skipif(
    not FHA, reason="FIXGW_PYEFIS_FHA is not set (pyEfis's fha_avionics_stack.md)")

_ROOT = Path(__file__).resolve().parents[1]
_vspec = importlib.util.spec_from_file_location("verification_report", _ROOT / "tools" / "verification_report.py")
vr = importlib.util.module_from_spec(_vspec)
_vspec.loader.exec_module(vr)

PATHS = _ROOT / "doc" / "safety" / "hazard_paths.yaml"


@pytest.fixture(scope="module")
def rows():
    path = Path(FHA)
    if not path.is_file():
        pytest.fail("FIXGW_PYEFIS_FHA={} is not a file".format(FHA))
    found = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("|"):
            row = vr._row_id(vr._cells(line))
            if row:
                found.add(row)
    assert {"PFD-2", "GW-2", "ADS-1"} <= found, "the assessment's row parser found no rows"
    return found


def _entries():
    doc = yaml.safe_load(PATHS.read_text(encoding="utf-8"))
    return doc["modules"] + doc["not_listed"]


def test_every_cited_row_is_in_the_hazard_assessment(rows):
    for m in _entries():
        for r in m.get("rows") or []:
            assert r in rows, "{} cites {}, which is not a row of the hazard assessment".format(m["path"], r)


def test_every_gateway_row_is_placed(rows):
    """A GW row added to the assessment must be placed on a module here, or named under
    not_listed with the reason."""
    placed = {r for m in _entries() for r in m.get("rows") or []}
    missing = sorted(r for r in rows if r.startswith("GW-") and r not in placed)
    assert not missing, "gateway rows with no place in {}: {}".format(PATHS.name, missing)
