#!/usr/bin/env python3
# TFCNET1 spike (AER-8412, fix-gateway#613): poll public traffic APIs around
# one point and record every response with the local send/receive times, for
# analyse_latency.py.  Throwaway measurement tool, not a plugin.
#
#   python3 measure_latency.py --lat 35.966 --lon -83.265 --minutes 12 \
#       --out run.jsonl
#
# Polling is kept well inside each provider's published anonymous limits
# (see the brief): adsb.fi every 2 s, adsb.lol every 15 s, OpenSky every 10 s.
# Needs a clock under NTP: the analysis compares local receipt time with the
# providers' own timestamps.

import argparse
import json
import math
import threading
import time

import requests

UA = "fix-gateway-tfcnet1-spike/0 (+https://github.com/billmallard/fix-gateway/issues/613)"


def providers(lat, lon, nm):
    dlat = nm / 60.0
    dlon = dlat / max(0.2, abs(math.cos(math.radians(lat))))
    return {
        "adsbfi": (
            2.0,
            "https://opendata.adsb.fi/api/v2/lat/{:.4f}/lon/{:.4f}/dist/{:d}".format(
                lat, lon, int(nm)
            ),
        ),
        "adsblol": (
            15.0,
            "https://api.adsb.lol/v2/point/{:.4f}/{:.4f}/{:d}".format(lat, lon, int(nm)),
        ),
        "opensky": (
            10.0,
            "https://opensky-network.org/api/states/all?lamin={:.3f}&lomin={:.3f}"
            "&lamax={:.3f}&lomax={:.3f}&extended=1".format(
                lat - dlat, lon - dlon, lat + dlat, lon + dlon
            ),
        ),
    }


def poller(name, period, url, deadline, out, lock):
    s = requests.Session()
    s.headers["User-Agent"] = UA
    nxt = time.monotonic()
    while time.monotonic() < deadline:
        t_send = time.time()
        rec = {"provider": name, "t_send": t_send}
        try:
            r = s.get(url, timeout=20)
            rec["t_recv"] = time.time()
            rec["status"] = r.status_code
            rec["ratelimit"] = {
                k: v for k, v in r.headers.items() if "rate" in k.lower()
            }
            if r.status_code == 200:
                rec["body"] = r.json()
            else:
                rec["text"] = r.text[:200]
        except Exception as e:  # recorded, never fatal: a gap is data
            rec["t_recv"] = time.time()
            rec["error"] = repr(e)
        with lock:
            out.write(json.dumps(rec) + "\n")
            out.flush()
        nxt += period
        time.sleep(max(0.0, nxt - time.monotonic()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--nm", type=float, default=60)
    ap.add_argument("--minutes", type=float, default=12)
    ap.add_argument("--only", default="", help="comma list of providers")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    deadline = time.monotonic() + a.minutes * 60
    lock = threading.Lock()
    with open(a.out, "w") as out:
        threads = []
        for name, (period, url) in providers(a.lat, a.lon, a.nm).items():
            if a.only and name not in a.only.split(","):
                continue
            t = threading.Thread(
                target=poller, args=(name, period, url, deadline, out, lock)
            )
            t.start()
            threads.append(t)
        for t in threads:
            t.join()


if __name__ == "__main__":
    main()
