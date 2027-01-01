"""Lay each bench overlay over the shipped connection file with the gateway's
own loader and compare the result with the bench's hand-edited file as it ran
on 2026-12-21 (bench-active/). Run from the repo root: python3 doc/evidence/aer-8626-cfgovl1/compare.py"""

import os
import shutil
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "src"))
from fixgw import cfg  # noqa: E402


def diff(merged, active, path=""):
    out = []
    for k in sorted(set(merged) | set(active), key=str):
        if k not in merged:
            out.append(f"only in the bench file: {path}{k} = {active[k]!r}")
        elif k not in active:
            out.append(f"only in shipped + overlay: {path}{k} = {merged[k]!r}")
        elif isinstance(merged[k], dict) and isinstance(active[k], dict):
            out += diff(merged[k], active[k], f"{path}{k}.")
        elif merged[k] != active[k]:
            out.append(f"differs: {path}{k}: {merged[k]!r} vs bench {active[k]!r}")
    return out


for name in ("xplane", "tessera"):
    d = tempfile.mkdtemp()
    shutil.copy(os.path.join(HERE, "..", "..", "..", "src/fixgw/config/connections", name + ".yaml"), d)
    shutil.copy(os.path.join(HERE, "bench-overlays", name + ".yaml.custom"), d)
    merged = cfg.from_yaml(os.path.join(d, name + ".yaml"))
    with open(os.path.join(HERE, "bench-active", name + ".yaml")) as f:
        active = yaml.safe_load(f)
    print(f"{name}: lists replaced whole: {cfg.applied_overlays[-1][1] or 'none'}")
    print("\n".join("  " + line for line in diff(merged, active)) or "  identical")
