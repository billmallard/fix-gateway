#!/usr/bin/env python3
# TFCNET1 spike (AER-8412): summarise a measure_latency.py run.
#
#   python3 analyse_latency.py run1.jsonl > latency_summary.txt
#
# Per provider:
#   rtt        local receive - local send, one HTTP request
#   snapshot   local receive - the response's own time stamp (readsb "now",
#              OpenSky "time"): how old the snapshot is when it arrives
#   pos_age    local receive - the time of each aircraft's position, in the
#              provider's clock (readsb: now - seen_pos; OpenSky:
#              time_position).  This is the age of a position on arrival at
#              the gateway, measured from when the AGGREGATOR got it.  The hop
#              before that (aircraft -> feeder -> aggregator) is not in it.
#   update     interval between successive distinct position times of one
#              aircraft, as seen through the polls
# Cross-provider:
#   lag        for an aircraft both providers carry, the time shift that puts
#              one provider's position onto the other's track (aircraft above
#              100 kt).  Positive: the second provider stamps a position later
#              than the first saw the aircraft there.

import collections
import json
import math
import os
import sys


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p / 100.0
    f, c = math.floor(k), math.ceil(k)
    return xs[f] if f == c else xs[f] + (xs[c] - xs[f]) * (k - f)


def row(name, xs, unit="s"):
    if not xs:
        return "  {:<10} n=0".format(name)
    return "  {:<10} n={:<6d} p5={:6.2f} p50={:6.2f} p95={:6.2f} max={:6.2f} {}".format(
        name, len(xs), pct(xs, 5), pct(xs, 50), pct(xs, 95), max(xs), unit
    )


def positions(rec):
    """(hex, pos_time, lat, lon, gs_kt, kind) for every positioned aircraft."""
    b = rec["body"]
    out = []
    if rec["provider"] == "opensky":
        for s in b.get("states") or []:
            if s[5] is None or s[6] is None or s[3] is None:
                continue
            gs = s[9] * 1.943844 if s[9] is not None else None
            kind = {0: "adsb", 1: "asterix", 2: "mlat", 3: "flarm"}.get(s[16], "?")
            out.append((s[0].lower(), float(s[3]), s[6], s[5], gs, kind, s[10]))
    else:
        now = float(b["now"])
        if now > 1e11:  # adsb.lol stamps in ms
            now /= 1000.0
        for a in b.get("ac") or b.get("aircraft") or []:
            if "lat" not in a or "seen_pos" not in a:
                continue
            out.append(
                (
                    a["hex"].lower(),
                    now - float(a["seen_pos"]),
                    a["lat"],
                    a["lon"],
                    a.get("gs"),
                    a.get("type", "?"),
                    a.get("track"),
                )
            )
    return out


def snapshot_time(rec):
    b = rec["body"]
    t = float(b["time"] if rec["provider"] == "opensky" else b["now"])
    return t / 1000.0 if t > 1e11 else t


def dead_reckoning(tr):
    """Position error after dt s, holding the old position versus projecting
    it along its own track and speed (aircraft above 100 kt)."""
    for lo, hi in ((1.5, 2.5), (4.0, 6.0), (9.0, 11.0)):
        hold, dr = [], []
        for pts in tr.values():
            ts = sorted(pts)
            for i, t in enumerate(ts):
                lat, lon, gs, trk = pts[t]
                if not gs or gs < 100 or trk is None:
                    continue
                for t2 in ts[i + 1:]:
                    if t2 - t > hi:
                        break
                    if t2 - t < lo:
                        continue
                    lat2, lon2 = pts[t2][:2]
                    k = math.cos(math.radians(lat))
                    d = gs * (t2 - t) / 3600.0 / 60.0
                    plat = lat + d * math.cos(math.radians(trk))
                    plon = lon + d * math.sin(math.radians(trk)) / k
                    hold.append(math.hypot(lat2 - lat, (lon2 - lon) * k) * 60.0)
                    dr.append(math.hypot(lat2 - plat, (lon2 - plon) * k) * 60.0)
                    break
        print("  dt {:>4.1f}-{:<4.1f}s  hold p50={:.3f} p95={:.3f} nm   "
              "dead-reckoned p50={:.3f} p95={:.3f} nm  (n={})".format(
                  lo, hi, pct(hold, 50), pct(hold, 95), pct(dr, 50), pct(dr, 95),
                  len(dr)))


def main(path):
    recs = [json.loads(line) for line in open(path)]
    by = collections.defaultdict(list)
    for r in recs:
        by[r["provider"]].append(r)
    tracks = {}
    print("source file: {} ({} records)".format(os.path.basename(path), len(recs)))
    t0 = min(r["t_send"] for r in recs)
    t1 = max(r["t_recv"] for r in recs)
    print("span: {:.0f} s".format(t1 - t0))
    for prov in sorted(by):
        rs = by[prov]
        ok = [r for r in rs if r.get("status") == 200 and "body" in r]
        fails = collections.Counter(
            str(r.get("status", r.get("error", "?")))[:60] for r in rs if r not in ok
        )
        print("\n{}: {} requests, {} ok, failures {}".format(
            prov, len(rs), len(ok), dict(fails)))
        last_rl = [r.get("ratelimit") for r in rs if r.get("ratelimit")]
        if last_rl:
            print("  rate-limit headers (last): {}".format(last_rl[-1]))
        rtt = [r["t_recv"] - r["t_send"] for r in ok]
        snap = [r["t_recv"] - snapshot_time(r) for r in ok]
        ages, kinds, counts = [], collections.Counter(), []
        tr = collections.defaultdict(dict)
        for r in ok:
            ps = positions(r)
            counts.append(len(ps))
            for hexid, pt, lat, lon, gs, kind, trk in ps:
                ages.append(r["t_recv"] - pt)
                kinds[kind] += 1
                tr[hexid][round(pt, 3)] = (lat, lon, gs, trk)
        tracks[prov] = tr
        upd = []
        for hexid, pts in tr.items():
            ts = sorted(pts)
            upd += [b - a for a, b in zip(ts, ts[1:])]
        print(row("rtt", rtt))
        print(row("snapshot", snap))
        print(row("pos_age", ages))
        print(row("update", upd))
        print("  aircraft per response: p50={:.0f} max={}".format(
            pct(counts, 50), max(counts) if counts else 0))
        tot = sum(kinds.values()) or 1
        print("  position kinds: " + ", ".join(
            "{} {:.1%}".format(k, v / tot) for k, v in kinds.most_common()))
        print("  distinct aircraft: {}".format(len(tr)))
        n = len(ages) or 1
        print("  pos_age over 2/3/6/10 s: " + ", ".join(
            "{:.1%}".format(sum(1 for x in ages if x > lim) / n) for lim in (2, 3, 6, 10)))
        dead_reckoning(tr)

    print("\ncross-provider lag (aircraft > 100 kt):")
    ref = "adsbfi"
    for other in sorted(tracks):
        if other == ref or ref not in tracks:
            continue
        lags = []
        common = set(tracks[ref]) & set(tracks[other])
        for hexid in common:
            a = sorted(tracks[ref][hexid].items())
            for t, (lat, lon, gs, _trk) in sorted(tracks[other][hexid].items()):
                if not gs or gs < 100:
                    continue
                # the ref positions bracketing this point in space: project
                # onto each ref segment and keep the nearest
                best = None
                for (ta, pa), (tb, pb) in zip(a, a[1:]):
                    if tb - ta > 20:
                        continue
                    k = math.cos(math.radians(pa[0]))
                    ax, ay = pa[1] * k, pa[0]
                    bx, by_ = pb[1] * k, pb[0]
                    px, py = lon * k, lat
                    dx, dy = bx - ax, by_ - ay
                    L2 = dx * dx + dy * dy
                    if L2 == 0:
                        continue
                    u = ((px - ax) * dx + (py - ay) * dy) / L2
                    if u < -0.2 or u > 1.2:
                        continue
                    qx, qy = ax + u * dx, ay + u * dy
                    d = math.hypot(px - qx, py - qy) * 60.0
                    if best is None or d < best[0]:
                        best = (d, ta + u * (tb - ta))
                if best and best[0] < 0.2:  # within 0.2 nm of the ref track
                    lags.append(t - best[1])
        print("  {} vs {}: aircraft in both {}".format(other, ref, len(common)))
        print(row("lag", lags))


if __name__ == "__main__":
    main(sys.argv[1])
