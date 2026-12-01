"""Replay bus.jsonl through the tessera plugin's own lamp() (fix-gateway dev).
Prints each change of the HDG, NAV, VS and ALT lamps beside the hook's steps.

    python3 lamps.py <fix-gateway checkout> <run dir>
"""
import json
import sys

sys.path.insert(0, sys.argv[1] + "/src")
# The module by file: the plugin package's __init__ needs pyserial.
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "tessera_autopilot", sys.argv[1] + "/src/fixgw/plugins/tessera/autopilot.py")
_ap = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ap)
Reading, lamp, STATE_KEYS = _ap.Reading, _ap.lamp, _ap.STATE_KEYS

d = sys.argv[2]
state = {}
rows = [json.loads(line) for line in open(d + "/bus.jsonl")]
steps = [json.loads(line) for line in open(d + "/steps.jsonl")]
for s in steps:
    extra = {k: v for k, v in s.items() if k not in ("t", "step", "bus")}
    rows.append({"t": s["t"], "step": s["step"], "extra": extra})
rows.sort(key=lambda r: r["t"])
t0 = steps[0]["t"]
last = None


def read(key):
    value, flags = state.get(key, ("", "01000"))
    value = {"True": True, "False": False}.get(value, value)
    # netfix flags: annunciate, old, bad, fail, secfail
    return (value, flags[0] == "1", flags[1] == "1", flags[2] == "1", flags[3] == "1")


for r in rows:
    if "step" in r:
        if r["step"] in ("press", "write") or r["step"][:2] in (
                "A1", "A2", "B1", "B2", "C0", "C1", "C2", "C3"):
            print("%7.1f  step  %s %s" % (r["t"] - t0, r["step"], r["extra"]))
        continue
    state[r["k"]] = (r["v"], r["f"])
    if r["k"] not in STATE_KEYS:
        continue
    lamps = {m: lamp(m, Reading(read)) for m in ("HDG", "NAV", "VS", "ALT")}
    if lamps != last:
        print("%7.1f  lamp  %s   (APLAT=%s APLATARM=%s APVERT=%s APVERTARM=%s)" % (
            r["t"] - t0, " ".join("%s:%s" % kv for kv in lamps.items()),
            state.get("APLAT", ("",))[0], state.get("APLATARM", ("",))[0],
            state.get("APVERT", ("",))[0], state.get("APVERTARM", ("",))[0]))
        last = lamps
