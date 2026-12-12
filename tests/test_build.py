"""The build this gateway publishes as GATEWAY_BUILD (BRF15, AER-7821).

Guards, one per identity source: a git checkout reports its baseline tag (the
latest of several), else its commit, and "(modified)" when a tracked file
differs; a file git does not track is not a checkout. An installed package
reports the PEP 610 commit or baseline tag pip recorded, and nothing for an
index or plain-directory install. The server publishes the key beside
GATEWAY_VERSION, and a database file from before the key still starts."""

import json
import os
import subprocess
import types

import pytest

import fixgw
import fixgw.database as database
from fixgw import build, server


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t",
                    "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def _sha(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    mod = repo / "pkg" / "__init__.py"
    mod.write_text("x = 1\n")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "one")
    return repo, mod


# --- source 1: git checkout ---

def test_checkout_without_a_baseline_tag_reports_its_commit(checkout):
    repo, mod = checkout
    assert build.git_build(mod) == f"commit {_sha(repo)[:12]}"


def test_two_baseline_cuts_at_one_commit_report_the_later(checkout):
    repo, mod = checkout
    for t in ("baseline-2026-11-30-2", "baseline-2026-11-30", "not-a-baseline"):
        _git(repo, "tag", t)
    assert build.git_build(mod) == "baseline-2026-11-30-2"


def test_a_tag_on_an_older_commit_is_not_this_build(checkout):
    repo, mod = checkout
    _git(repo, "tag", "baseline-2026-12-03")
    mod.write_text("x = 2\n")
    _git(repo, "commit", "-q", "-am", "two")
    assert build.git_build(mod) == f"commit {_sha(repo)[:12]}"


def test_a_changed_tracked_file_marks_the_build_modified(checkout):
    repo, mod = checkout
    _git(repo, "tag", "baseline-2026-12-03")
    (repo / "pkg" / "untracked.pyc").write_text("")
    assert build.git_build(mod) == "baseline-2026-12-03"
    mod.write_text("x = 99\n")
    assert build.git_build(mod) == "baseline-2026-12-03 (modified)"


def test_a_file_git_does_not_track_is_not_a_checkout(checkout, monkeypatch):
    repo, mod = checkout
    stray = repo / "venv" / "fixgw" / "__init__.py"
    stray.parent.mkdir(parents=True)
    stray.write_text("")
    assert build.git_build(stray) is None
    monkeypatch.setenv("PATH", "")
    assert build.git_build(mod) is None


# --- source 2: installed package (PEP 610 direct_url.json) ---

SHA = "0123456789abcdef0123456789abcdef01234567"


def _dist(monkeypatch, direct_url):
    raw = None if direct_url is None else json.dumps(direct_url)
    fake = types.SimpleNamespace(read_text=lambda name: raw if name == "direct_url.json" else None)
    from importlib import metadata
    monkeypatch.setattr(metadata, "distribution", lambda name: fake)


def test_install_from_a_git_url_reports_the_commit(monkeypatch):
    _dist(monkeypatch, {"url": "https://x", "vcs_info": {"vcs": "git", "commit_id": SHA,
                                                         "requested_revision": "dev"}})
    assert build.installed_build("fixgw") == "commit 0123456789ab"


def test_install_of_a_baseline_tag_reports_the_tag(monkeypatch):
    _dist(monkeypatch, {"url": "https://x", "vcs_info": {
        "vcs": "git", "commit_id": SHA, "requested_revision": "baseline-2026-12-03"}})
    assert build.installed_build("fixgw") == "baseline-2026-12-03"


@pytest.mark.parametrize("direct_url", [
    None,
    {"url": "file:///src/fix-gateway", "dir_info": {"editable": True}},
    {"url": "https://x", "vcs_info": {"vcs": "git", "commit_id": "nothex"}},
    {"url": "https://x", "vcs_info": "garbage"},
])
def test_install_with_no_recorded_commit_reports_nothing(monkeypatch, direct_url):
    _dist(monkeypatch, direct_url)
    assert build.installed_build("fixgw") is None


def test_unknown_is_empty_and_the_checkout_wins(monkeypatch):
    monkeypatch.setattr(build, "git_build", lambda f: None)
    monkeypatch.setattr(build, "installed_build", lambda d: None)
    assert build.gateway_build() == ""
    monkeypatch.setattr(build, "installed_build", lambda d: "commit 0123456789ab")
    assert build.gateway_build() == "commit 0123456789ab"
    monkeypatch.setattr(build, "git_build", lambda f: "baseline-2026-12-03"
                        if f == fixgw.__file__ else None)
    assert build.gateway_build() == "baseline-2026-12-03"


# --- the server publishes it ---

SHIPPED_DB = os.path.join(os.path.dirname(fixgw.__file__), "config", "database.yaml")
OLD_DB = os.path.join(os.path.dirname(__file__), "config", "mindb.yaml")


def test_the_server_publishes_the_build_beside_the_version(monkeypatch):
    monkeypatch.setattr(build, "gateway_build", lambda: "baseline-2026-12-03")
    database.init(SHIPPED_DB)
    server.publish_identity()
    assert database.read("GATEWAY_VERSION")[0] == fixgw.__version__
    assert database.read("GATEWAY_BUILD")[0] == "baseline-2026-12-03"


def test_a_database_from_before_the_key_still_publishes_the_version(monkeypatch):
    monkeypatch.setattr(build, "gateway_build", lambda: "baseline-2026-12-03")
    database.init(OLD_DB)
    assert "GATEWAY_BUILD" not in database.listkeys()
    server.publish_identity()           # no KeyError
    assert database.read("GATEWAY_VERSION")[0] == fixgw.__version__
