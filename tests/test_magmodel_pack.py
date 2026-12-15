"""A magnetic model from a data pack (MAGVAR2, AER-7889).

The built-in WMM is the fallback; a pack's model is used only when it loads,
checks out and is newer.  "Newer" includes an out-of-cycle release of the
same epoch (WMM2015 had one, WMM2015v2, in 2019).
"""

import json

import pytest

from fixgw import magmodel
from tests.magmodel_packs import make_pack, ncei_checks, variant_cof

NOW = 2026.9425  # 2026-12-11


@pytest.mark.parametrize("newer, older", [
    ("WMM2025v2", "WMM2025"),
    ("WMM2025v2", "WMM-2025"),
    ("WMM2025v3", "WMM2025v2"),
    ("WMM2030", "WMM2025v2"),
    ("WMM2015v2", "WMM-2015"),
])
def test_newer_wins(newer, older):
    assert magmodel.version_key(newer) > magmodel.version_key(older)


def test_the_hyphen_is_only_spelling():
    assert magmodel.version_key("WMM-2025") == magmodel.version_key("WMM2025") == (2025, 1)
    assert magmodel.model().label() == "WMM2025"


@pytest.mark.parametrize("name", ["WMMHR2025", "EMM2017", "IGRF14", "WMM25", "WMM2025v", ""])
def test_other_models_are_not_wmm_versions(name):
    with pytest.raises(ValueError):
        magmodel.version_key(name)


def test_a_pack_of_the_shipped_model_loads_and_holds_to_ncei(tmp_path):
    p = tmp_path / "magmodel.json"
    make_pack(p)
    m = magmodel.load_pack(str(p))
    assert (m.label(), m.source, m.epoch, m.valid_until) == ("WMM2025", "pack", 2025.0, 2030.0)
    assert len(ncei_checks()) == 100


def test_no_pack_is_the_built_in_model(tmp_path):
    b = magmodel.model()
    assert magmodel.select(b, None, NOW) == (b, None)
    assert magmodel.select(b, str(tmp_path / "absent.json"), NOW) == (b, None)


def test_a_newer_pack_wins(tmp_path):
    p = tmp_path / "magmodel.json"
    make_pack(p, cof=variant_cof())
    chosen, note = magmodel.select(magmodel.model(), str(p), NOW)
    assert (chosen.label(), chosen.source, note) == ("WMM2025v2", "pack", None)
    # And it is the pack's model that answers: a degree off the built-in at KSBA.
    assert chosen.field(34.42621, -119.84037, 0.0, NOW)[0] == pytest.approx(10.715, abs=0.001)


def test_the_same_model_from_a_pack_is_not_newer(tmp_path):
    p = tmp_path / "magmodel.json"
    make_pack(p)
    b = magmodel.model()
    chosen, note = magmodel.select(b, str(p), NOW)
    assert chosen is b and note == "WMM2025 is not newer than the built-in WMM2025"


def test_an_older_pack_is_not_used(tmp_path):
    p = tmp_path / "magmodel.json"
    make_pack(p, cof=variant_cof(name="WMM-2020", epoch="2020.0"))
    chosen, note = magmodel.select(magmodel.model(), str(p), NOW)
    assert chosen.source == "built-in" and "not newer" in note


def test_a_model_whose_epoch_has_not_begun_waits(tmp_path):
    # NCEI publishes a model weeks before its epoch (WMM2025 on 2024-12-17).
    p = tmp_path / "magmodel.json"
    make_pack(p, cof=variant_cof(name="WMM-2030", epoch="2030.0"))
    b = magmodel.model()
    assert magmodel.select(b, str(p), NOW) == (b, "WMM2030 starts at 2030.0")
    assert magmodel.select(b, str(p), 2030.01)[0].label() == "WMM2030"


def _refused(path):
    chosen, note = magmodel.select(magmodel.model(), str(path), NOW)
    assert chosen.source == "built-in"
    assert note.startswith("refused (")
    return note


def test_truncated_file_is_refused(tmp_path):
    p = tmp_path / "magmodel.json"
    make_pack(p, cof=variant_cof())
    p.write_bytes(p.read_bytes()[:5000])
    assert "unreadable" in _refused(p)


def test_a_flipped_coefficient_is_refused(tmp_path):
    # Damage on disk after install: the .COF no longer matches its sha256.
    p = tmp_path / "magmodel.json"
    doc = make_pack(p, cof=variant_cof())
    doc["cof"] = doc["cof"].replace("-29351.8", "-29315.8")
    p.write_text(json.dumps(doc))
    assert "cof_sha256" in _refused(p)


def test_checks_that_the_model_does_not_reproduce_are_refused(tmp_path):
    p = tmp_path / "magmodel.json"
    checks = ncei_checks()  # the built-in model's values, for a different model
    make_pack(p, cof=variant_cof(), checks=checks)
    assert "check value" in _refused(p)


@pytest.mark.parametrize("edits, word", [
    ({"schema": "mp-magmodel/2"}, "schema"),
    ({"version": "WMM2025v3"}, "version"),
    ({"version": "WMMHR2025"}, "malformed"),
    ({"epoch": 2024.0}, "epoch"),
    ({"valid_until": 2025.0}, "valid_until"),
    ({"checks": ncei_checks()[:5]}, "fewer than"),
])
def test_a_pack_that_disagrees_with_itself_is_refused(tmp_path, edits, word):
    p = tmp_path / "magmodel.json"
    make_pack(p, cof=variant_cof(), **edits)
    assert word in _refused(p)


def test_missing_coefficients_are_refused(tmp_path):
    p = tmp_path / "magmodel.json"
    cof = "\n".join(line for line in variant_cof().splitlines() if not line.startswith(" 12  7"))
    make_pack(p, cof=cof, checks=[dict(c, decl=0.0) for c in ncei_checks()])
    assert "coefficients do not parse" in _refused(p)


def test_a_missing_key_is_refused(tmp_path):
    p = tmp_path / "magmodel.json"
    doc = make_pack(p, cof=variant_cof())
    del doc["checks"]
    p.write_text(json.dumps(doc))
    assert "malformed" in _refused(p)
