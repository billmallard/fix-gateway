"""A coded RNAV approach for the VNAV2b tests, and a procedures pack that
holds it.

The shape is CIFP's KSSF R28 (cycle fixture in makerplane-data,
tests/fixtures/cifp/FAACIFP18): GEARE (IAF) - BEFOR (FAF) - LANDD (step-down)
- RW28 (MAP, coded "  00605": the threshold crossing altitude) with -3.00
coded on the legs into LANDD and RW28, then the missed approach to GANLE.
Its W continuation reads "ALPV       ALNAV/VNAV ALNAV". The fixes are laid on
the equator, eastbound, so every distance is exact: GEARE 15 nm before the
MAP, BEFOR 5 nm, LANDD 2 nm, GANLE 3 nm past it. RW28's threshold is
565 ft (5.68 on its PG record), so the TCH is 40 ft, as in its FAS block."""

import sqlite3

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine
from fixgw.plugins.flightplan.vertical import CodedPath

CYCLE = "2612"
MAP_ALT_FT = 605.0
ANGLE_DEG = 3.0
THRESHOLD_ELEV_FT = 565
TCH_FT = MAP_ALT_FT - THRESHOLD_ELEV_FT
#: Distance of each fix before the MAP, nm (negative: past it).
FIXES = (("GEARE", 15.0), ("BEFOR", 5.0), ("LANDD", 2.0), ("RW28", 0.0), ("GANLE", -3.0))
MAP_LON = 1.0   # deg; the MAP sits at (0, MAP_LON)


def nm_lon(nm):
    return nm / geo.distance_nm(0.0, 0.0, 0.0, 1.0)


def lon_before_map(nm):
    """The longitude nm before the MAP, on the final course."""
    return MAP_LON - nm_lon(nm)


def route():
    flags = {"GEARE": engine.FLAG_IAF, "BEFOR": engine.FLAG_FAF, "RW28": engine.FLAG_MAP,
             "GANLE": engine.FLAG_MAHP}
    alts = {"GEARE": "+3100", "BEFOR": "+2600", "LANDD": "+1140", "RW28": "@605", "GANLE": "+3100"}
    wps = []
    for i, (ident, before) in enumerate(FIXES):
        wps.append(engine.Waypoint(
            ident, 0.0, lon_before_map(before), type=engine.TYPE_FIX, pt="IF" if i == 0 else "TF",
            alt=alts[ident], sgi=1 if i < 4 else 2, flags=flags.get(ident, 0) | engine.FLAG_FROM_PROCEDURE,
        ))
    return wps


def segments():
    return [
        engine.Segment(engine.SEGKIND_APPROACH, "RNAV28.GEARE", "GEARE", "RW28", 1, 4, pid="R28", rwy="RW28"),
        engine.Segment(engine.SEGKIND_MISSED, "RNAV28 MA", "GANLE", "GANLE", 5, 5, pid="R28", rwy="RW28"),
    ]


def coded_path(lnav_vnav=True, lnav=True, tch_ft=TCH_FT):
    """The CodedPath the pack lookup gives for this approach. tch_ft None
    is a pack from before AER-9164."""
    return CodedPath(angle_deg=ANGLE_DEG, map_id="RW28", map_alt_ft=MAP_ALT_FT,
                     lnav_vnav=lnav_vnav, lnav=lnav, tch_ft=tch_ft)


SCHEMA = """
CREATE TABLE procedures (id INTEGER PRIMARY KEY, airport TEXT NOT NULL, kind TEXT NOT NULL,
    ident TEXT NOT NULL, runway TEXT, approach_type TEXT, rnp REAL, cycle TEXT NOT NULL);
CREATE TABLE transitions (id INTEGER PRIMARY KEY, proc_id INTEGER NOT NULL, role TEXT NOT NULL, ident TEXT);
CREATE TABLE legs (transition_id INTEGER NOT NULL, seq INTEGER NOT NULL, path_term TEXT NOT NULL,
    fix_id TEXT, fix_lat REAL, fix_lon REAL, alt_desc TEXT, alt1_ft INTEGER, alt2_ft INTEGER,
    flags INTEGER NOT NULL {angle}{elev});
{levels}
"""


def write_pack(path, airport="KSSF", cycle=CYCLE, angle=-3.00, levels=(("LPV", 1), ("LNAV/VNAV", 1), ("LNAV", 1)),
               with_vertical=True, map_offset_nm=0.0, extra_airport=None, threshold_elev=THRESHOLD_ELEV_FT,
               with_threshold=True):
    """A procedures.sqlite holding the approach. with_vertical False is a
    pack from before VNAV2b: no vertical_angle_deg column, no
    service_levels table. with_threshold False is a pack from before
    AER-9164: no threshold_elev_ft column. threshold_elev is RW28's, on its
    leg (None: blank). extra_airport adds the same ident and MAP at a second
    airport (an ambiguous match)."""
    con = sqlite3.connect(path)
    elev_col = ", threshold_elev_ft INTEGER" if with_threshold else ""
    con.executescript(SCHEMA.replace("{angle}", ", vertical_angle_deg REAL" if with_vertical else "").replace(
        "{elev}", elev_col).replace(
        "{levels}", "CREATE TABLE service_levels (proc_id INTEGER NOT NULL, level TEXT NOT NULL, "
                    "authorized INTEGER NOT NULL);" if with_vertical else ""))
    for apt in (airport,) + ((extra_airport,) if extra_airport else ()):
        _add_approach(con, apt, cycle, angle, levels, with_vertical, map_offset_nm,
                      threshold_elev if with_threshold else False)
    con.commit()
    con.close()
    return str(path)


def _add_approach(con, airport, cycle, angle, levels, with_vertical, map_offset_nm, threshold_elev):
    """threshold_elev False: the pack has no threshold_elev_ft column."""
    cur = con.execute("INSERT INTO procedures (airport, kind, ident, runway, approach_type, cycle) "
                      "VALUES (?, 'approach', 'R28', 'RW28', 'RNAV', ?)", (airport, cycle))
    proc_id = cur.lastrowid
    # The GEARE transition, then the final route with its missed legs (CIFP
    # puts both on route type R).
    t1 = con.execute("INSERT INTO transitions (proc_id, role, ident) VALUES (?, 'enroute', 'GEARE')",
                     (proc_id,)).lastrowid
    t2 = con.execute("INSERT INTO transitions (proc_id, role, ident) VALUES (?, 'common', NULL)",
                     (proc_id,)).lastrowid
    legs = [
        (t1, 10, "HF", "GEARE", 15.0, "+", 3100, None),
        (t2, 10, "IF", "GEARE", 15.0, "+", 3100, None),
        (t2, 20, "TF", "BEFOR", 5.0, "+", 2600, None),
        (t2, 21, "TF", "LANDD", 2.0, "V", 1140, angle),
        (t2, 30, "TF", "RW28", 0.0 - map_offset_nm, None, 605, angle),
        (t2, 40, "CA", None, None, "+", 1100, None),
        (t2, 50, "DF", "GANLE", -3.0, "+", 3100, None),
    ]
    for trans, seq, pt, fix, before, desc, alt, ang in legs:
        lat, lon = (None, None) if before is None else (0.0, lon_before_map(before))
        cols = "transition_id, seq, path_term, fix_id, fix_lat, fix_lon, alt_desc, alt1_ft, flags"
        vals = [trans, seq, pt, fix, lat, lon, desc, alt, 0]
        if with_vertical:
            cols += ", vertical_angle_deg"
            vals.append(ang)
        if threshold_elev is not False:
            cols += ", threshold_elev_ft"
            vals.append(threshold_elev if fix == "RW28" else None)
        con.execute(f"INSERT INTO legs ({cols}) VALUES ({', '.join('?' * len(vals))})", vals)
    if with_vertical:
        for level, ok in levels:
            con.execute("INSERT INTO service_levels VALUES (?, ?, ?)", (proc_id, level, ok))
