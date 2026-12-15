#!/usr/bin/env python3
"""wxprobe.py -- read X-Plane 12's weather datarefs from a bench box (WXSIM1, AER-7253).

Runs ON the Beelink during a sim-bench session, stdlib only, on its own UDP
socket: X-Plane answers RREF to the socket that asked, so the bench gateway's
subscriptions (port 49001) are not touched, and nothing here restarts anything.

    python3 wxprobe.py <outdir> [--xp 10.110.10.167] [--write-at 540]

What it does, all logged to <outdir>:
  web.txt       whether X-Plane's web API (TCP 8086) answers from this box, and
                if it does, /api/capabilities and the weather datarefs it lists.
  rref.jsonl    every dataref in datarefs.txt subscribed at 1 Hz; one line per
                5 s with the latest value of each (null = never answered),
                plus the aircraft position from the same subscription.
  writes.jsonl  at --write-at seconds after the first reply: a custom-weather
                write over DREF (region visibility, one cloud layer below the
                aircraft, light rain if it is above freezing at altitude, and
                update_immediately). Then the same reads continue, so the log
                shows whether the aircraft-weather datarefs follow a custom
                change and whether real weather takes it back.
  radr.jsonl    X-Plane's UDP RADR feed (research.md section 4), asked for on a
                second socket at --radr points per frame: packet rate, the
                extent and spacing of the scan points, and how many carry
                precipitation, once a minute; radr_raw.txt holds the first
                packets as hex, and radr_grid_<s>.json the whole sampled grid
                at a few moments (start, before the write, after it, end).
Stops on <outdir>/STOP, or after --max-s.
"""
import argparse
import json
import os
import socket
import struct
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = 2000
POS = ["sim/flightmodel/position/latitude", "sim/flightmodel/position/longitude",
       "sim/flightmodel/position/elevation"]


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def load_names():
    out = []
    with open(os.path.join(HERE, "datarefs.txt")) as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line)
    return POS + out


def rref(name, freq, idx):
    return struct.pack("<4sxii400s", b"RREF", int(freq), int(idx), name.encode("ascii"))


def dref(name, value):
    return struct.pack("<4sxf500s", b"DREF", float(value), name.encode("ascii"))


def radr_req(n):
    return b"RADR\x00" + str(int(n)).encode() + b"\x00"


class Radr:
    """Collects RADR points: lon, lat, bases m, tops m, cloud ratio, precip ratio.

    v2 (AER-7253 session 2): statistics over each minute's points only, then
    cleared, so later minutes are not hidden behind a full grid (v1's cap
    froze its grid after 3 minutes). A minute whose summary falls due at or
    after a time in dump_at is written whole to radr_points_<s>.json.gz."""

    def __init__(self, outdir, dump_at):
        self.outdir = outdir
        self.win = []
        self.packets = self.points = 0
        self.raw = open(os.path.join(outdir, "radr_raw.txt"), "a")
        self.log = open(os.path.join(outdir, "radr.jsonl"), "a")
        self.sizes = {}
        self.dump_at = sorted(dump_at)

    def ingest(self, data, now):
        self.packets += 1
        self.sizes[len(data)] = self.sizes.get(len(data), 0) + 1
        if self.packets <= 40:
            self.raw.write("%s len=%d %s\n" % (utc(), len(data), data[:96].hex()))
            self.raw.flush()
        if data[:4] != b"RADR":
            return
        for k in range(5, len(data) - 23, 24):
            self.points += 1
            self.win.append(struct.unpack_from("<6f", data, k))

    def summary(self, s):
        w, self.win = self.win, []
        rec = {"t": utc(), "s": s, "packets": self.packets, "points": self.points,
               "window_points": len(w), "packet_sizes": self.sizes}
        if w:
            lats = sorted({round(p[1], 4) for p in w})
            rec.update({
                "lat": [lats[0], lats[-1], len(lats)],
                "lon": [round(min(p[0] for p in w), 4), round(max(p[0] for p in w), 4)],
                "lat_steps": sorted({round(b - a, 4) for a, b in zip(lats, lats[1:])})[:5],
                "with_cloud": sum(1 for p in w if p[4] > 0),
                "with_precip": sum(1 for p in w if p[5] > 0),
                "max_cloud": max(p[4] for p in w), "max_precip": max(p[5] for p in w),
                "bases_m": [min(p[2] for p in w), max(p[2] for p in w)],
                "tops_m": [min(p[3] for p in w), max(p[3] for p in w)]})
        self.log.write(json.dumps(rec) + "\n")
        self.log.flush()
        if w and self.dump_at and s >= self.dump_at[0]:
            while self.dump_at and s >= self.dump_at[0]:
                self.dump_at.pop(0)
            import gzip
            with gzip.open(os.path.join(self.outdir, "radr_points_%d.json.gz" % s), "wt") as f:
                json.dump([[round(v, 5) for v in p] for p in w], f)


def web_probe(xp, path):
    lines = [utc() + " web API probe from this box"]
    try:
        with socket.create_connection((xp, 8086), timeout=4):
            lines.append("tcp 8086: open")
    except OSError as e:
        lines.append("tcp 8086: %s" % e)
        open(path, "w").write("\n".join(lines) + "\n")
        return
    for url in ("/api/capabilities", "/api/v2/datarefs"):
        try:
            body = urllib.request.urlopen("http://%s:8086%s" % (xp, url), timeout=20).read()
            if url.endswith("datarefs"):
                drs = json.loads(body).get("data", [])
                wx = [d for d in drs if "weather" in d.get("name", "")]
                lines.append("%s: %d datarefs, %d with 'weather' in the name" % (url, len(drs), len(wx)))
                lines += [json.dumps(d) for d in wx]
            else:
                lines.append("%s: %s" % (url, body[:2000].decode("utf-8", "replace")))
        except Exception as e:
            lines.append("%s: %s" % (url, e))
    open(path, "w").write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--xp", required=True, help="X-Plane host (no default: AER-5856)")
    ap.add_argument("--port", type=int, default=49000)
    ap.add_argument("--write-at", type=float, default=540.0)
    ap.add_argument("--steps", default="", help="JSON [[at_s, [[dataref, value], ...]], ...], or @file; replaces --write-at")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--max-s", type=float, default=1800.0)
    ap.add_argument("--radr", type=int, default=20, help="RADR points per frame; 0 = do not ask")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    names = load_names()
    idx = {BASE + i: n for i, n in enumerate(names)}
    val = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 0))
    s.settimeout(0.5)
    dest = (a.xp, a.port)
    log = open(os.path.join(a.outdir, "rref.jsonl"), "a")
    wlog = open(os.path.join(a.outdir, "writes.jsonl"), "a")
    wlog.write(json.dumps({"t": utc(), "event": "start", "port": s.getsockname()[1],
                           "n_datarefs": len(names)}) + "\n")
    wlog.flush()

    def subscribe(freq):
        for i, n in idx.items():
            s.sendto(rref(n, freq, i), dest)
            time.sleep(0.002)

    rs = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rs.bind(("0.0.0.0", 0))
    rs.setblocking(False)
    st = a.steps
    if st.startswith("@"):
        st = open(st[1:]).read()
    steps = json.loads(st) if st else []
    radr = Radr(a.outdir, [60.0] + [st[0] + 150 for st in steps] + [a.max_s - 90])
    last_radr_sum = 0.0

    def radr_ask(n):
        if a.radr:
            rs.sendto(radr_req(n), dest)

    subscribe(1)
    radr_ask(a.radr)
    t0 = time.time()
    first = None
    last_sub = last_dump = time.time()
    web_done = written = False
    try:
        while time.time() - t0 < a.max_s and not os.path.exists(os.path.join(a.outdir, "STOP")):
            try:
                data, _ = s.recvfrom(65536)
                if data[:4] == b"RREF":
                    for k in range(5, len(data) - 7, 8):
                        i, v = struct.unpack_from("<if", data, k)
                        if i in idx:
                            val[idx[i]] = v
                    if first is None:
                        first = time.time()
                        wlog.write(json.dumps({"t": utc(), "event": "first reply"}) + "\n")
                        wlog.flush()
            except socket.timeout:
                pass
            now = time.time()
            while True:
                try:
                    rd, _ = rs.recvfrom(65536)
                except (BlockingIOError, InterruptedError):
                    break
                radr.ingest(rd, now - t0)
            if first:
                el = now - first
                if now - last_radr_sum >= 60:
                    last_radr_sum = now
                    radr.summary(round(el, 1))
                while steps and el >= steps[0][0]:
                    at, w = steps.pop(0)
                    for n, v in w:
                        s.sendto(dref(n, v), dest)
                        time.sleep(0.05)
                    wlog.write(json.dumps({"t": utc(), "event": "step", "at": at, "writes": w}) + "\n")
                    wlog.flush()
            if first and not web_done:
                web_done = True
                web_probe(a.xp, os.path.join(a.outdir, "web.txt"))
            if now - last_sub > 10:
                subscribe(1)
                radr_ask(a.radr)
                last_sub = now
            if first and now - last_dump >= 5:
                last_dump = now
                log.write(json.dumps({"t": utc(), "s": round(now - first, 1),
                                      "v": {n: val.get(n) for n in names}}) + "\n")
                log.flush()
            if first and not written and not a.no_write and not a.steps and now - first >= a.write_at:
                written = True
                elev = val.get(POS[2]) or 0.0
                temp = val.get("sim/weather/aircraft/temperature_ambient_deg_c")
                base = max(300.0, elev - 1200.0)
                w = [("sim/weather/region/update_immediately", 1),
                     ("sim/weather/region/visibility_reported_sm", 3.0),
                     ("sim/weather/region/cloud_coverage_percent[0]", 1.0),
                     ("sim/weather/region/cloud_type[0]", 1.0),
                     ("sim/weather/region/cloud_base_msl_m[0]", base),
                     ("sim/weather/region/cloud_tops_msl_m[0]", base + 500.0)]
                if temp is not None and temp > 3.0:
                    w.append(("sim/weather/region/rain_percent", 0.4))
                for n, v in w:
                    s.sendto(dref(n, v), dest)
                    time.sleep(0.05)
                wlog.write(json.dumps({"t": utc(), "event": "custom weather written",
                                       "aircraft_elev_m": elev, "aircraft_temp_c": temp,
                                       "writes": w}) + "\n")
                wlog.flush()
    finally:
        subscribe(0)
        radr_ask(0)
        radr.summary(round(time.time() - (first or t0), 1))
        wlog.write(json.dumps({"t": utc(), "event": "end", "replied": len(val)}) + "\n")
        wlog.close()
        log.close()


if __name__ == "__main__":
    main()
