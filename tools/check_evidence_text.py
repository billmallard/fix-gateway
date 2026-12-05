#!/usr/bin/env python3
#  SPDX-License-Identifier: GPL-2.0-or-later
"""Fail on first person or a board id in the test text pyEfis's evidence page publishes.  (TV15)

pyEfis's test-evidence page renders this repo's latest dev ``verification.json`` and
then fails its own build on first person or a board id anywhere on the page
(``verification_report.py check-text``). A docstring here ("We send no approach, ...")
once passed this repo's CI and turned every pyEfis run red the next day. The text is
written here, so the check runs here, with the same rule, before the record is kept.

What is checked, each through ``public_record`` exactly as the page sees it (board ids
in a summary, a reason or a message are dropped there, so they pass):

* every test in the record: its name, its docstring summary, its xfail reason and its
  failure message;
* every test function under ``--tests``, whether or not this run ran it, so a test in a
  tier a PR skips is checked on the PR too;
* the page itself, rendered from this record alone and checked with ``check-text``'s
  own rule, so nothing the page shows is missed.

The rule is ``verification_report.find_public_text_faults``, unchanged, with its one
allowance: a quotation on a line carrying ``<!-- public-text: quoted -->``. Each fault
names the file, the test and the word. Exit 1 on any fault.

Usage (CI):
    python tools/check_evidence_text.py reports/verification.json --tests tests
"""

import argparse
import copy
import importlib.util
import json
import pathlib
import sys

_spec = importlib.util.spec_from_file_location(
    "verification_report", pathlib.Path(__file__).resolve().parent / "verification_report.py")
vr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vr)

# (field in a record's test, what the fault line calls it)
FIELDS = (("summary", "docstring summary"), ("xfail_reason", "xfail reason"), ("message", "failure message"))


def _faults(text):
    return [(kind, word) for _, kind, word in vr.find_public_text_faults(text or "")]


def record_faults(record):
    """[(file, line, test, where, kind, word)] for the tests in a record, as published."""
    out = []
    for t in vr.public_record(copy.deepcopy(record)).get("tests", []):
        name = t["nodeid"].split("::")[-1]   # the label the page shows (_test_link)
        out += [(t["file"], t.get("line"), name, "test name", k, w) for k, w in _faults(name)]
        for key, where in FIELDS:
            if key == "message" and t.get("message") == t.get("xfail_reason"):
                continue   # an xfail's message is its reason
            out += [(t["file"], t.get("line"), name, where, k, w) for k, w in _faults(t.get(key))]
    return out


def source_faults(tests_dir):
    """The same, for every test function under ``tests_dir``, run or not."""
    out = []
    for (rel, cls, func), src in vr.index_test_sources(tests_dir).items():
        name = f"{cls}::{func}" if cls else func
        for text, where in ((vr.strip_board_ids(src["summary"]), "docstring summary"),
                            (vr.strip_board_ids(src["reason"]), "xfail reason")):
            out += [(rel, src["line"], name, where, k, w) for k, w in _faults(text)]
    return out


def page_faults(record):
    """[(line, kind, word)] on the page rendered from this record alone, as pyEfis checks it."""
    page = vr.render_page([vr.public_record(copy.deepcopy(record))])
    return vr.find_public_text_faults(vr.visible_text(page))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("record", help="verification.json written by verification_report.py collect")
    ap.add_argument("--tests", default=None, help="test directory: check every test's docstring, run or not")
    args = ap.parse_args(argv)
    record = json.loads(pathlib.Path(args.record).read_text(encoding="utf-8"))

    faults = record_faults(record) + (source_faults(args.tests) if args.tests else [])
    seen = set()
    for f, line, name, where, kind, word in faults:
        key = (f, name.split("[", 1)[0].split("::")[-1], where, kind, word)
        if key in seen:
            continue
        seen.add(key)
        print(f"{f}:{line or '?'}: {name}: {kind} '{word}' in the {where}")
    # The backstop: anything else the page shows that the rule rejects.
    rest = page_faults(record) if not seen else []
    for n, kind, word in rest:
        print(f"evidence page (rendered from {args.record}):{n}: {kind} '{word}'")
    total = len(seen) + len(rest)
    if total:
        sys.stderr.write(
            f"{total} public-text fault(s) in the test text pyEfis's evidence page publishes: no first "
            f"person and no board ids. Reword it, or quote it on a line marked {vr.QUOTE_MARKER} if "
            "it is a quotation.\n")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
