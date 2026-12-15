#  SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for tools/check_evidence_text.py (TV15).

The check stands in for pyEfis's ``check-text`` over its evidence page, run where the text
is written. These pin that it fails on what the page would fail on, names the test, the
file and the word, keeps the rule's quoted-line allowance, and passes what the page passes
(board ids the page drops). Everything runs on a small hand-built test tree; no Qt."""

import importlib.util
import json
import os
import textwrap
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_evidence_text", _ROOT / "tools" / "check_evidence_text.py")
cet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cet)
vr = cet.vr

MARKER = vr.QUOTE_MARKER

SRC = textwrap.dedent('''
    import pytest

    def test_clean():
        """The approach rolls back to the last fix."""

    def test_board_id():
        """Crossfill holds the plan (AER-1234)."""

    def test_quoted():
        """The guide says "we fly the missed" here. MARKER"""

    @pytest.mark.xfail(strict=True, reason="no key for it yet")
    def test_gap():
        """A gap tracker."""
''').replace("MARKER", MARKER)


def _case(name, line, body=""):
    return (f'<testcase classname="tests.test_demo" name="{name}" file="tests/test_demo.py" '
            f'line="{line}" time="0.01">{body}</testcase>')


def _record(tmp_path, src=SRC, cases=None, extra=None):
    """A test tree, a JUnit file and the record ``collect`` writes from them."""
    tests = tmp_path / "tests"
    tests.mkdir(exist_ok=True)
    (tests / "test_demo.py").write_text(src, encoding="utf-8")
    for rel, text in (extra or {}).items():
        (tests / rel).write_text(text, encoding="utf-8")
    cases = cases if cases is not None else [
        _case("test_clean", 3), _case("test_board_id", 6), _case("test_quoted", 9),
        _case("test_gap", 13, '<skipped type="pytest.xfail" message="no key for it yet"/>')]
    junit = tmp_path / "junit.xml"
    junit.write_text("<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>",
                     encoding="utf-8")
    out = tmp_path / "verification.json"
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert vr.main(["collect", "--junit", str(junit), "--tests", "tests",
                        "--repo", "billmallard/fix-gateway", "--sha", "abc", "--ref", "dev",
                        "--out", str(out)]) == 0
    finally:
        os.chdir(cwd)
    return out, tests


def _run(out, tests, capsys):
    """The check as CI runs it, from the repo root with ``--tests tests``."""
    cwd = os.getcwd()
    os.chdir(tests.parent)
    try:
        rc = cet.main([str(out), "--tests", "tests"])
    finally:
        os.chdir(cwd)
    return rc, capsys.readouterr().out


def test_the_current_style_passes(tmp_path, capsys):
    """Clean text, a board id the page drops, and a marked quotation all pass."""
    out, tests = _record(tmp_path)
    rc, printed = _run(out, tests, capsys)
    assert (rc, printed) == (0, "")


def test_a_first_person_docstring_fails_naming_test_file_and_word(tmp_path, capsys):
    """The fix-gateway#398 shape: a first-person summary on a test that ran."""
    src = SRC.replace("The approach rolls back", "We send no approach, so it rolls back")
    out, tests = _record(tmp_path, src)
    rc, printed = _run(out, tests, capsys)
    assert rc == 1
    assert printed.splitlines() == [
        "tests/test_demo.py:4: test_clean: first person 'We' in the docstring summary"]


def test_the_page_check_agrees(tmp_path):
    """The same record fails pyEfis's own page check on the same word, and passes it clean."""
    out, _ = _record(tmp_path)
    assert cet.page_faults(json.loads(out.read_text())) == []
    src = SRC.replace("The approach rolls back", "We send no approach, so it rolls back")
    out, _ = _record(tmp_path, src)
    assert [w for _, _, w in cet.page_faults(json.loads(out.read_text()))] == ["We"]


def test_the_quoted_line_allowance_needs_the_marker(tmp_path, capsys):
    """Without the marker, the same quotation is a fault."""
    out, tests = _record(tmp_path, SRC.replace(" " + MARKER, ""))
    rc, printed = _run(out, tests, capsys)
    assert rc == 1
    assert "test_quoted: first person 'we' in the docstring summary" in printed


def test_a_board_id_in_a_test_name_fails(tmp_path, capsys):
    """The page drops board ids from summaries, not from the test name it shows."""
    out, tests = _record(tmp_path, cases=[_case("test_clean[AER-42]", 3)])
    rc, printed = _run(out, tests, capsys)
    assert rc == 1
    assert "test_clean[AER-42]: board id 'AER-42' in the test name" in printed


def test_a_failure_message_and_an_xfail_reason_are_checked(tmp_path, capsys):
    src = SRC.replace("no key for it yet", "our key is missing")
    fail = _case("test_clean", 3, '<failure message="assert 1 == 2: I expected two"/>')
    gap = _case("test_gap", 13, '<skipped type="pytest.xfail" message="our key is missing"/>')
    out, tests = _record(tmp_path, src, cases=[fail, gap])
    rc, printed = _run(out, tests, capsys)
    assert rc == 1
    assert "test_clean: first person 'I' in the failure message" in printed
    assert "test_gap: first person 'our' in the xfail reason" in printed
    assert printed.count("'our'") == 1   # once, though the record and the source both carry it


def test_a_test_the_run_skipped_is_checked_from_its_source(tmp_path, capsys):
    """A PR runs the fast tier only; a test in a tier it skips still fails it."""
    slow = 'class TestSlow:\n    def test_slow(self):\n        """Here we fly the whole route."""\n'
    out, tests = _record(tmp_path, extra={"test_slow.py": slow})
    rc, printed = _run(out, tests, capsys)
    assert rc == 1
    assert printed.splitlines() == [
        "tests/test_slow.py:2: TestSlow::test_slow: first person 'we' in the docstring summary"]
