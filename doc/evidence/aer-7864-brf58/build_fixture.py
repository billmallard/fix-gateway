"""bus.csv (obs58.py's 5 Hz log of the private gateway) -> the committed
fixture.  python3 build_fixture.py bus.csv out.csv.gz [t_from t_to]

Keeps the rows from t_from to t_to (seconds of the bus clock, default all),
drops rows where any key was unreadable, and reports any row with a flag
set (old, bad, fail, ...): the fixture carries values only."""
import csv
import gzip
import sys

KEYS = [("LAT", "lat", "%.7f"), ("LONG", "lon", "%.7f"), ("GS", "gs_kt", "%.2f"), ("TRACK", "trk", "%.2f"),
        ("MAGVAR", "magvar", "%.3f"), ("ALT", "alt_ft", "%.0f"), ("EXTCRS", "ext_crs", "%.3f"),
        ("EXTCDI", "ext_cdi", "%.4f"), ("EXTTF", "ext_tf", "%d"), ("EXTSEQ", "ext_seq", "%d"),
        ("EXTOBSCRS", "ext_obscrs", "%.3f")]

src, dst = sys.argv[1], sys.argv[2]
lo = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
hi = float(sys.argv[4]) if len(sys.argv) > 4 else 9e12
rows = list(csv.DictReader(open(src)))
kept, flagged, dropped = [], 0, 0
for r in rows:
    t = float(r["t"])
    if not lo <= t <= hi:
        continue
    try:
        vals = [float(r[k]) for k, _, _ in KEYS]
    except ValueError:
        dropped += 1
        continue
    if any(r[k + "_f"].strip("0") for k, _, _ in KEYS):
        flagged += 1
    kept.append((t, vals))
t0 = kept[0][0]
with gzip.open(dst, "wt", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t"] + [n for _, n, _ in KEYS])
    for t, vals in kept:
        w.writerow(["%.2f" % (t - t0)] + [fmt % v for (_, _, fmt), v in zip(KEYS, vals)])
print(f"{len(kept)} rows, t0 {t0:.3f} (bus epoch), {flagged} with a flag set, {dropped} unreadable dropped")
