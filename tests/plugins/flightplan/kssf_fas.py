"""KSSF RNAV (GPS) RWY 28 with its real FAS data block, for the VNAV2c tests.

Everything here is the FAA's CIFP as makerplane-data decodes it
(makerplane-data ``tests/fixtures/cifp/FAACIFP18``, built with
``packtools.build.procedures`` at e68bbdd): the fixes of the R28 final, the
SBAS level-of-service record ``ALPV ALNAV/VNAV ALNAV``, and the ``PP``
record's FAS block, whose published CRC is A433594C:

    SUSAP KSSFK4PR28   RW28 001 0000W28A0N2920080300W09827562295+01467
    0300N2920274035W09829357460106751224000400F400500A433594C...

LTP 29 20 08.0300 N, 098 27 56.2295 W, 146.7 m above the ellipsoid (172.2 m
orthometric in the continuation: the geoid is 25.5 m below it here); FPAP
29 20 27.4035 N, 098 29 35.7460 W; 3.00 deg; TCH 40.0 ft; course width
106.75 m; length offset 1224 m; HAL 40.0 m; VAL 50.0 m; reference path
W28A. The PAMR blocks are two more from the same fixture: R08-Y (LPV), whose
LTP longitude is the one record off the block's 0.0005 arc-second grid
(makerplane-data docs/fas_blocks.md), and R08-Z (LP, VAL 0).

The golden heights below are worked independently of the engine's 3-D
geometry: a point D nm before the GPIP, on the final course, is on the
glidepath at ellipsoid height

    h = 146.7 m + D tan(3.00 deg) + (D - G)^2 / 2R

where G = 40 ft / tan(3.00 deg) = 763.25 ft (232.64 m) is how far the GPIP
lies beyond the LTP toward the FPAP, and R = 6371 km. The path is a straight
line in space rising at the GPA from the GPIP, which lies in the LTP's
local level plane; the aircraft is D - G before the LTP, and the earth falls
away below that plane by (D - G)^2 / 2R, 4.0 m at 4 nm. Over the LTP the
path is 40 ft (the TCH) up.
"""

import math
import sqlite3

import fixgw.geo as geo
import fixgw.plugins.flightplan.engine as engine

CYCLE = "2611"
FT_PER_M = 1.0 / 0.3048
EARTH_R_M = 6371000.0

#: The KSSF R28 block's columns, as makerplane-data stores them.
KSSF_FAS = {
    "airport": "KSSF", "area": "USA", "approach_ident": "R28", "runway": "RW28", "route_indicator": None,
    "approach_type": "LPV", "operation_type": 0, "sbas_provider": 0, "ref_path_data_selector": 0,
    "ref_path_ident": "W28A", "apd": 0, "ltp_lat": 29.3355638889, "ltp_lon": -98.4656193056,
    "ltp_ellipsoid_height_m": 146.7, "ltp_orthometric_height_m": 172.2, "fpap_lat": 29.3409454167,
    "fpap_lon": -98.4932627778, "fpap_ellipsoid_height_m": None, "fpap_orthometric_height_m": 172.2,
    "glidepath_angle_deg": 3.0, "tch": 40.0, "tch_units": "F", "course_width_m": 106.75,
    "length_offset_m": 1224, "hal_m": 40.0, "val_m": 50.0, "gnss_channel": 42747, "helicopter_course": None,
    "crc": "A433594C", "cycle": "2609",
}
PAMR_LPV_FAS = {
    "airport": "PAMR", "area": "CAN", "approach_ident": "R08-Y", "runway": "RW08", "route_indicator": "Y",
    "approach_type": "LPV", "operation_type": 0, "sbas_provider": 0, "ref_path_data_selector": 0,
    "ref_path_ident": "W08B", "apd": 0, "ltp_lat": 61.2159043056, "ltp_lon": -149.8532717778,
    "ltp_ellipsoid_height_m": 46.7, "fpap_lat": 61.2158880556, "fpap_lon": -149.8020954167,
    "glidepath_angle_deg": 3.75, "tch": 43.0, "tch_units": "F", "course_width_m": 106.75,
    "length_offset_m": 1528, "hal_m": 40.0, "val_m": 50.0, "crc": "39AFF456",
}
PAMR_LP_FAS = {
    "airport": "PAMR", "area": "CAN", "approach_ident": "R08-Z", "runway": "RW08", "route_indicator": "Z",
    "approach_type": "LP", "operation_type": 0, "sbas_provider": 0, "ref_path_data_selector": 0,
    "ref_path_ident": "W08A", "apd": 0, "ltp_lat": 61.2097526389, "ltp_lon": -149.8566911111,
    "ltp_ellipsoid_height_m": 46.7, "fpap_lat": 61.1974054167, "fpap_lon": -149.8123966667,
    "glidepath_angle_deg": 3.75, "tch": 43.0, "tch_units": "F", "course_width_m": 106.75,
    "length_offset_m": 0, "hal_m": 40.0, "val_m": 0.0, "crc": "DBD6916D",
}
#: 02A (Chilton County, AL) RNAV (GPS) RWY 8, from cycle 2613's pack: an LP
#: block with its glidepath angle and TCH coded 0, at a three-character
#: airport.
LP_02A_FAS = {
    "airport": "02A", "runway": "RW08", "route_indicator": None, "approach_type": "LP", "operation_type": 0,
    "sbas_provider": 0, "ref_path_data_selector": 0, "ref_path_ident": "W08A", "apd": 0, "ltp_lat": 32.8493730556,
    "ltp_lon": -86.6178205556, "ltp_ellipsoid_height_m": 149.5, "fpap_lat": 32.8543773611, "fpap_lon": -86.5890454167,
    "glidepath_angle_deg": 0.0, "tch": 0.0, "tch_units": "F", "course_width_m": 106.75, "length_offset_m": 1528,
    "hal_m": 40.0, "val_m": 0.0, "crc": "1D1CE6EA",
}

LTP = (KSSF_FAS["ltp_lat"], KSSF_FAS["ltp_lon"])
LTP_H_FT = KSSF_FAS["ltp_ellipsoid_height_m"] * FT_PER_M
#: The geoid above the ellipsoid at the LTP: orthometric less ellipsoidal.
GEOID_SEP_FT = (KSSF_FAS["ltp_orthometric_height_m"] - KSSF_FAS["ltp_ellipsoid_height_m"]) * FT_PER_M
TCH_FT = 40.0
GPA_DEG = 3.0
HAL_FT = 40.0 * FT_PER_M
VAL_FT = 50.0 * FT_PER_M
GPIP_BEYOND_LTP_NM = TCH_FT / FT_PER_M / math.tan(math.radians(GPA_DEG)) / 1852.0
#: The final approach course, true: LTP toward the FPAP.
COURSE_DEG = geo.bearing_deg(LTP[0], LTP[1], KSSF_FAS["fpap_lat"], KSSF_FAS["fpap_lon"])
GPIP = geo.destination_point_wgs84(LTP[0], LTP[1], COURSE_DEG, GPIP_BEYOND_LTP_NM)

#: The R28 final as CIFP codes it (the common route): ident, lat, lon,
#: alt_desc, alt1_ft, vertical angle; then the missed approach's GANLE.
LEGS = (
    ("GEARE", 29.2909, -98.23742778, "+", 3100, None),
    ("BEFOR", 29.3128, -98.34904167, "+", 2600, None),
    ("LANDD", 29.32946944, -98.43435556, "V", 1140, -3.0),
    ("RW28", 29.33556389, -98.46561944, None, 605, -3.0),
)
GANLE = (29.15015278, -98.38883333)
THRESHOLD_ELEV_FT = 565


def before_gpip(nm):
    """(lat, lon) nm before the GPIP on the final course."""
    return geo.destination_point_wgs84(GPIP[0], GPIP[1], (COURSE_DEG + 180.0) % 360.0, nm)


def before_ltp(nm):
    """(lat, lon) nm before the LTP (the MAP) on the final course."""
    return before_gpip(nm + GPIP_BEYOND_LTP_NM)


def path_height_ft(nm_before_gpip):
    """The glidepath's height above the ellipsoid nm before the GPIP, from
    the formula in the module docstring."""
    d_m = nm_before_gpip * 1852.0
    from_ltp_m = d_m - GPIP_BEYOND_LTP_NM * 1852.0
    return LTP_H_FT + (d_m * math.tan(math.radians(GPA_DEG)) + from_ltp_m ** 2 / (2.0 * EARTH_R_M)) * FT_PER_M


def route():
    flags = {"GEARE": engine.FLAG_IAF, "BEFOR": engine.FLAG_FAF, "RW28": engine.FLAG_MAP}
    alts = {"GEARE": "+3100", "BEFOR": "+2600", "LANDD": "+1140", "RW28": "@605"}
    wps = []
    for i, (ident, lat, lon, _desc, _alt, _ang) in enumerate(LEGS):
        wps.append(engine.Waypoint(ident, lat, lon, type=engine.TYPE_FIX, pt="IF" if i == 0 else "TF",
                                   alt=alts[ident], sgi=1, flags=flags.get(ident, 0) | engine.FLAG_FROM_PROCEDURE))
    wps.append(engine.Waypoint("GANLE", GANLE[0], GANLE[1], type=engine.TYPE_FIX, pt="TF", alt="+3100", sgi=2,
                               flags=engine.FLAG_MAHP | engine.FLAG_FROM_PROCEDURE))
    return wps


def segments():
    return [
        engine.Segment(engine.SEGKIND_APPROACH, "RNAV28.GEARE", "GEARE", "RW28", 1, 4, pid="R28", rwy="RW28"),
        engine.Segment(engine.SEGKIND_MISSED, "RNAV28 MA", "GANLE", "GANLE", 5, 5, pid="R28", rwy="RW28"),
    ]


SCHEMA = """
CREATE TABLE procedures (id INTEGER PRIMARY KEY, airport TEXT NOT NULL, kind TEXT NOT NULL,
    ident TEXT NOT NULL, runway TEXT, approach_type TEXT, rnp REAL, cycle TEXT NOT NULL);
CREATE TABLE transitions (id INTEGER PRIMARY KEY, proc_id INTEGER NOT NULL, role TEXT NOT NULL, ident TEXT);
CREATE TABLE legs (transition_id INTEGER NOT NULL, seq INTEGER NOT NULL, path_term TEXT NOT NULL,
    fix_id TEXT, fix_lat REAL, fix_lon REAL, alt_desc TEXT, alt1_ft INTEGER, alt2_ft INTEGER,
    flags INTEGER NOT NULL, vertical_angle_deg REAL, threshold_elev_ft INTEGER);
CREATE TABLE service_levels (proc_id INTEGER NOT NULL, level TEXT NOT NULL, authorized INTEGER NOT NULL);
"""
FAS_SCHEMA = """
CREATE TABLE fas_blocks (id INTEGER PRIMARY KEY, proc_id INTEGER, airport TEXT NOT NULL, area TEXT,
    approach_ident TEXT NOT NULL, runway TEXT NOT NULL, route_indicator TEXT, approach_type TEXT,
    operation_type INTEGER, sbas_provider INTEGER, ref_path_data_selector INTEGER, ref_path_ident TEXT,
    apd INTEGER, ltp_lat REAL, ltp_lon REAL, ltp_ellipsoid_height_m REAL, ltp_orthometric_height_m REAL,
    fpap_lat REAL, fpap_lon REAL, fpap_ellipsoid_height_m REAL, fpap_orthometric_height_m REAL,
    glidepath_angle_deg REAL, tch REAL, tch_units TEXT, course_width_m REAL, length_offset_m INTEGER,
    hal_m REAL, val_m REAL, gnss_channel INTEGER, helicopter_course INTEGER, crc TEXT NOT NULL,
    cycle TEXT NOT NULL, record TEXT NOT NULL);
"""


def write_pack(path, levels=(("LPV", 1), ("LNAV/VNAV", 1), ("LNAV", 1)), fas_rows=(KSSF_FAS,), with_fas=True,
               cycle=CYCLE, angle=-3.0):
    """A procedures.sqlite holding KSSF R28 and fas_rows, each attached to
    it. with_fas False is a pack from before makerplane-data AER-5623."""
    con = sqlite3.connect(path)
    con.executescript(SCHEMA + (FAS_SCHEMA if with_fas else ""))
    proc_id = con.execute("INSERT INTO procedures (airport, kind, ident, runway, approach_type, cycle) "
                          "VALUES ('KSSF', 'approach', 'R28', 'RW28', 'RNAV', ?)", (cycle,)).lastrowid
    trans = con.execute("INSERT INTO transitions (proc_id, role, ident) VALUES (?, 'common', NULL)",
                        (proc_id,)).lastrowid
    seq = 10
    for ident, lat, lon, desc, alt, ang in LEGS:
        con.execute("INSERT INTO legs VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)",
                    (trans, seq, "IF" if seq == 10 else "TF", ident, lat, lon, desc, alt,
                     None if ang is None else angle, THRESHOLD_ELEV_FT if ident == "RW28" else None))
        seq += 10
    con.execute("INSERT INTO legs VALUES (?, ?, 'DF', 'GANLE', ?, ?, '+', 3100, NULL, 0, NULL, NULL)",
                (trans, seq, GANLE[0], GANLE[1]))
    for level, ok in levels:
        con.execute("INSERT INTO service_levels VALUES (?, ?, ?)", (proc_id, level, ok))
    for row in fas_rows if with_fas else ():
        row = dict(row, proc_id=proc_id, cycle=row.get("cycle", cycle), record="{}")
        cols = ", ".join(row)
        con.execute(f"INSERT INTO fas_blocks ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    con.commit()
    con.close()
    return str(path)
