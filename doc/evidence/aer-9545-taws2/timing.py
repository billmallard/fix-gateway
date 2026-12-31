#  SPDX-License-Identifier: GPL-2.0-or-later
"""Time one prototype update at 4 Hz on a bench, beside its running gateway
(TAWS2 step 6).

Replays the tracks in ``timing_tracks.csv.gz`` (cut from the false-alarm
cases: the slowest searches are fast, turning or both) paced at 4 Hz, and
records each update's wall time and CPU time.  It also samples the gateway
process's CPU over the run.

    python3 timing.py --data <data root> --minutes 10 --json out.json
        [--gateway-pid N] [--obstacles] [--no-pace]
"""

import argparse
import csv
import gzip
import json
import os
import platform
import sys
import time
from dataclasses import asdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "src")))

from flta import Engine, Obstacles, Params, PostMaxSampler, Runways  # noqa: E402


def tracks(path):
    out = {}
    with gzip.open(path, "rt") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["case"], []).append(
                (float(r["t"]), float(r["lat"]), float(r["lon"]), float(r["trk"]), float(r["gs_kt"]),
                 float(r["vs_fpm"]), float(r["alt_ft"])))
    return out


def proc_cpu(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            parts = f.read().rsplit(")", 1)[1].split()
        return (int(parts[11]) + int(parts[12])) / os.sysconf("SC_CLK_TCK")
    except OSError:
        return None


def main():
    from fixgw.plugins.glide.packs import TerrainSampler

    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--json", required=True)
    ap.add_argument("--gateway-pid", type=int)
    ap.add_argument("--obstacles", action="store_true")
    ap.add_argument("--no-pace", action="store_true")
    ap.add_argument("--track-s", type=float, default=120.0, help="replay this much of each track")
    args = ap.parse_args()
    ts = TerrainSampler(override=os.path.join(args.data, "terrain/tiles"))
    ts.refresh()
    terr = PostMaxSampler(ts)
    tr = {k: [p for p in v if p[0] - v[0][0] <= args.track_s]
          for k, v in tracks(os.path.join(HERE, "timing_tracks.csv.gz")).items()}
    airports = os.path.join(args.data, "navdata/current/airports.sqlite")
    obs_db = os.path.join(args.data, "obstacles/current/obstacles.sqlite")
    rows = []
    t_end = time.monotonic() + 60.0 * args.minutes
    g0 = proc_cpu(args.gateway_pid) if args.gateway_pid else None
    w0 = time.monotonic()
    rss = []
    passes = 0
    while time.monotonic() < t_end:
        for name, track in tr.items():
            lats = [p[1] for p in track]
            lons = [p[2] for p in track]
            bbox = (min(lats) - 0.2, max(lats) + 0.2, min(lons) - 0.25, max(lons) + 0.25)
            eng = Engine(terr, Runways.from_pack(airports, bbox), Params(),
                         Obstacles.from_pack(obs_db, bbox) if args.obstacles else None)
            nxt = time.monotonic()
            for (t, lat, lon, trk, gs, vs, h) in track:
                if not args.no_pace:
                    nxt += 0.25
                    delay = nxt - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                c0 = time.thread_time()
                w = time.perf_counter()
                r = eng.update(t, lat, lon, trk, gs, vs, h)
                rows.append((name, passes, 1000.0 * (time.perf_counter() - w),
                             1000.0 * (time.thread_time() - c0), r.samples))
                if time.monotonic() >= t_end:
                    break
            try:
                with open("/proc/self/status") as f:
                    for line in f:
                        if line.startswith("VmRSS"):
                            rss.append(int(line.split()[1]))
            except OSError:
                pass
            if time.monotonic() >= t_end:
                break
        passes += 1
    wall = time.monotonic() - w0
    g1 = proc_cpu(args.gateway_pid) if args.gateway_pid else None
    ms = np.array([r[2] for r in rows])
    cpu = np.array([r[3] for r in rows])
    first = np.array([r[2] for r in rows if r[1] == 0])
    later = np.array([r[2] for r in rows if r[1] > 0])
    per_case = {}
    for name in tr:
        a = np.array([r[2] for r in rows if r[0] == name])
        if a.size:
            per_case[name] = dict(n=int(a.size), p50=round(float(np.median(a)), 2),
                                  p99=round(float(np.percentile(a, 99)), 2), max=round(float(a.max()), 2))
    loadavg = open("/proc/loadavg").read().split()[:3]
    out = dict(host=platform.node(), machine=platform.machine(), python=platform.python_version(),
               numpy=np.__version__, obstacles=args.obstacles, paced=not args.no_pace,
               params=asdict(Params()), updates=int(ms.size), wall_s=round(wall, 1), passes=passes,
               wall_ms=dict(p50=round(float(np.median(ms)), 2), p95=round(float(np.percentile(ms, 95)), 2),
                            p99=round(float(np.percentile(ms, 99)), 2), max=round(float(ms.max()), 2)),
               cpu_ms=dict(p50=round(float(np.median(cpu)), 2), p99=round(float(np.percentile(cpu, 99)), 2),
                           mean=round(float(cpu.mean()), 2)),
               first_pass_ms=dict(p50=round(float(np.median(first)), 2) if first.size else None,
                                  max=round(float(first.max()), 2) if first.size else None),
               later_pass_ms=dict(p50=round(float(np.median(later)), 2) if later.size else None,
                                  max=round(float(later.max()), 2) if later.size else None),
               core_pct_at_4hz=round(float(cpu.mean()) * 4.0 / 10.0, 2),
               rss_kb_max=max(rss) if rss else None, loadavg_end=loadavg,
               gateway_cpu_pct=(round(100.0 * (g1 - g0) / wall, 1) if g0 is not None and g1 is not None
                                else "gateway pid %s gone by the end of the run" % args.gateway_pid),
               per_case=per_case)
    print(json.dumps(out, indent=1))
    with open(args.json, "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
