"""Rebuild an in-sim plugin log with FAA CIFP data (AER-7983, AER-7986).

Written for fplx3_g1000_plugin.jsonl, and run on the FPLX4 and FPLX5a bench
logs under doc/evidence too.  The logs were recorded against X-Plane's licensed nav data
(XPNavData, src/fixgw/sim/XPLANE_BEHAVIORS.md, XPB-021), which may not be
reproduced.  This keeps X-Plane's behaviour and swaps its data for the FAA's:

- every line, its time, direction and order, every message and its fields;
- each read-back entry's type, ident and order, doubled entries included;
- each entry's position, and the elevation of an airport or runway, from the
  FAA CIFP record for that ident (FAACIFP18, cycle 2611);
- an entry for a leg with no fix (type 0, X-Plane names it by the leg's
  altitude, "(800)") keeps its name and altitude and takes the position of
  the entry before it; such entries are never compared;
- an entry X-Plane made a lat/lon point (type 2048, not a runway) out of a
  point the gateway sent holds the gateway's coordinates, and is kept; the
  script refuses one that is not within 1e-5 deg of a point the gateway sent
  under that ident;
- the plan text X-Plane re-saved gets the same position and elevation on
  each of its lines, formatted as X-Plane writes them; an airport line whose
  altitude is not the entry's elevation (a departure re-saved in flight holds
  the aircraft's altitude) keeps that altitude;
- lines the gateway sent ("dir": "out") are ours, and are kept as they are.

Usage, with the original log (not in the repository) and the FAA file:

    python3 fplx3_faa_rebuild.py ORIGINAL.jsonl FAACIFP18 > fplx3_g1000_plugin.jsonl

It refuses to run if it cannot write the original back byte for byte with
its own formatting, if an ident has no FAA record, or if a line of the plan
text names a place it has no position for.
"""

import json
import re
import sys

# The approach plans in the log are all to this airport.
DEST = "KSMX"


class Cifp:
    def __init__(self, path):
        with open(path, encoding="latin-1") as f:
            self.lines = f.read().splitlines()

    @staticmethod
    def _angle(s):
        hemi, d = s[0], s[1:]
        if hemi in "NS":
            v = int(d[0:2]) + int(d[2:4]) / 60 + int(d[4:8]) / 100 / 3600
        else:
            v = int(d[0:3]) + int(d[3:5]) / 60 + int(d[5:9]) / 100 / 3600
        return round(-v if hemi in "SW" else v, 6)

    def _pos(self, r):
        return self._angle(r[32:41]), self._angle(r[41:51])

    def _find(self, match):
        for r in self.lines:
            if match(r):
                return r
        return None

    def airport(self, icao):
        r = self._find(lambda r: r.startswith("SUSAP " + icao) and r[12] == "A")
        return r and self._pos(r) + (int(r[56:61]),)

    def runway(self, icao, rw):
        r = self._find(lambda r: r.startswith("SUSAP " + icao) and r[12] == "G"
                       and r[13:18].strip() == rw)
        # Landing threshold elevation.
        return r and self._pos(r) + (int(r[66:71]),)

    def vor(self, ident):
        r = self._find(lambda r: r[4:6] == "D " and r[13:17].strip() == ident)
        return r and self._pos(r) + (0,)

    def fix(self, ident, icao=DEST):
        r = (self._find(lambda r: r.startswith("SUSAP " + icao) and r[12] == "C"
                        and r[13:18].strip() == ident)
             or self._find(lambda r: r[4:6] == "EA" and r[13:18].strip() == ident))
        return r and self._pos(r) + (0,)


def sent_points(recs):
    """Every point the gateway sent, by ident: [(lat, lon)]."""
    sent = {}
    for rec in recs:
        if rec["dir"] == "out":
            for line in json.loads(rec["line"]).get("plan", "").split("\n"):
                f = line.split()
                if len(f) >= 6 and f[0].isdigit():
                    sent.setdefault(f[1], []).append((float(f[4]), float(f[5])))
    return sent


def faa_entry(cifp, e, prev, sent):
    """The FAA position and elevation for an X-Plane entry."""
    kind, ident = e["type"], e["id"]
    if kind == 0:
        return prev[0], prev[1], e["alt"]
    if kind == 2048 and not ident.startswith("RW"):
        if not any(abs(e["lat"] - la) <= 1e-5 and abs(e["lon"] - lo) <= 1e-5
                   for la, lo in sent.get(ident, [])):
            raise SystemExit("lat/lon point %s is not one the gateway sent" % ident)
        return e["lat"], e["lon"], e["alt"]
    found = {1: cifp.airport, 4: cifp.vor, 512: cifp.fix,
             2048: lambda i: cifp.runway(DEST, i)}[kind](ident)
    if not found:
        raise SystemExit("no FAA record for %s (type %d)" % (ident, kind))
    return found


def plugin_dumps(msg):
    """The in-sim plugin's JSON: no spaces, positions with six decimals."""
    text = json.dumps(msg, separators=(",", ":"))
    return re.sub(r'"(lat|lon)":(-?\d+(?:\.\d+)?)',
                  lambda m: '"%s":%.6f' % (m.group(1), float(m.group(2))), text)


def rebuild(cifp, msg, sent):
    if "entries" not in msg:
        return msg
    places = {}
    for part in ("primary", "approach"):
        prev = None
        for e in msg["entries"][part]:
            lat, lon, alt = faa_entry(cifp, e, prev, sent)
            recorded = e["alt"]
            e["lat"], e["lon"] = lat, lon
            if e["type"] in (1, 2048):
                e["alt"] = alt
            prev = (lat, lon)
            places[e["id"]] = (lat, lon, e["alt"], recorded)
    lines = []
    for line in msg["plan"].split("\n"):
        f = line.split(" ")
        # "1 KSBA ADEP 14.000000 34.426192 -119.841492 ": type, ident, via, alt, lat, lon.
        if len(f) == 7 and f[0].isdigit():
            if f[1] not in places:
                raise SystemExit("plan line with no entry: %s" % line)
            lat, lon, alt, recorded = places[f[1]]
            # An airport line holds its elevation, except a departure X-Plane
            # re-saved in flight, which holds the aircraft's altitude (6770).
            if f[0] != "1" or float(f[3]) != recorded:
                alt = float(f[3])
            f[3:6] = ["%.6f" % alt, "%.6f" % lat, "%.6f" % lon]
        lines.append(" ".join(f))
    msg["plan"] = "\n".join(lines)
    return msg


def main(original, cifp_path):
    cifp = Cifp(cifp_path)
    out = []
    with open(original) as f:
        raws = f.read().splitlines()
    recs = [json.loads(raw) for raw in raws]
    sent = sent_points(recs)
    for raw, rec in zip(raws, recs):
        if json.dumps(rec) != raw:
            raise SystemExit("outer format not reproduced: %s" % raw[:80])
        msg = json.loads(rec["line"])
        if rec["dir"] == "in":
            if plugin_dumps(msg) != rec["line"]:
                raise SystemExit("plugin format not reproduced: %s" % rec["line"][:80])
            rec["line"] = plugin_dumps(rebuild(cifp, msg, sent))
        out.append(json.dumps(rec))
    sys.stdout.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:3])
