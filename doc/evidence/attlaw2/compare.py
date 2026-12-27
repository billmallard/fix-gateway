#!/usr/bin/env python3
"""ATTLAW2: the LVL-from-45-deg rows of one or more runs, from truth (20 Hz,
``truth.jsonl[.gz]``, tagged with the step) and the bus (``fix.jsonl[.gz]``).

    python3 compare.py RUN [RUN ...] > table.md

For the step ``lvl45``, from LVL's press (the first truth row tagged so):
the start; the most normal load factor (X-Plane's ``g_nrml``) while the bank
is past 30 deg, and overall in the first 30 s; the height lost to the lowest
point; the time to level (geometric VS under 150 fpm and bank under 3 deg);
the highest VS after the press; and every APMSG and ILMSG the bus showed.
"""
import gzip
import json
import os
import sys

FPM = 196.850394


def rows(run, name):
    for path in (os.path.join(run, name + ".gz"), os.path.join(run, name)):
        if os.path.exists(path):
            with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
                return [json.loads(line) for line in f if line.strip()]
    return []


def lvl45(run):
    truth = [r for r in rows(run, "truth.jsonl") if "roll" in r]
    step = [r for r in truth if r.get("step") == "lvl45"]
    if not step:
        return None
    t0 = step[0]["t"]
    after = [r for r in truth if t0 <= r["t"] <= t0 + 60.0]
    start = step[0]
    banked = [r["g_nrml"] for r in after if abs(r["roll"]) > 30.0 and "g_nrml" in r]
    first30 = [r["g_nrml"] for r in after if r["t"] <= t0 + 30.0 and "g_nrml" in r]
    low = min(r["alt"] for r in after)
    level = next((r["t"] - t0 for r in after
                  if abs(r["vy_ms"] * FPM) < 150.0 and abs(r["roll"]) < 3.0), None)
    bus = [r for r in rows(run, "fix.jsonl") if t0 - 1.0 <= r["t"] <= t0 + 60.0]
    said = []
    for r in bus:
        for k in ("APMSG", "ILMSG"):
            text = r.get(k)
            if text and (k, text) not in said:
                said.append((k, text))
    return {
        "from": "bank %.1f, pitch %.1f, %.0f fpm, %.0f KIAS, %.2f g" % (
            start["roll"], start["pitch"], start["vy_ms"] * FPM, start["ias"], start.get("g_nrml", float("nan"))),
        "g banked": "%.2f" % max(banked) if banked else "n/a (under 30 deg at the press)",
        "g 30 s": "%.2f / %.2f" % (min(first30), max(first30)) if first30 else "n/a",
        "lost": "%.0f ft" % (start["alt"] - low),
        "level": "%.1f s" % level if level is not None else "not within 60 s",
        "peak VS": "%+.0f fpm" % max(r["vy_ms"] * FPM for r in after),
        "said": "; ".join("%s %s" % kv for kv in said) or "nothing",
    }


def main():
    runs = sys.argv[1:]
    got = [(os.path.basename(os.path.normpath(r)), lvl45(r)) for r in runs]
    keys = ("from", "g banked", "g 30 s", "lost", "level", "peak VS", "said")
    print("| | " + " | ".join(name for name, _ in got) + " |")
    print("|---|" + "---|" * len(got))
    for k in keys:
        print("| %s | %s |" % (k, " | ".join((g or {}).get(k, "no lvl45 step") for _n, g in got)))


if __name__ == "__main__":
    main()
