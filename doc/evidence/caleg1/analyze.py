#!/usr/bin/env python3
"""CALEG1: the checks, from a run's bus record (RUN/fix.jsonl, 5 Hz).

    python analyze.py RUN        # prints the checks, writes RUN/summary.json

NAV coupled is APLAT GPS (NAV on the GPS). The CA ends where FPLACTLEG leaves
slot 5; its altitude is the bus ALT there, the engine's input. The turn is
the track's change over the minute after, and where it points against the
bearing to SANFI from the airplane's own position.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plan                                             # noqa: E402

ROUTE = plan.build()["route"]
CA_ALT = float(ROUTE[plan.CA_SLOT - 1]["alt"][1:])
SANFI = ROUTE[plan.CA_SLOT]
TURNED_DEG = 60.0


def num(r, k):
    try:
        return float(r.get(k))
    except (TypeError, ValueError):
        return None


def wrap180(d):
    return (d + 180.0) % 360.0 - 180.0


def bearing(lat1, lon1, lat2, lon2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def main(run):
    rows = [json.loads(line) for line in open(os.path.join(run, "fix.jsonl"))]
    t0 = rows[0]["t"]
    t = lambda r: round(r["t"] - t0, 1)                  # noqa: E731
    coupled = next((r for r in rows if r.get("APLAT") == "GPS"), None)
    end_i = next((i for i, r in enumerate(rows) if r.get("FPLACTLEG") not in (None, "0", str(plan.CA_SLOT))
                  and i > 0 and rows[i - 1].get("FPLACTLEG") == str(plan.CA_SLOT)), None)
    out = {"ca_alt": CA_ALT, "nav_coupled_s": t(coupled) if coupled else None}
    if end_i is None:
        out["ca_ended"] = None
    else:
        e, b = rows[end_i], rows[end_i - 1]
        out["ca_ended"] = {"s": t(e), "alt_bus": round(num(e, "ALT"), 1), "alt_bus_before": round(num(b, "ALT"), 1),
                           "short_ft": round(CA_ALT - num(e, "ALT"), 1), "vs_fpm": round(num(e, "VS")),
                           "apvert": e.get("APVERT"), "aplat": e.get("APLAT"), "msg": e.get("FPLMSG"),
                           "track": round(num(e, "TRACK"), 1)}
        reach = next((r for r in rows[end_i:] if num(r, "ALT") is not None and num(r, "ALT") >= CA_ALT), None)
        out["coded_alt_reached_after_end_s"] = round(t(reach) - t(e), 1) if reach else None
        trk0 = num(e, "TRACK")
        after = [r for r in rows[end_i:] if t(r) - t(e) <= 60.0 and num(r, "TRACK") is not None]
        turned = next((r for r in after if wrap180(num(r, "TRACK") - trk0) <= -TURNED_DEG), None)
        last = after[-1]
        to_sanfi = bearing(num(last, "LAT"), num(last, "LONG"), SANFI["lat"], SANFI["lon"])
        out["turn"] = {"left_%d_deg_after_s" % TURNED_DEG: round(t(turned) - t(e), 1) if turned else None,
                       "bank_min_deg": round(min(num(r, "ROLL") for r in after if num(r, "ROLL") is not None), 1),
                       "track_60s": round(num(last, "TRACK"), 1),
                       "bearing_to_sanfi_60s": round(to_sanfi, 1),
                       "track_minus_bearing_60s": round(wrap180(num(last, "TRACK") - to_sanfi), 1),
                       "fplturn": sorted({r.get("FPLTURN") for r in after if r.get("FPLTURN")}),
                       "aplat": sorted({r.get("APLAT") for r in after if r.get("APLAT")})}
    msgs = sorted({r.get("APMSG") for r in rows if r.get("APMSG")})
    out["apmsgs"] = msgs
    out["disconnects"] = sorted({r.get("APDISCSRC") for r in rows if r.get("APDISCSRC")})
    ok = bool(coupled and out["ca_ended"] and out["ca_ended"]["short_ft"] <= 20.0
              and out["turn"]["left_%d_deg_after_s" % TURNED_DEG] is not None)
    out["result"] = "PASS" if ok else "FAIL"
    with open(os.path.join(run, "summary.json"), "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps(out, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
