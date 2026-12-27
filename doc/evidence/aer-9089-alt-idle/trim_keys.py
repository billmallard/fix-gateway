"""Cut a SITL run's keys.csv to the idle cut's keys and time span.

usage: python trim_keys.py <out>/speed/sitl/keys.csv <t0> <t1> > keys_alt.csv
"""
import csv
import sys

KEYS = ("t", "ILCMD", "ILENG", "ILVERT", "ILPITCH", "PITCH", "VS", "IAS", "APENG", "APMSG", "mode")


def main(path, t0, t1):
    rows = csv.reader(open(path))
    head = next(rows)
    ix = [head.index(k) for k in KEYS]
    out = csv.writer(sys.stdout)
    out.writerow(KEYS)
    for r in rows:
        try:
            t = float(r[0])
        except ValueError:
            continue
        if t0 <= t <= t1:
            out.writerow([r[i] for i in ix])


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]))
