#  SPDX-License-Identifier: GPL-2.0-or-later
"""Fold ``nuisance.py`` outputs into the false-alarm tables of the TAWS2
record: alerts per case kind and variant, and per case.

    python3 summarize.py out1.json [out2.json ...] [--md table.md]
"""

import argparse
import json
from collections import OrderedDict, defaultdict

KINDS = ["pattern", "circling", "low approach", "valley", "level-off", "approach", "recording"]


def clean(name):
    return name.replace('("# ', "(").replace('")', ")")


def load(paths):
    cases = OrderedDict()
    for p in paths:
        d = json.load(open(p))
        for c in d["cases"]:
            rec = cases.setdefault(clean(c["name"]), dict(kind=c["kind"], duration_s=c["duration_s"],
                                                   flown_clear_ft=c["flown_clear_ft"], results={}))
            rec["results"].update(c["results"])
    return cases


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json", nargs="+")
    ap.add_argument("--md")
    ap.add_argument("--variants")
    ap.add_argument("--compact", help="write per case, per variant counts (events for base only) here")
    args = ap.parse_args()
    cases = load(args.json)
    variants = args.variants.split(",") if args.variants else sorted(
        {v for c in cases.values() for v in c["results"]}, key=lambda v: (v != "base", v))
    lines = []
    lines.append("| Kind | Cases | Hours | " + " | ".join(variants) + " |")
    lines.append("|---|---|---|" + "---|" * len(variants))
    tot = defaultdict(lambda: [0, 0, 0])
    for kind in KINDS:
        cs = [c for c in cases.values() if c["kind"] == kind]
        if not cs:
            continue
        hours = sum(c["duration_s"] for c in cs) / 3600.0
        cells = []
        for v in variants:
            n_c = sum(c["results"][v]["cautions"] for c in cs if v in c["results"])
            n_w = sum(c["results"][v]["warnings"] for c in cs if v in c["results"])
            hit = sum(1 for c in cs if v in c["results"] and (c["results"][v]["cautions"] + c["results"][v]["warnings"]))
            tot[v][0] += n_c
            tot[v][1] += n_w
            tot[v][2] += hit
            cells.append("%d / %d (%d)" % (n_c, n_w, hit))
        lines.append("| %s | %d | %.1f | %s |" % (kind, len(cs), hours, " | ".join(cells)))
    allh = sum(c["duration_s"] for c in cases.values()) / 3600.0
    lines.append("| **all** | %d | %.1f | %s |" % (len(cases), allh, " | ".join(
        "**%d / %d (%d)**" % tuple(tot[v]) for v in variants)))
    lines.append("")
    lines.append("Cell: caution events / warning events (cases with any alert).  An event is an alert "
                 "with no 5 s gap; its level is the highest it reached.")
    lines.append("")
    lines.append("| Kind | " + " | ".join(variants) + " | Unavailable (base) |")
    lines.append("|---|" + "---|" * (len(variants) + 1))
    for kind in KINDS:
        cs = [c for c in cases.values() if c["kind"] == kind]
        if not cs:
            continue
        secs = sum(c["duration_s"] for c in cs)
        cells = []
        for v in variants:
            a = sum((c["results"][v].get("caution_s") or 0) + (c["results"][v].get("warning_s") or 0)
                    for c in cs if v in c["results"])
            cells.append("%.1f %%" % (100.0 * a / secs))
        un = sum(0.25 * c["results"]["base"]["unavailable"] for c in cs if "base" in c["results"])
        lines.append("| %s | %s | %.1f %% |" % (kind, " | ".join(cells), 100.0 * un / secs))
    lines.append("")
    lines.append("Cell: share of the flying time with a caution or warning showing.  Unavailable: share "
                 "with unknown terrain in the search.")
    lines.append("")
    lines.append("| Case | Flown clearance, ft | " + " | ".join(variants) + " |")
    lines.append("|---|---|" + "---|" * len(variants))
    for name, c in cases.items():
        cells = []
        for v in variants:
            r = c["results"].get(v)
            cells.append("-" if r is None else ("%d/%d" % (r["cautions"], r["warnings"])
                                                if r["cautions"] + r["warnings"] else "0"))
        lines.append("| %s | %s | %s |" % (name, c["flown_clear_ft"], " | ".join(cells)))
    text = "\n".join(lines)
    print(text)
    if args.md:
        open(args.md, "w").write(text + "\n")
    if args.compact:
        out = OrderedDict()
        for name, c in cases.items():
            res = OrderedDict()
            for v, r in c["results"].items():
                keep = dict(cautions=r["cautions"], warnings=r["warnings"], caution_s=r.get("caution_s"),
                            warning_s=r.get("warning_s"), unavailable_s=0.25 * r["unavailable"],
                            ticks=r["ticks"], cost_ms=r["cost_ms"], ended=r.get("ended"))
                if v in ("base", "base+obst"):
                    keep["events"] = r["events"]
                res[v] = keep
            out[name] = dict(kind=c["kind"], duration_s=c["duration_s"], flown_clear_ft=c["flown_clear_ft"],
                             results=res)
        with open(args.compact, "w") as f:
            json.dump(out, f, indent=0)


if __name__ == "__main__":
    main()
