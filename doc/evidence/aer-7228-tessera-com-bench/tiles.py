#!/usr/bin/env python3
"""Replay bus.jsonl through the shipped COM1 page (plugins/tessera/page.py)
and print what each key showed at every step of steps.jsonl.

    python3 tiles.py <fix-gateway checkout> <run dir> > <run dir>/tiles.txt
"""
import json, os, sys

fgw, run = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(fgw, "src"))
from fixgw.plugins.tessera.page import Page  # noqa: E402

page = Page.load(os.path.join(fgw, "src/fixgw/config/tessera/com_1.yaml"))
rows = [json.loads(l) for l in open(os.path.join(run, "bus.jsonl"))]
steps = [json.loads(l) for l in open(os.path.join(run, "steps.jsonl"))]
TYPES = {"COMACTFREQ1": float, "COMSTDFREQ1": float, "COMACTTX1": bool,
         "COMACTRX1": bool, "COMSTDRX1": bool, "COMRXVOL1": float, "COMSQUELCH1": float}

for st in steps:
    if not st["step"].startswith(("PASS", "FAIL", "start frequencies")):
        continue
    state = {}
    for r in rows:
        if r["t"] > st["t"]:
            break
        state[r["k"]] = r

    def read(key):
        r = state.get(key)
        if r is None:
            return (0, False, True, False, False, False)
        f = r["f"]
        v = r["v"]
        cast = TYPES.get(key)
        if cast is bool:
            v = v == "True"
        elif cast is float:
            v = float(v)
        return (v, f[0:1] == "1", f[1:2] == "1", f[2:3] == "1", f[3:4] == "1", False)

    tiles = {t["label"]: t.get("gauge", {}).get("t", t.get("icon")) for t in page.buttons(read)}
    print("%-34s ACTIVE %-8s STANDBY %-8s ACTIVE NAME %r" % (
        st["step"][:34], tiles.get("ACTIVE"), tiles.get("STANDBY"), tiles.get("ACTIVE NAME")))
