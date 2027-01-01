#!/usr/bin/env python3
"""Build readsb_synthetic.json: synthetic readsb v2 point-query responses in
the shape adsb.fi's v3 API returns (TFCNET2, AER-8760).

Nothing here is recorded traffic.  Every address, call sign, position and
receiver figure is made up; only the field names, their types and the
response envelope follow what adsb.fi returned on 2026-12-23, and each
aircraft carries the field pattern of one mapper case (README.md).
Addresses are in 0xF000xx and call signs read TESTnn.

    python3 make_fixture.py > readsb_synthetic.json
"""

import json

# The fields a full adsb.fi aircraft record carries besides the ones a case
# sets, with synthetic values.  Omitted from a case with `drop`.
COMMON = {
    "alert": 0, "spi": 0, "mlat": [], "tisb": [], "messages": 1000,
    "seen": 0.1, "rssi": -20.0, "sda": 2, "sil": 3, "sil_type": "perhour",
    "gva": 2, "nac_v": 2, "nic_baro": 1, "rc": 186, "version": 2,
    "squawk": "1200", "dst": 10.0,
}

# area -> (centre lat, centre lon, server now in ms)
AREAS = {
    "atl": (33.6367, -84.4281, 1798041278000),
    "lhr": (51.47, -0.45, 1798041302000),
    "fra": (50.03, 8.57, 1798041296000),
    "den": (39.86, -104.67, 1798041326000),
    "nyc": (40.70, -73.90, 1798041318000),
    "phx": (33.43, -112.01, 1798041322000),
    "ord": (41.97, -87.90, 1798041300000),
    "dfw": (32.90, -97.04, 1798041316000),
}

# (area, hex, lat offset, lon offset, fields, fields to drop from COMMON)
CASES = [
    # airborne ADS-B; geom_rate only; dir nearly the reciprocal of track
    ("atl", "f00001", 0.020, 0.10, dict(type="adsb_icao", flight="TEST01  ", alt_baro=4650,
     alt_geom=4500, gs=173.4, track=106.76, geom_rate=-832, nic=8, nac_p=10, category="A3",
     emergency="none", dir=275.7, seen_pos=0.529), ()),
    # on the ground, no track or heading, no nac_p; seen_pos 5.8 s
    ("atl", "f00002", 0.003, 0.0, dict(type="adsb_icao", flight="TEST02  ", alt_baro="ground",
     gs=0.5, nic=8, category="A4", emergency="none", dir=293.0, seen_pos=5.835), ()),
    # ADS-R on the ground, category C1, no emergency field
    ("atl", "f00003", 0.012, 0.0, dict(type="adsr_icao", flight="TEST03  ", alt_baro="ground",
     gs=0.0, nic=8, nac_p=9, category="C1", dir=315.4, seen_pos=0.265), ()),
    # on the ground, no gs and no track
    ("lhr", "f00004", 0.009, 0.02, dict(type="adsb_icao_nt", alt_baro="ground", nic=10, nac_p=10,
     category="C2", dir=351.5, seen_pos=14.969), ("squawk",)),
    # MLAT with track, true heading and magnetic heading
    ("lhr", "f00005", -0.75, 0.3, dict(type="mlat", flight="TEST05  ", alt_baro=2850, gs=198.0,
     track=103.0, true_heading=110.82, mag_heading=31.64, baro_rate=-160, nic=0, dir=187.8,
     seen_pos=1.386), ("sil", "sil_type", "gva", "nac_v", "sda")),
    # adsb_icao_nt, airborne
    ("lhr", "f00006", 0.22, 0.1, dict(type="adsb_icao_nt", flight="TEST06  ", alt_baro=900,
     gs=105.8, track=352.94, baro_rate=0, geom_rate=0, nic=6, nac_p=6, category="A7", dir=290.0,
     seen_pos=5.045), ()),
    # MLAT, nic 0, no nac_p
    ("fra", "f00007", -0.48, 0.2, dict(type="mlat", flight="TEST07  ", alt_baro=11200, gs=363.0,
     track=83.0, baro_rate=1485, nic=0, dir=228.8, seen_pos=1.674),
     ("sil", "sil_type", "gva", "nac_v", "sda")),
    # ~ hex, TIS-B track file
    ("den", "~f00101", -0.29, 0.3, dict(type="tisb_trackfile", alt_baro=5900, gs=26.0, track=90.0,
     geom_rate=-192, nic=0, nac_p=0, dir=205.1, seen_pos=10.401), ("squawk",)),
    # ~ hex, adsb_other, on the ground
    ("nyc", "~f00102", 0.08, 0.01, dict(type="adsb_other", alt_baro="ground", gs=2.2, nic=0,
     nac_p=0, dir=10.5, seen_pos=0.857), ("squawk",)),
    # TIS-B ICAO, alt_baro -100
    ("nyc", "f00008", -0.17, 0.2, dict(type="tisb_icao", flight="TEST08  ", alt_baro=-100, gs=50.5,
     track=50.63, geom_rate=960, nic=0, nac_p=0, category="A1", dir=252.0, seen_pos=0.578), ()),
    # ~ hex, tisb_other
    ("phx", "~f00103", -0.15, -0.4, dict(type="tisb_other", alt_baro=1700, gs=130.8, track=105.52,
     geom_rate=384, nic=6, nac_p=6, dir=257.4, seen_pos=3.187), ("squawk",)),
    # airborne, no track, true heading only
    ("ord", "f00009", 0.018, 0.05, dict(type="adsb_icao", flight="TEST09  ", alt_baro=1150, gs=5.8,
     true_heading=90.0, nic=8, nac_p=10, category="A3", emergency="none", dir=318.7,
     seen_pos=5.064), ()),
    # on the ground, seen_pos 54 s: too old to slot
    ("dfw", "f0000a", 0.004, 0.01, dict(type="adsb_icao", alt_baro="ground", gs=0.0, nic=8,
     nac_p=8, category="A3", dir=44.2, seen_pos=54.288), ()),
]


def build():
    out = {}
    for area, (lat, lon, now) in AREAS.items():
        out[area] = {"ac": [], "msg": "No error", "now": now, "ctime": now, "ptime": 0}
    for area, hexid, dlat, dlon, fields, drop in CASES:
        lat, lon, _ = AREAS[area]
        a = {k: v for k, v in COMMON.items() if k not in drop}
        a.update(hex=hexid, lat=round(lat + dlat, 6), lon=round(lon + dlon, 6))
        a.update(fields)
        out[area]["ac"].append(dict(sorted(a.items())))
    for r in out.values():
        r["total"] = len(r["ac"])
    return out


if __name__ == "__main__":
    print(json.dumps(build(), indent=1, sort_keys=True))
