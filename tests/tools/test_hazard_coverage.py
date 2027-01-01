#  SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for tools/hazard_coverage.py and doc/safety/hazard_paths.yaml.

Two things are pinned. The list stays tied to the code: every listed path exists, every
entry cites rows in the hazard assessment's form and gives a reason, and every plugin
that writes a primary flight key outside its sim list is placed on it, so a new source
cannot land without the list noticing. That each cited row is a row of the assessment
is checked against pyEfis's copy in tests/test_hazard_paths_fha.py. The report counts
only requirement-tagged tests: a small coverage data file is built here with one tagged
and one untagged test context, and the tagged column must hold exactly the lines the
tagged test ran. The tool is pyEfis's (its tests/tools/test_hazard_coverage.py); the
measurement and rendering tests are that file's."""

import importlib.util
import json
import re
import textwrap
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hazard_coverage", _ROOT / "tools" / "hazard_coverage.py")
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)
_vspec = importlib.util.spec_from_file_location("verification_report", _ROOT / "tools" / "verification_report.py")
vr = importlib.util.module_from_spec(_vspec)
_vspec.loader.exec_module(vr)

PATHS = _ROOT / "doc" / "safety" / "hazard_paths.yaml"
WRITERS = _ROOT / "src" / "fixgw" / "database" / "writers.yaml"
SPEC = _ROOT / "doc" / "pfd_path_requirements.md"

# The keys the primary flight display shows from a source, and the baro setting
# that corrects one (doc/pfd_path_requirements.md, first paragraph).
PRIMARY_FLIGHT_KEYS = ("PITCH", "ROLL", "HEAD", "IAS", "TAS", "ALT", "BARO", "VS", "ALAT", "ROT")
ROW = re.compile(r"^[A-Z]{2,5}-\d+$")


def _doc():
    return yaml.safe_load(PATHS.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the list itself

def test_every_listed_path_exists():
    doc = _doc()
    assert doc["modules"], "the hazard-path list is empty"
    for section in ("modules", "not_listed"):
        for m in doc[section]:
            assert (_ROOT / m["path"]).exists(), f"{section}: {m['path']} does not exist"


def test_every_entry_cites_rows_in_the_assessments_form_and_says_why():
    doc = _doc()
    for m in doc["modules"]:
        assert m["rows"], f"{m['path']} cites no hazard row"
        assert m.get("why"), f"{m['path']} gives no reason"
    for m in doc["not_listed"]:
        assert m.get("reason"), f"not_listed: {m['path']} gives no reason"
    for m in doc["modules"] + doc["not_listed"]:
        for r in m.get("rows") or []:
            assert ROW.match(r), f"{m['path']} cites {r!r}, not a hazard row id"


def test_listed_and_not_listed_do_not_overlap():
    doc = _doc()
    listed = {m["path"] for m in doc["modules"]}
    assert len(listed) == len(doc["modules"]), "a module is listed twice"
    assert not listed & {m["path"] for m in doc["not_listed"]}


def test_the_list_names_no_core_list():
    """fix-gateway has no core list, so no module carries a core group and the report
    shows n/a for each."""
    assert "core_list" not in _doc()
    assert all("core_group" not in m for m in hc.load_paths(PATHS)["modules"])


def test_the_list_sets_no_end_to_the_report_only_mode():
    """The report never gates, so the list carries no date after which it might."""
    assert "report_only_until" not in _doc()


def _placed(plugin, doc):
    base = f"src/fixgw/plugins/{plugin}"
    for m in doc["modules"] + doc["not_listed"]:
        p = m["path"]
        if p in (base, base + ".py") or p.startswith(base + "/"):
            return True
    return False


def test_every_live_writer_of_a_primary_flight_key_is_placed():
    """A plugin the writer register names as a writer of a primary flight key, outside
    its sim list, is on the hazard-path list or under not_listed with the reason."""
    register = yaml.safe_load(WRITERS.read_text(encoding="utf-8"))
    doc = _doc()
    writers = set()
    for key in PRIMARY_FLIGHT_KEYS:
        writers.update(w for w in register[key].get("writers") or [] if "/" not in w)
    assert {"canfix", "mavlink", "rpi_bno055"} <= writers, "the writer register read wrong"
    unplaced = sorted(w for w in writers if not _placed(w, doc))
    assert not unplaced, f"writers of a primary flight key not in {PATHS.name}: {unplaced}"


def test_the_spec_defines_requirements_the_parser_reads():
    """The requirement spec is in the directory CI's collect step reads (--docs doc),
    in the form its parser takes."""
    defs = vr.parse_requirements(SPEC.parent)
    ids = {i for i, d in defs.items() if d["doc"].endswith(SPEC.name)}
    assert {"FIXGW-DB-002", "FIXGW-NET-001", "FIXGW-CANFIX-001"} <= ids
    assert all(vr.RID.fullmatch(i) for i in ids)


# ---------------------------------------------------------------- which tests count

def _t(nodeid, ids, outcome="passed"):
    return {"nodeid": nodeid, "ids": ids, "outcome": outcome}


def test_tagged_tests_count_requirement_ids_only_and_fold_parameters():
    record = {"tests": [
        _t("tests/a.py::test_req[p0]", ["XX-ANN-001"]),
        _t("tests/a.py::test_req[p1]", ["XX-ANN-001", "XX-TC-001"]),
        _t("tests/a.py::Cls::test_tc_only", ["XX-TC-002"]),
        _t("tests/a.py::test_untagged", []),
    ]}
    assert hc.tagged_tests(record) == {"tests/a.py::test_req": ["XX-ANN-001"]}


@pytest.mark.parametrize("context,expected", [
    ("tests/a.py::test_x|run", "tests/a.py::test_x"),
    ("tests/a.py::Cls::test_x[1-a|b]|setup", "tests/a.py::Cls::test_x"),
    ("", None),
])
def test_context_function(context, expected):
    assert hc.context_function(context) == expected


# ---------------------------------------------------------------- the measurement

MODULE = textwrap.dedent('''
    def tagged_path(x):
        if x > 0:
            return "positive"
        return "other"


    def untagged_path():
        a = 1
        b = 2
        return a + b
''')


@pytest.fixture
def measured(tmp_path, monkeypatch):
    """A coverage data file in which ``tests/t.py::test_tagged`` ran ``tagged_path(1)``
    and ``tests/t.py::test_untagged`` ran ``untagged_path()``."""
    import coverage
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pkg").mkdir()
    src = tmp_path / "pkg" / "mod.py"
    src.write_text(MODULE)
    data_file = tmp_path / ".coverage"
    cov = coverage.Coverage(data_file=str(data_file), branch=True, config_file=False)
    cov.start()
    try:
        spec = importlib.util.spec_from_file_location("hc_measured_mod", src)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cov.switch_context("tests/t.py::test_tagged[case]|run")
        mod.tagged_path(1)
        cov.switch_context("tests/t.py::test_untagged|run")
        mod.untagged_path()
    finally:
        cov.stop()
        cov.save()
    record = {
        "repo": "billmallard/fix-gateway", "name": "fix-gateway", "ref": "dev", "sha": "0" * 40,
        "run_url": "", "total": 2, "requirements": {"XX-ANN-001": {"title": "", "doc": ""}},
        "tests": [_t("tests/t.py::test_tagged[case]", ["XX-ANN-001"]),
                  _t("tests/t.py::test_untagged", [])],
    }
    (tmp_path / "rec.json").write_text(json.dumps(record))
    (tmp_path / "paths.yaml").write_text(textwrap.dedent('''
        version: 1
        modules:
          - path: pkg/mod.py
            rows: [PFD-1]
            why: Test module.
    '''))
    return tmp_path


def test_report_counts_only_the_tagged_tests_lines(measured):
    rc = hc.main(["report", "--paths", "paths.yaml", "--coverage", ".coverage",
                  "--record", "rec.json", "--out", "out/hazard_coverage.json"])
    assert rc == 0
    rec = json.loads((measured / "out" / "hazard_coverage.json").read_text())
    (m,) = rec["modules"]
    # 8 statements: two defs, the if, two returns, and untagged_path's three-line body.
    assert m["all_tests"]["num_statements"] == 8
    # The whole suite ran everything except `return "other"`.
    assert m["all_tests"]["covered_lines"] == 7
    # Tagged: the two defs (import time counts in both columns), the if and
    # `return "positive"`. Not untagged_path's body, which only the untagged test ran.
    assert m["tagged_tests"]["covered_lines"] == 4
    # Branches: the if has two; the tagged test took one of them.
    assert m["tagged_tests"]["num_branches"] == 2
    assert m["tagged_tests"]["covered_branches"] == 1
    assert m["requirements_reaching"] == ["XX-ANN-001"]
    assert rec["tagged_test_functions"] == 1
    assert rec["requirements_cited_not_defined"] == []
    assert rec["total"]["tagged_tests"]["covered_lines"] == 4


def test_a_module_no_tagged_test_reaches_reports_only_import_time_lines(measured):
    rec_path = measured / "rec.json"
    rec = json.loads(rec_path.read_text())
    rec["tests"][0]["ids"] = []          # nothing is tagged now
    rec_path.write_text(json.dumps(rec))
    assert hc.main(["report", "--paths", "paths.yaml", "--coverage", ".coverage",
                    "--record", "rec.json", "--out", "out.json"]) == 0
    (m,) = json.loads((measured / "out.json").read_text())["modules"]
    assert m["tagged_tests"]["covered_lines"] == 2          # the two defs
    assert m["tagged_tests"]["covered_branches"] == 0
    assert m["tagged_tests"]["num_statements"] == m["all_tests"]["num_statements"]
    assert m["requirements_reaching"] == []


# ---------------------------------------------------------------- rendering

def _sample():
    n = {"num_statements": 10, "covered_lines": 4, "num_branches": 4, "covered_branches": 1}
    return {
        "schema": hc.SCHEMA, "repo": "billmallard/fix-gateway", "name": "fix-gateway", "ref": "dev",
        "sha": "a" * 40, "run_url": "https://github.com/billmallard/fix-gateway/actions/runs/1",
        "paths_file": "doc/safety/hazard_paths.yaml",
        "tagged_test_functions": 3, "tagged_test_outcomes": {"passed": 3}, "suite_tests": 9,
        "requirements_cited": ["XX-ANN-001"], "requirements_cited_not_defined": [],
        "modules": [{"path": "src/fixgw/database.py", "rows": ["GW-2"], "why": "Time-to-live.",
                     "all_tests": dict(n, covered_lines=9), "tagged_tests": n,
                     "requirements_reaching": ["XX-ANN-001"]}],
        "total": {"all_tests": dict(n, covered_lines=9), "tagged_tests": n},
    }


def test_summary_shows_both_columns(tmp_path, capsys):
    p = tmp_path / "h.json"
    p.write_text(json.dumps(_sample()))
    assert hc.main(["summary", str(p)]) == 0
    out = capsys.readouterr().out
    # fix-gateway names no core list, so every module's group reads n/a.
    assert ("| `src/fixgw/database.py` | n/a | GW-2 | 4/10 (40.0%) | 1/4 (25.0%) "
            "| 9/10 (90.0%) |") in out


def test_page_wording_is_public_text(tmp_path):
    p = tmp_path / "h.json"
    p.write_text(json.dumps(_sample()))
    out = tmp_path / "site" / "hazard_coverage.html"
    assert hc.main(["page", str(p), "--out", str(out)]) == 0
    text = out.read_text()
    assert vr.STANDING_TEXT in text
    assert not vr.find_public_text_faults(vr.visible_text(text))
    body = re.sub(r"<div class=notice id=standing-text>.*?</div>", "", text, flags=re.S)
    words = re.sub(r"<[^>]+>", " ", body).lower()
    for word in vr.BANNED_WORDS:
        assert not re.search(rf"\b{word}\b", words), word
    assert "certif" not in words


def test_page_drops_board_ids_cited_by_the_list(tmp_path):
    """The shipped list's reasons may cite a board id; the published page must not, or
    check-text fails the evidence deploy (dev runs of 2026-12-23 and 2026-12-24)."""
    whys = [m["why"] for m in yaml.safe_load(PATHS.read_text(encoding="utf-8"))["modules"]]
    rec = _sample()
    template = rec["modules"][0]
    rec["modules"] = [dict(template, why=w) for w in whys + ["Failed until restart (AER-1)."]]
    p = tmp_path / "h.json"
    p.write_text(json.dumps(rec))
    out = tmp_path / "hazard_coverage.html"
    assert hc.main(["page", str(p), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "Failed until restart." in text
    assert not vr.find_public_text_faults(vr.visible_text(text))


def test_page_refuses_to_publish_a_leak(tmp_path):
    rec = _sample()
    rec["modules"][0]["path"] = "src/fixgw/x.py on 192.0.2.20"
    p = tmp_path / "h.json"
    p.write_text(json.dumps(rec))
    out = tmp_path / "hazard_coverage.html"
    assert hc.main(["page", str(p), "--out", str(out)]) == 2
    assert not out.exists()


# ---------------------------------------------------------------- changes since the previous report

def test_line_ranges():
    assert hc.line_ranges([9, 3, 4, 5, 11]) == "3-5, 9, 11"
    assert hc.line_ranges([]) == ""


def test_report_records_the_lines_no_tagged_test_runs(measured):
    assert hc.main(["report", "--paths", "paths.yaml", "--coverage", ".coverage",
                    "--record", "rec.json", "--out", "out.json"]) == 0
    (m,) = json.loads((measured / "out.json").read_text())["modules"]
    # `return "other"` (line 5) and untagged_path's body (lines 9-11).
    assert m["untagged_lines"] == "5, 9-11"
    assert json.loads((measured / "out.json").read_text())["changes"] is None


def test_report_names_a_drop_since_the_previous_report(measured):
    previous = {"sha": "b" * 40, "modules": [{"path": "pkg/mod.py", "tagged_tests": {
        "num_statements": 8, "covered_lines": 8, "num_branches": 2, "covered_branches": 2}}]}
    (measured / "prev.json").write_text(json.dumps(previous))
    assert hc.main(["report", "--paths", "paths.yaml", "--coverage", ".coverage", "--record",
                    "rec.json", "--out", "out.json", "--previous", "prev.json"]) == 0
    ch = json.loads((measured / "out.json").read_text())["changes"]
    assert ch["previous_sha"] == "b" * 40 and ch["joined"] == []
    assert ch["dropped"] == [{"path": "pkg/mod.py", "untagged_lines": "5, 9-11",
                              "fell": {"lines": [100.0, 50.0], "branches": [100.0, 50.0]}}]


def test_an_unreadable_previous_report_is_skipped(measured):
    assert hc.main(["report", "--paths", "paths.yaml", "--coverage", ".coverage", "--record",
                    "rec.json", "--out", "out.json", "--previous", "absent.json"]) == 0
    assert json.loads((measured / "out.json").read_text())["changes"] is None


def _cov(stmts, lines, branches, covered):
    return {"num_statements": stmts, "covered_lines": lines,
            "num_branches": branches, "covered_branches": covered}


def test_changes_names_joined_modules_and_drops_at_the_thresholds_only():
    prev = {"modules": [
        {"path": "a.py", "tagged_tests": _cov(100, 60, 100, 40)},
        {"path": "b.py", "tagged_tests": _cov(100, 60, 100, 40)},
        {"path": "c.py", "tagged_tests": _cov(100, 60, 100, 40)},
    ]}
    rows = [
        # a.py: just under both thresholds (2.9 and 4.9 points) is not a drop.
        {"path": "a.py", "tagged_tests": _cov(1000, 571, 1000, 351), "untagged_lines": "1"},
        # b.py: exactly the statement threshold.
        {"path": "b.py", "tagged_tests": _cov(100, 57, 100, 40), "untagged_lines": "2"},
        # c.py: exactly the branch threshold, statements unchanged.
        {"path": "c.py", "tagged_tests": _cov(100, 60, 100, 35), "untagged_lines": "3"},
        {"path": "new.py", "tagged_tests": _cov(10, 2, 0, 0), "untagged_lines": "4-11"},
    ]
    ch = hc.changes(prev, rows)
    assert ch["joined"] == [{"path": "new.py", "untagged_lines": "4-11"}]
    assert [(d["path"], sorted(d["fell"])) for d in ch["dropped"]] == [
        ("b.py", ["lines"]), ("c.py", ["branches"])]


def test_summary_and_page_show_the_changes(tmp_path, capsys):
    rec = _sample()
    rec["changes"] = {"previous_sha": "c" * 40, "previous_run_url": "", "previous_generated_utc": "",
                      "joined": [{"path": "src/fixgw/plugin.py", "untagged_lines": "12-20"}],
                      "dropped": [{"path": "src/fixgw/database.py", "untagged_lines": "40-44",
                                   "fell": {"branches": [30.0, 25.0], "lines": [45.0, 40.0]}}]}
    p = tmp_path / "h.json"
    p.write_text(json.dumps(rec))
    assert hc.main(["summary", str(p)]) == 0
    out = capsys.readouterr().out
    assert "### Changes since the previous report" in out and "(at cccccccccc)" in out
    assert "- src/fixgw/plugin.py joined the list. Lines no tagged test runs: 12-20." in out
    assert ("- src/fixgw/database.py fell (statements 45.0% to 40.0%; branches 30.0% to 25.0%). "
            "Lines no tagged test runs: 40-44.") in out
    page = tmp_path / "h.html"
    assert hc.main(["page", str(p), "--out", str(page)]) == 0
    text = page.read_text()
    assert "<h2>Changes since the previous report</h2>" in text and "40-44" in text
    assert not vr.find_public_text_faults(vr.visible_text(text))


def test_no_change_says_so_and_no_comparison_shows_no_section(tmp_path, capsys):
    rec = _sample()
    p = tmp_path / "h.json"
    p.write_text(json.dumps(rec))
    assert hc.main(["summary", str(p)]) == 0
    assert "Changes since" not in capsys.readouterr().out
    rec["changes"] = {"previous_sha": "", "joined": [], "dropped": []}
    p.write_text(json.dumps(rec))
    assert hc.main(["summary", str(p)]) == 0
    assert "Nothing joined the list and nothing fell noticeably." in capsys.readouterr().out
