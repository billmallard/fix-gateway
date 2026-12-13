#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The build this gateway runs (BRF15, AER-7821), published once at start-up
#  as GATEWAY_BUILD beside GATEWAY_VERSION. pyEfis shows it on its About
#  screen and writes it to its startup log, so a service history can record
#  the configuration of each installation. Nothing here leaves the device.
#
#  The form matches pyEfis's own build line (pyefis.build_identity):
#    baseline-YYYY-MM-DD    the baseline tag at the installed commit (the
#                           latest cut when several share it)
#    commit <12 hex>        no baseline tag at that commit
#    ... (modified)         a tracked file differs from the commit: a
#                           patch-deployed tree is not that commit
#    ""                     neither a git checkout nor a git install
#  First the git checkout this file is tracked in (the benches run one), then
#  the PEP 610 direct_url.json pip writes for an install from a git URL.
#  Never raises.

import json
import re
import subprocess
from pathlib import Path

BASELINE_TAG = "baseline-*"
_BASELINE_RE = re.compile(r"baseline-\d{4}-\d{2}-\d{2}(-\d+)?")
_SHA_RE = re.compile(r"[0-9a-f]{40}")
SHORT_SHA = 12


def _git(cwd, *args):
    """stdout of ``git -C cwd args``, or None on any failure."""
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _baseline_sort_key(tag):
    # baseline-2026-11-30-2 is the second cut of that day: after the first.
    m = _BASELINE_RE.fullmatch(tag)
    return (tag[:19], int(m.group(1)[1:]) if m and m.group(1) else 1)


def git_build(module_file):
    """The build of the git checkout ``module_file`` is tracked in, or None
    (an installed copy, even one inside some other checkout; no git)."""
    path = Path(module_file).resolve()
    here = path.parent
    if _git(here, "ls-files", "--error-unmatch", path.name) is None:
        return None
    sha = _git(here, "rev-parse", "HEAD")
    if not sha or not _SHA_RE.fullmatch(sha):
        return None
    tags = [t for t in (_git(here, "tag", "--points-at", "HEAD",
                             "--list", BASELINE_TAG) or "").split()
            if _BASELINE_RE.fullmatch(t)]
    build = (max(tags, key=_baseline_sort_key) if tags
             else f"commit {sha[:SHORT_SHA]}")
    dirty = _git(here, "status", "--porcelain", "--untracked-files=no")
    if dirty is None or dirty:
        build += " (modified)"
    return build


def installed_build(dist_name):
    """The commit pip recorded for an install from a git URL, or None. A
    requested revision that is a baseline tag is reported as the tag."""
    try:
        from importlib import metadata
        raw = metadata.distribution(dist_name).read_text("direct_url.json")
        info = json.loads(raw).get("vcs_info") if raw else None
    except Exception:
        return None
    if not isinstance(info, dict):
        return None
    rev, sha = info.get("requested_revision"), info.get("commit_id")
    if isinstance(rev, str) and _BASELINE_RE.fullmatch(rev):
        return rev
    if isinstance(sha, str) and _SHA_RE.fullmatch(sha):
        return f"commit {sha[:SHORT_SHA]}"
    return None


def gateway_build():
    """GATEWAY_BUILD's value: this gateway's build, or "" when unknown."""
    import fixgw
    return git_build(fixgw.__file__) or installed_build("fixgw") or ""
