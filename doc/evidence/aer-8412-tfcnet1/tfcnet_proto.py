#!/usr/bin/env python3
# TFCNET1 spike prototype (AER-8412, fix-gateway#613).  THROWAWAY: a netfix
# client, not a plugin, and not for merge as code that runs in an aircraft.
#
# Polls the adsb.fi open-data API around one point and writes the TFC block
# (config/database/traffic.yaml) over netfix.  The slot rules are not
# re-implemented: the stratux plugin's own TrafficWriter does the slotting,
# commit order, eviction, nearest-kept and ownship filter, driven through a
# proxy whose items write over the socket.  Only the field mapping
# (to_report) and the polling are new, and those are what the brief proposes.
#
#   python3 tfcnet_proto.py --lat 35.966 --lon -83.265 --nm 40 \
#       [--ownship-address A1B2C3] [--hold-ownship] [--minutes 10]
#
# --hold-ownship also writes LAT/LONG at the centre and ALT (--hold-alt) once a
# second: a parked-ownship stand-in for a bench whose position source is idle,
# so the map has a position to draw traffic around and the compute stage
# derives PALT (from ALT and the pilot's BARO) for the relative-altitude tags.  Without it,
# LAT/LONG are only read.

import argparse
import math
import queue
import socket
import threading
import time
import types

import requests

from fixgw.plugins.stratux import traffic as tw

UA = "fix-gateway-tfcnet1-spike/0 (+https://github.com/billmallard/fix-gateway/issues/613)"
URL = "https://opendata.adsb.fi/api/v3/lat/{:.4f}/lon/{:.4f}/dist/{:d}"

# readsb "type": how the aggregator got the position -> GDL90 address type
# (TFCkATYP).  mlat and mode_s have an ICAO address but no ADS-B position
# report; they map to 0 and are told apart by NIC/NACp 0 (no integrity).
ATYP = {
    "adsb_icao": 0,
    "adsb_icao_nt": 0,
    "adsr_icao": 0,
    "mlat": 0,
    "mode_s": 0,
    "adsb_other": 1,
    "adsr_other": 1,
    "tisb_icao": 2,
    "tisb_other": 3,
    "tisb_trackfile": 3,
    "other": 1,
    "unknown": 1,
}
EMRG = {
    "none": 0,
    "general": 1,
    "lifeguard": 2,
    "minfuel": 3,
    "nordo": 4,
    "unlawful": 5,
    "downed": 6,
    "reserved": 7,
}


def category(c):
    # DO-260B set A/B/C, number 0..7 -> GDL90 emitter category (G§3.5.1.10):
    # A1..A7 = 1..7, B1..B7 = 9..15, C1..C7 = 17..23; any x0 = 0, no info.
    if not c or len(c) != 2 or c[0] not in "ABC" or not c[1].isdigit():
        return 0
    n = int(c[1])
    return 0 if n == 0 else "ABC".index(c[0]) * 8 + n


def to_report(a, now_server, now_local, dr_max):
    """One readsb aircraft dict -> a report for TrafficWriter, or None.

    The position is dead-reckoned from its own time to now_local along the
    reported ground track and speed, and the report is marked extrapolated
    when that projection is more than 1 s.  A position older than dr_max is
    not reported at all, so the slot stops being refreshed and reads old
    (tol 3 s) before the writer evicts it."""
    if "lat" not in a or "lon" not in a or "seen_pos" not in a:
        return None
    hexid = a.get("hex", "")
    non_icao = hexid.startswith("~")
    try:
        address = int(hexid.lstrip("~"), 16) & 0xFFFFFF
    except ValueError:
        return None
    pos_time = now_server - float(a["seen_pos"])
    age = now_local - pos_time
    if age > dr_max:
        return None
    atype = ATYP.get(a.get("type", "unknown"), 1)
    if non_icao and atype in (0, 2):
        atype = 1 if atype == 0 else 3
    lat, lon = float(a["lat"]), float(a["lon"])
    gs = a.get("gs")
    if "track" in a:
        trk, ttype = float(a["track"]), 1
    elif "true_heading" in a:
        trk, ttype = float(a["true_heading"]), 3
    elif "mag_heading" in a:
        trk, ttype = float(a["mag_heading"]), 2
    else:
        trk, ttype = None, 0
    extrapolated = False
    if gs is not None and ttype == 1 and age > 0:
        d = float(gs) * age / 3600.0
        lat2 = lat + d / 60.0 * math.cos(math.radians(trk))
        lon2 = lon + d / 60.0 * math.sin(math.radians(trk)) / max(
            0.01, math.cos(math.radians(lat))
        )
        lat, lon = lat2, lon2
        extrapolated = age > 1.0
    alt_baro = a.get("alt_baro")
    on_ground = alt_baro == "ground"
    alt_ok = isinstance(alt_baro, (int, float))
    rate = a.get("baro_rate", a.get("geom_rate"))
    return types.SimpleNamespace(
        atype=atype,
        address=address,
        lat=lat,
        lon=lon,
        pos_bad=False,
        alt=float(alt_baro) if alt_ok else 0.0,
        alt_bad=not alt_ok,  # geometric altitude is never substituted
        gs=float(gs) if gs is not None else 0.0,
        gs_bad=gs is None,
        vs=float(rate) if rate is not None else 0.0,
        vs_bad=rate is None,
        trk=trk % 360.0 if trk is not None else 0.0,
        trk_bad=trk is None,
        ttype=ttype,
        extrapolated=extrapolated,
        airborne=not on_ground,
        nic=int(a.get("nic", 0)),
        nacp=int(a.get("nac_p", 0)),
        cat=category(a.get("category")),
        callsign=(a.get("flight") or "").strip(),
        alert=0,  # no threat logic, and the source gives none
        emergency=EMRG.get(a.get("emergency", "none"), 0),
        age=age,
    )


class Netfix(object):
    def __init__(self, host, port):
        for _ in range(20):  # netfix refuses a connect between accept passes
            try:
                self.s = socket.create_connection((host, port), 5)
                break
            except ConnectionRefusedError:
                time.sleep(0.25)
        self.s.settimeout(None)
        self.lock = threading.Lock()
        self.replies = queue.Queue()
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        f = self.s.makefile("r")
        for line in f:
            if line.startswith("@r"):
                self.replies.put(line.strip())

    def send(self, line):
        with self.lock:
            self.s.sendall(line.encode())

    def read(self, key):
        self.send("@r{}\n".format(key))
        while True:
            line = self.replies.get(timeout=5)
            if line.startswith("@r{};".format(key)) or line.startswith(
                "@r{}!".format(key)
            ):
                break
        parts = line[2:].split(";")
        if len(parts) < 3:
            raise KeyError(key)
        flags = parts[2].ljust(5, "0")  # a o b f s
        return (parts[1],) + tuple(c == "1" for c in flags[:5])


class Item(object):
    """What TrafficWriter needs of a database item, over netfix."""

    def __init__(self, nf, key, numeric=False):
        self.__dict__.update(nf=nf, key=key, numeric=numeric)

    def set(self, value, bad=False, fail=False):
        if isinstance(value, bool):
            value = int(value)
        self.nf.send(
            "{};{};0{}{}0\n".format(self.key, value, int(bool(bad)), int(bool(fail)))
        )

    def __setattr__(self, name, value):
        if name == "fail":  # the flag alone, never a value write
            self.nf.send("@f{};f;{}\n".format(self.key, int(bool(value))))
        else:
            object.__setattr__(self, name, value)

    @property
    def value(self):
        v = self.nf.read(self.key)
        # (value, annunciate, old, bad, fail, secfail), as database.read
        return (float(v[0]),) + v[1:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--nm", type=int, default=40)
    ap.add_argument("--period", type=float, default=2.0)
    ap.add_argument("--dr-max", type=float, default=6.0)
    ap.add_argument("--evict", type=float, default=10.0)
    ap.add_argument("--slots", type=int, default=32)
    ap.add_argument("--ownship-address", default=None)
    ap.add_argument("--hold-ownship", action="store_true")
    ap.add_argument("--hold-alt", type=float, default=1300.0)
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=3490)
    ap.add_argument("--log", default="tfcnet_proto.log")
    a = ap.parse_args()

    nf = Netfix(a.host, a.port)
    known = {"TFCCOUNT", "TFCDROP", "LAT", "LONG"}
    for n in range(1, a.slots + 1):
        known.update("TFC{}{}".format(n, f) for f in tw.FIELDS + ("TGT",))

    def get_item(key):
        if key not in known:
            raise KeyError(key)
        return Item(nf, key)

    log = open(a.log, "a")

    class Log(object):
        def __getattr__(self, _):
            return lambda msg: (log.write(msg + "\n"), log.flush())

    # An internet source has no GDL90 Heartbeat; a successful poll stands in
    # for one, so the source reads failed after three missed polls.
    tw.HEARTBEAT_TIMEOUT = 3 * a.period + 1.0
    own = tw.parse_ownship_address(a.ownship_address, Log())
    writer = tw.TrafficWriter(get_item, Log(), evict_s=a.evict, ownship_address=own)

    sess = requests.Session()
    sess.headers["User-Agent"] = UA
    url = URL.format(a.lat, a.lon, a.nm)
    latest = {}  # address -> raw aircraft dict and server time of that poll
    deadline = time.monotonic() + a.minutes * 60
    next_poll = next_tick = time.monotonic()
    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_poll:
            next_poll = now + a.period
            try:
                r = sess.get(url, timeout=a.period * 2)
                r.raise_for_status()
                body = r.json()
                writer.heartbeat()
                acs = body.get("ac") or body.get("aircraft") or []
                server_now = float(body["now"])
                if server_now > 1e11:  # v3 stamps in ms
                    server_now /= 1000.0
                for ac in acs:
                    latest[ac.get("hex")] = (ac, server_now)
                log.write("{:.3f} poll ok {} aircraft\n".format(time.time(), len(acs)))
            except Exception as e:
                log.write("{:.3f} poll failed {!r}\n".format(time.time(), e))
            log.flush()
        if now >= next_tick:
            next_tick = now + 1.0
            if a.hold_ownship:
                for key, v in (
                    ("LAT", a.lat),
                    ("LONG", a.lon),
                    ("ALT", a.hold_alt),
                ):
                    nf.send("{};{};0000\n".format(key, v))
            t = time.time()
            for hexid, (ac, server_now) in list(latest.items()):
                rep = to_report(ac, server_now, t, a.dr_max)
                if rep is None:
                    continue
                writer.report(rep)
            writer.tick()
        time.sleep(0.05)


if __name__ == "__main__":
    main()
