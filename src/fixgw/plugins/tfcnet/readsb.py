# readsb v2 aircraft (adsb.fi, adsb.lol, airplanes.live) onto the TFC block's
# fields: doc/internet_traffic_spike.md section 4 (TFCNET1), which the spike's
# prototype implemented and this carries over.  What the source lacks is
# marked bad, so the display dashes it; nothing is invented.
#
# parse_aircraft() reads one aircraft once, when a poll arrives; report()
# projects it to the write time, which is what the TrafficWriter is given.

import types

from fixgw import geo

# readsb "type": how the aggregator got the position -> GDL90 address type
# (TFCkATYP).  mlat and mode_s have an ICAO address but no ADS-B position
# report; they map to 0 and show degraded through NIC/NACp 0.  A type not
# listed is "other", 1.
ATYP = {
    "adsb_icao": 0,
    "adsb_icao_nt": 0,
    "adsr_icao": 0,
    "mlat": 0,
    "mode_s": 0,
    "adsb_other": 1,
    "adsr_other": 1,
    "other": 1,
    "tisb_icao": 2,
    "tisb_other": 3,
    "tisb_trackfile": 3,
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

# A projection longer than this sets TFCkEXTR (section 4).
EXTR_S = 1.0


def category(c):
    """DO-260B set A/B/C and number 0..7 -> GDL90 emitter category
    (G§3.5.1.10): A1..A7 = 1..7, B1..B7 = 9..15, C1..C7 = 17..23; any x0, or
    anything else, = 0, no information."""
    if not isinstance(c, str) or len(c) != 2 or c[0] not in "ABC" or not c[1].isdigit():
        return 0
    n = int(c[1])
    if n == 0 or n > 7:
        return 0
    return "ABC".index(c[0]) * 8 + n


def _number(v):
    """v as a float, or None for anything that is not a finite number (a
    bool is not one: readsb never sends it for a quantity)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if v == v and abs(v) != float("inf") else None


def _within(v, lo, hi):
    """v when it is a number inside the block key's range, else None: the
    database would clamp an outside value into a plausible wrong one (spec
    2.10), so it is marked bad instead."""
    n = _number(v)
    return n if n is not None and lo <= n <= hi else None


def _int(v, lo, hi):
    n = _number(v)
    if n is None or n != int(n) or not lo <= n <= hi:
        return 0
    return int(n)


def parse_response(body):
    """(server time in s, [aircraft dicts]) from a decoded readsb v2 body.
    adsb.fi's v3 says "aircraft", adsb.lol's v2 "ac"; both stamp "now" in ms.
    Raises ValueError for a body that is not one."""
    if not isinstance(body, dict):
        raise ValueError("not a JSON object")
    now = _number(body.get("now"))
    if now is None:
        raise ValueError("no server time (now)")
    if now > 1e11:  # ms
        now /= 1000.0
    acs = body.get("ac")
    if acs is None:
        acs = body.get("aircraft")
    if acs is None:
        acs = []
    if not isinstance(acs, list):
        raise ValueError("aircraft is not a list")
    return now, [a for a in acs if isinstance(a, dict)]


def parse_aircraft(a):
    """One readsb aircraft -> a Target, or None when it cannot be slotted: no
    position, no position time, or no address."""
    lat, lon, seen_pos = _number(a.get("lat")), _number(a.get("lon")), _number(a.get("seen_pos"))
    if lat is None or lon is None or seen_pos is None or seen_pos < 0:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    hexid = a.get("hex")
    if not isinstance(hexid, str):
        return None
    # A leading ~ is readsb's mark for a non-ICAO address (TIS-B track file,
    # self-assigned, ...).  It is never typed as ICAO (0 or 2).
    non_icao = hexid.startswith("~")
    try:
        address = int(hexid[1:] if non_icao else hexid, 16)
    except ValueError:
        return None
    if not 0 <= address <= 0xFFFFFF:
        return None
    atype = ATYP.get(a.get("type"), 1)
    if non_icao and atype in (0, 2):
        atype = atype + 1

    # The direction of motion.  `dir` is readsb's bearing from the query
    # point to the aircraft, not a track: it is never read.
    track = _number(a.get("track"))
    if track is not None:
        trk, ttype = track, 1
    elif _number(a.get("true_heading")) is not None:
        trk, ttype = _number(a.get("true_heading")), 3
    elif _number(a.get("mag_heading")) is not None:
        trk, ttype = _number(a.get("mag_heading")), 2
    else:
        trk, ttype = None, 0

    # Pressure altitude only; geometric altitude is never substituted (spec
    # 4.9).  "ground" means on the ground, altitude unknown.
    alt_baro = a.get("alt_baro")
    on_ground = alt_baro == "ground"
    alt = _within(alt_baro, -1000.0, 101350.0)
    rate = _within(a.get("baro_rate"), -32640.0, 32640.0)
    if rate is None:
        # a rate, not a reference, so the geometric one is acceptable
        rate = _within(a.get("geom_rate"), -32640.0, 32640.0)
    gs = _within(a.get("gs"), 0.0, 4094.0)
    flight = a.get("flight")
    return Target(
        address=address,
        atype=atype,
        lat=lat,
        lon=lon,
        seen_pos=seen_pos,
        alt=alt,
        gs=gs,
        vs=rate,
        trk=None if trk is None else trk % 360.0,
        ttype=ttype,
        airborne=not on_ground,
        nic=_int(a.get("nic"), 0, 15),
        nacp=_int(a.get("nac_p"), 0, 15),
        cat=category(a.get("category")),
        callsign=flight.strip()[:8] if isinstance(flight, str) else "",
        emergency=EMRG.get(a.get("emergency"), 0),
    )


class Target(object):
    """One aircraft as last polled.  pos_time is set by the plugin: the
    position's time on the plugin's monotonic clock."""

    def __init__(self, **fields):
        self.__dict__.update(fields)
        self.pos_time = None

    def report(self, now):
        """The TrafficWriter report at monotonic time now, with the position
        dead-reckoned along the true track at the ground speed.  Without a
        true track or a speed the position is held as reported, and is not
        marked extrapolated: nothing was projected."""
        age = max(0.0, now - self.pos_time)
        lat, lon, extrapolated = self.lat, self.lon, False
        if self.ttype == 1 and self.gs is not None and age > 0.0:
            lat, lon = geo.destination_point(self.lat, self.lon, self.trk, self.gs * age / 3600.0)
            extrapolated = age > EXTR_S
        return types.SimpleNamespace(
            atype=self.atype,
            address=self.address,
            lat=lat,
            lon=lon,
            pos_bad=False,
            alt=0.0 if self.alt is None else self.alt,
            alt_bad=self.alt is None,
            gs=0.0 if self.gs is None else self.gs,
            gs_bad=self.gs is None,
            vs=0.0 if self.vs is None else self.vs,
            vs_bad=self.vs is None,
            trk=0.0 if self.trk is None else self.trk,
            trk_bad=self.trk is None,
            ttype=self.ttype,
            extrapolated=extrapolated,
            airborne=self.airborne,
            nic=self.nic,
            nacp=self.nacp,
            cat=self.cat,
            callsign=self.callsign,
            alert=0,  # no threat logic; readsb's alert is the Mode S alert bit
            emergency=self.emergency,
        )
