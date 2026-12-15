#  SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for tools/check_windows_names.py (TESS6e): which names Windows takes for
a device, and the exit code on a planted file in a scratch git repo. No Qt."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_windows_names", _ROOT / "tools" / "check_windows_names.py"
)
cwn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cwn)


@pytest.mark.parametrize(
    "path",
    [
        "nul.yaml",
        "NUL",
        "src/fixgw/config/tessera/com1.yaml",
        "a/Com9.tar.gz",
        "lpt0.txt",
        "aux/readme.md",
        "doc/con .md",
        "x/prn",
        "com¹.yaml",
    ],
)
def test_a_reserved_part_is_a_hit(path):
    assert cwn.reserved([path]) == [path]


@pytest.mark.parametrize(
    "path",
    [
        "src/fixgw/config/tessera/com_1.yaml",
        "src/fixgw/config/tessera/com.yaml",
        "com10.yaml",
        "console.py",
        "nullwp.py",
        "auxiliary/aux_bus.yaml",
        "lpt.yaml",
        "doc/com_radio.md",
    ],
)
def test_a_name_that_only_starts_like_one_is_not(path):
    assert cwn.reserved([path]) == []


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def test_a_planted_nul_yaml_fails_and_its_removal_passes(tmp_path, capsys):
    _git(tmp_path, "init", "-q")
    (tmp_path / "ok.yaml").write_text("a: 1\n")
    (tmp_path / "nul.yaml").write_text("a: 1\n")
    _git(tmp_path, "add", "ok.yaml", "nul.yaml")
    assert cwn.main(cwd=tmp_path) == 1
    assert "nul.yaml: a Windows reserved device name" in capsys.readouterr().out
    _git(tmp_path, "rm", "-q", "--cached", "nul.yaml")
    assert cwn.main(cwd=tmp_path) == 0


def test_this_tree_has_none():
    assert cwn.reserved(cwn.tracked(cwd=_ROOT)) == []
