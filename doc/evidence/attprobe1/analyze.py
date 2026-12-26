"""Summarise an attprobe truth.jsonl: one line per step and phase."""
import json
import sys

rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
VS = 196.850394


def groups(rows):
    cur, key = [], None
    for r in rows:
        k = (r.get("step"), r.get("phase"))
        if k != key:
            if cur:
                yield key, cur
            cur, key = [], k
        cur.append(r)
    if cur:
        yield key, cur


def st(g, f, fn=None):
    xs = [(fn(r) if fn else r.get(f)) for r in g]
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    return {"first": xs[0], "last": xs[-1], "mean": sum(xs) / len(xs), "min": min(xs), "max": max(xs)}


def reach(g, f, want, tol):
    t0 = g[0]["t"]
    for r in g:
        if abs(r.get(f, 1e9) - want) <= tol:
            return round(r["t"] - t0, 1)
    return None


def fmt(x, n=2):
    return "None" if x is None else f"{x:.{n}f}"


print(f"rows {len(rows)}  span {rows[-1]['t'] - rows[0]['t']:.0f} s")
for (step, phase), g in groups(rows):
    if step in (None, "after"):
        continue
    dur = g[-1]["t"] - g[0]["t"]
    p, r, tr, ias = st(g, "pitch"), st(g, "roll"), st(g, "trim"), st(g, "ias")
    vs = st(g, None, lambda x: x.get("vy_ms", 0) * VS)
    late = g[len(g) // 2:]
    vs_l = st(late, None, lambda x: x.get("vy_ms", 0) * VS)
    modes = {k: sorted({int(round(x.get(k, -1))) for x in g}) for k in ("servos", "amode", "hmode", "ap_mode", "fd_mode")}
    ov = {k: sorted({int(round(x.get(k, 0))) for x in g}) for k in ("ov_fd", "ov_fd_p", "ov_fd_r", "ov_ap", "ov_joy")}
    line = (f"{step:8s} {str(phase):13s} {dur:5.1f}s pitch {fmt(p['first'])}->{fmt(p['last'])} "
            f"roll {fmt(r['first'],1)}->{fmt(r['last'],1)} vs {fmt(vs['first'],0)}->{fmt(vs['last'],0)} "
            f"(late mean {fmt(vs_l['mean'],0)}, {fmt(vs_l['min'],0)}..{fmt(vs_l['max'],0)}) "
            f"ias {fmt(ias['first'],0)}->{fmt(ias['last'],0)} trim {fmt(tr['first'],4)}->{fmt(tr['last'],4)} "
            f"alt {fmt(g[0].get('alt'),0)}->{fmt(g[-1].get('alt'),0)}")
    print(line)
    print(f"{'':22s} modes {modes} ov {ov} mistrim {sorted({int(round(x.get('mistrim', 0))) for x in g})}")
    c = g[-1]
    if "fd_p_cmd" in c:
        want = c["fd_p_cmd"]
        took = sum(1 for x in g[5:] if abs(x.get("fd_p", 1e9) - want) < 0.1) / max(len(g) - 5, 1)
        pl = st(late, "pitch")
        print(f"{'':22s} fd_p cmd {want:.2f}: read-back match {took:.0%}, fd_p_ind last {fmt(c.get('fd_p_ind'))}, "
              f"pitch within 1.0 deg after {reach(g, 'pitch', want, 1.0)} s, within 0.5 after {reach(g, 'pitch', want, 0.5)} s, "
              f"late pitch {fmt(pl['mean'])} ({fmt(pl['min'])}..{fmt(pl['max'])})")
    if "fd_r_cmd" in c:
        want = c["fd_r_cmd"]
        took = sum(1 for x in g[5:] if abs(x.get("fd_r", 1e9) - want) < 0.1) / max(len(g) - 5, 1)
        rl = st(late, "roll")
        print(f"{'':22s} fd_r cmd {want:.1f}: read-back match {took:.0%}, roll within 2 deg after {reach(g, 'roll', want, 2.0)} s, "
              f"late roll {fmt(rl['mean'],1)} ({fmt(rl['min'],1)}..{fmt(rl['max'],1)})")
    if "vs_cmd" in c:
        want = c["vs_cmd"]
        t90 = None
        if want:
            t0 = g[0]["t"]
            for x in g:
                if x.get("vy_ms", 0) * VS / want >= 0.9:
                    t90 = round(x["t"] - t0, 1)
                    break
        fd = st(g, "fd_p")
        print(f"{'':22s} vs cmd {want:.0f}: 90% after {t90} s, late mean {fmt(vs_l['mean'],0)} "
              f"({'n/a' if not want else format(vs_l['mean'] / want, '.0%')}), fd_p {fmt(fd['min'])}..{fmt(fd['max'])}, thr {fmt(g[0].get('thr'),3)}->{fmt(c.get('thr'),3)}")
    if step == "servo":
        for k in ("servo_p", "yoke_p", "total_p", "fm_p"):
            s = st(late, k)
            print(f"{'':22s} {k:8s} late mean {fmt(s['mean'],4)} ({fmt(s['min'],4)}..{fmt(s['max'],4)})", end="")
        print(f"\n{'':22s} servo_cmd {c.get('servo_cmd')} yoke_cmd {c.get('yoke_cmd')}")
