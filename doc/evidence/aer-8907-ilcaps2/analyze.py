"""ILCAPS2: summarize a probe run (keys.csv, gateway.jsonl, sitl.jsonl, events.json)."""
import csv, json, sys
d = sys.argv[1]
ev = json.load(open(d + "/events.json"))["events"]
print("events", [(e["event"], e["t"]) for e in ev])
rows = list(csv.DictReader(open(d + "/keys.csv")))
first = next(float(r["t"]) for r in rows if "AP" in r["APCAPS"].split(",") and r["APCAPS_old"] == "0")
after = [r for r in rows if float(r["t"]) >= first]
bad = [r for r in after if not ("AP" in r["APCAPS"].split(",") and r["APCAPS_old"] == "0")]
print("first offer %.1f; samples after it %d; not offering %d" % (first, len(after), len(bad)))
for r in bad[:12]:
    print("   ", r["t"], "paused", r["paused"], r["APCAPS"], r["ILCAPS_old"], r["ILENG_old"])
def gaps(f, kind=None):
    ts = [json.loads(l) for l in open(f)]
    ts = [x for x in ts if (kind is None or x.get("msg") == kind) and x["t"] >= first]
    g = [b["t"] - a["t"] for a, b in zip(ts, ts[1:])]
    return len(ts), round(max(g), 2), [(round(a["t"], 1), round(b["t"] - a["t"], 2)) for a, b in zip(ts, ts[1:]) if b["t"] - a["t"] > 1.3]
print("gateway heartbeats (n, max gap, gaps>1.3s)", gaps(d + "/gateway.jsonl"))
print("SITL heartbeats    (n, max gap, gaps>1.3s)", gaps(d + "/sitl.jsonl", "HEARTBEAT"))
att = [json.loads(l) for l in open(d + "/sitl.jsonl")]
att = [x for x in att if x.get("msg") == "ATTITUDE"]
for e in ev:
    if e["event"] == "pause":
        rel = next(x for x in ev if x["event"] == "release" and x["t"] > e["t"])
        a0 = min(att, key=lambda x: abs(x["t"] - e["t"]))
        a1 = min(att, key=lambda x: abs(x["t"] - rel["t"]))
        print("pause %.1f-%.1f: SITL clock %.1f s in %.1f s of wall (%.2fx)" % (
            e["t"], rel["t"], (a1["boot_ms"] - a0["boot_ms"]) / 1000, a1["t"] - a0["t"],
            (a1["boot_ms"] - a0["boot_ms"]) / 1000 / (a1["t"] - a0["t"])))
