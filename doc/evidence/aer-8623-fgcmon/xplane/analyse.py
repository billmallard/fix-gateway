"""FGCMON X-Plane session: the results table from a run directory.

    python3 analyse.py <run dir>  > <run dir>/results.md

Reads summary.json (the steps), trips.jsonl (every verdict, APMSG and AP CAS
change, with its phase), weather.jsonl (the read-back and the normal load
factor's min and max each second) and keys.csv (the bus at 5 Hz). Stdlib only.
"""
import csv
import json
import os
import sys

D = sys.argv[1]


def jl(name):
    p = os.path.join(D, name)
    if not os.path.exists(p):
        return []
    return [json.loads(x) for x in open(p) if x.strip()]


summary = json.load(open(os.path.join(D, "summary.json")))
trips = jl("trips.jsonl")
wx = jl("weather.jsonl")
rows = list(csv.DictReader(open(os.path.join(D, "keys.csv"))))

print("## Steps\n")
print("| t (s) | Step | Result | Measured |")
print("|---|---|---|---|")
for s in summary["steps"]:
    kw = {k: v for k, v in s.items() if k not in ("name", "ok", "t")}
    print("| %s | %s | %s | %s |" % (s["t"], s["name"], "pass" if s["ok"] else "**FAIL**",
                                    json.dumps(kw)[:300].replace("|", "/")))

ev = {e["name"]: e["t"] for e in summary.get("events", [])}
t0 = ev.get("soak starts")
plant_ts = [e["t"] for e in summary.get("events", []) if e["name"] == "plant"]
t1 = plant_ts[0] if plant_ts else None
print("\n## The soak\n")
if t0 is None:
    print("No soak recorded.")
else:
    soak = [r for r in rows if t0 <= float(r["t"]) < (t1 or 1e9)]
    n = len(soak) or 1

    def share(key, val):
        return 100.0 * sum(1 for r in soak if r[key] == val) / n

    eng = share("APENG", "True")
    print("From t = %.0f s to the first plant at %s s: %.1f min, the autopilot engaged %.1f%% of it."
          % (t0, t1, ((t1 or float(soak[-1]["t"])) - t0) / 60.0, eng))
    print("\n| Lateral mode | share | Vertical mode | share |")
    print("|---|---|---|---|")
    lat = sorted({r["APLAT"] for r in soak})
    vert = sorted({r["APVERT"] for r in soak})
    for i in range(max(len(lat), len(vert))):
        a = lat[i] if i < len(lat) else ""
        b = vert[i] if i < len(vert) else ""
        print("| %s | %s | %s | %s |" % (a or "-", "%.1f%%" % share("APLAT", a) if a else "",
                                         b or "-", "%.1f%%" % share("APVERT", b) if b else ""))

    def fl(r, k):
        try:
            return float(r[k])
        except (ValueError, KeyError):
            return None

    banks = [abs(fl(r, "ROLL")) for r in soak if fl(r, "ROLL") is not None]
    if banks:
        print("\nBank: max %.1f deg." % max(banks))
    miscmp = [abs(fl(r, "ROLL") - fl(r, "ILAROLL")) for r in soak
              if fl(r, "ROLL") is not None and fl(r, "ILAROLL") is not None]
    if miscmp:
        miscmp.sort()
        print("EFIS bank against the inner loop's own: median %.2f deg, 99th percentile %.2f, max %.2f"
              " (AP MISCOMPARE needs 5 deg for 2 s)." % (
                  miscmp[len(miscmp) // 2], miscmp[int(len(miscmp) * 0.99)], miscmp[-1]))
    w = [x for x in wx if t0 <= x["t"] < (t1 or 1e9)]
    if w:
        spread = sorted(x["g_max"] - x["g_min"] for x in w if x.get("g_max", -9) > -9)
        last = w[-1]
        print("\nWeather read back at the end of the soak: region turbulence %s (layer 0), %s (layer 4);"
              " aircraft turbulence %s; region wind %s m/s from %s; aircraft wind %s kt;"
              " weather_source %s, change_mode %s." % (
                  last.get("rturb0"), last.get("rturb4"), last.get("aturb0"), last.get("rwind0_ms"),
                  last.get("rdir0"), last.get("awind0_kt"), last.get("wx_source"),
                  last.get("change_mode")))
        if spread:
            print("Normal load factor, spread within each second: median %.3f g, 90th percentile %.3f g,"
                  " max %.3f g (%d s)." % (spread[len(spread) // 2], spread[int(len(spread) * 0.9)],
                                         spread[-1], len(spread)))

print("\n## Every verdict, APMSG and AP CAS change\n")
print("| t (s) | UTC | phase | key | value | bank | VS | lat / vert |")
print("|---|---|---|---|---|---|---|---|")
for t in trips:
    print("| %s | %s | %s | %s | %s | %s | %s | %s / %s |" % (
        t["t"], t["utc"], t["phase"], t["key"], json.dumps(t["value"]).replace("|", "/")[:120],
        t["roll"], t["vs"], t["aplat"], t["apvert"]))
soak_trips = [t for t in trips if t["phase"] == "soak" and t["key"] in
              ("APMISTRK", "APMISCMP", "APLIMIT", "CAS") and t["value"]]
print("\n**Trips in the soak: %d.**" % len(soak_trips))
