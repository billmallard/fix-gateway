#!/usr/bin/env python3
# TFCNET1 spike (AER-8412): summarise a measure_latency.py run.
#
#   python3 analyse_latency.py run1.jsonl [more.jsonl ...] > latency_summary.txt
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
# Local receiver (TFCNET6, AER-8759): when the run holds "gdl90" records
# (measure_latency.py --gdl90-port), each new, non-extrapolated ADS-B position
# a local receiver reported is placed on adsb.fi's track of the same ICAO
# address (aircraft above 100 kt, within 0.2 nm of the track):
#   hop        adsb.fi's stamp for that place - the local receive time.  The
#              aircraft -> feeder -> aggregator hop, less the receiver's own
#              delay.  Stratux sends each target once a second, so a local
#              stamp can trail the radio by up to one send period ("local
#              update" gives it), and the true hop is that much longer.
#   behind     receive time of the first adsb.fi response reaching that place
#              - the local receive time: how far internet traffic trails the
#              receiver at the gateway, poll and round trip included.

import collections
import importlib.util
import json
import math
import os
import sys

ADSB_ICAO = 0  # GDL90 address type: ADS-B with an ICAO address (G§3.5.1.2)


def load_gdl90():
    """fixgw's own GDL90 decoder, from the checkout this script sits in, else
    from fixgw on the path."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "..", "..", "..", "src", "fixgw", "plugins", "stratux", "gdl90.py")
    if os.path.exists(path):
        spec = importlib.util.spec_from_file_location("tfcnet_gdl90", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    from fixgw.plugins.stratux import gdl90

    return gdl90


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


def time_on_track(a, lat, lon):
    """(distance nm, time) where the track a, sorted (time, (lat, lon, ...))
    pairs, passes nearest to (lat, lon): the ref positions bracketing this
    point in space, projected onto each ref segment, keeping the nearest."""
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
    return best


def local_positions(recs, gdl90):
    """From the "gdl90" records: per ICAO hex, {local receive time: (lat,
    lon, gs, trk)} for each new position (a Stratux repeats the last one every
    second), and a Counter of the reports left out and why."""
    tr = collections.defaultdict(dict)
    last = {}
    skipped = collections.Counter()
    for r in sorted(recs, key=lambda r: r["t_recv"]):
        for msg in gdl90.decode_datagram(bytes.fromhex(r["hex"])):
            if msg[0] != gdl90.TRAFFIC:
                continue
            rep = gdl90.parse_report(msg)
            if rep is None:
                skipped["short"] += 1
                continue
            if rep.atype != ADSB_ICAO:
                skipped["not ADS-B ICAO"] += 1
                continue
            if rep.pos_bad:
                skipped["no position"] += 1
                continue
            if rep.extrapolated:
                skipped["extrapolated"] += 1
                continue
            hexid = "{:06x}".format(rep.address)
            pos = (rep.lat, rep.lon)
            if last.get(hexid) == pos:
                skipped["repeat"] += 1
                continue
            last[hexid] = pos
            tr[hexid][r["t_recv"]] = (
                rep.lat,
                rep.lon,
                None if rep.gs_bad else rep.gs,
                None if rep.trk_bad else rep.trk,
            )
    return tr, skipped


def local_vs_aggregator(local, ref, arrivals):
    """hop and behind (see the header) for every local position that lands on
    the ref track.  arrivals: per hex, sorted (position time, receive time)."""
    hops, behind = [], []
    for hexid in set(local) & set(ref):
        a = sorted(ref[hexid].items())
        arr = arrivals[hexid]
        for t, (lat, lon, gs, _trk) in sorted(local[hexid].items()):
            if not gs or gs < 100:
                continue
            best = time_on_track(a, lat, lon)
            if not best or best[0] >= 0.2:
                continue
            hops.append(best[1] - t)
            first = [tr for pt, tr in arr if pt >= best[1]]
            if first:
                behind.append(min(first) - t)
    return hops, behind


def main(paths):
    gdl90_recs = []
    recs = []
    for path in paths:
        with open(path) as f:
            for line in f:
                r = json.loads(line)
                (gdl90_recs if r["provider"] == "gdl90" else recs).append(r)
    path = ", ".join(os.path.basename(p) for p in paths)
    by = collections.defaultdict(list)
    for r in recs:
        by[r["provider"]].append(r)
    tracks = {}
    print("source file: {} ({} records)".format(path, len(recs)))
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
                best = time_on_track(a, lat, lon)
                if best and best[0] < 0.2:  # within 0.2 nm of the ref track
                    lags.append(t - best[1])
        print("  {} vs {}: aircraft in both {}".format(other, ref, len(common)))
        print(row("lag", lags))

    if not gdl90_recs:
        return
    print("\nlocal receiver (gdl90): {} datagrams".format(len(gdl90_recs)))
    local, skipped = local_positions(gdl90_recs, load_gdl90())
    upd = []
    for pts in local.values():
        ts = sorted(pts)
        upd += [b - a for a, b in zip(ts, ts[1:])]
    print("  new ADS-B positions: {}, from {} aircraft".format(
        sum(len(p) for p in local.values()), len(local)))
    print("  reports left out: {}".format(dict(sorted(skipped.items()))))
    print(row("update", upd))
    print("\nlocal receiver vs {} (aircraft > 100 kt):".format(ref))
    if ref not in tracks:
        print("  no {} records".format(ref))
        return
    arrivals = collections.defaultdict(list)
    for r in by[ref]:
        if r.get("status") == 200 and "body" in r:
            for hexid, pt, *_ in positions(r):
                arrivals[hexid].append((pt, r["t_recv"]))
    for v in arrivals.values():
        v.sort()
    hops, behind = local_vs_aggregator(local, tracks[ref], arrivals)
    print("  aircraft in both {}".format(len(set(local) & set(tracks[ref]))))
    print(row("hop", hops))
    print(row("behind", behind))


if __name__ == "__main__":
    main(sys.argv[1:])
