# Ownship writers: the GDL90 Ownship Report (0x0A) and Ownship Geometric
# Altitude (0x0B) into the STX key block (config/database/stratux.yaml), and,
# with position_slot set, into that position slot (SlotWriter, STXPOS1).
#
# The STX keys are the receiver's own and never the canonical
# LAT/LONG/TRACK/ALT (Bill's ruling on GDL1, packet AER-5615): position is
# source-selected, so a second GPS source must never fight this one for a
# key.  The slot is how the receiver's position reaches LAT/LONG: compute's
# position select copies it (SRC5a, doc/position_source.md).
#
# A field the ICD marks unavailable is written with bad set, never as a
# number a reader could take at face value: 0 for a measurement, and the
# key's maximum for an uncertainty (STXRC, STXEPU, STXVFOM), so a reader that
# ignores the flag still sees the worst figure, not a perfect one.
#
# Citations are G§ as in gdl90.py.

from fixgw.plugins.stratux import gdl90

KEYS = (
    "STXLAT",
    "STXLONG",
    "STXPALT",
    "STXGS",
    "STXTRACK",
    "STXVS",
    "STXAIR",
    "STXNIC",
    "STXNACP",
    "STXRC",
    "STXEPU",
    "STXGALT",
    "STXVFOM",
    "STXVWARN",
)

TRUE_TRACK = 1  # G§3.5.1.5 Table 9, m bits 1-0


# (value, bad) for each 0x0A key, from a decoded report.  `worst` maps an
# uncertainty key to its maximum.
def report_values(r, worst):
    rc = None if r.pos_bad else gdl90.NIC_RC_M.get(r.nic)
    epu = gdl90.NACP_EPU_M.get(r.nacp)
    track_bad = r.ttype != TRUE_TRACK
    return {
        "STXLAT": (0.0 if r.pos_bad else r.lat, r.pos_bad),
        "STXLONG": (0.0 if r.pos_bad else r.lon, r.pos_bad),
        "STXPALT": (0.0 if r.alt_bad else r.alt, r.alt_bad),
        "STXGS": (0.0 if r.gs_bad else r.gs, r.gs_bad),
        # Heading (m = 2 or 3) is not track, so only a true track is written.
        "STXTRACK": (0.0 if track_bad else r.trk, track_bad),
        "STXVS": (0 if r.vs_bad else r.vs, r.vs_bad),
        "STXAIR": (r.airborne, False),
        "STXNIC": (0 if r.nic > 11 else r.nic, r.nic > 11),
        "STXNACP": (0 if r.nacp > 11 else r.nacp, r.nacp > 11),
        "STXRC": (worst["STXRC"] if rc is None else rc, rc is None),
        "STXEPU": (worst["STXEPU"] if epu is None else epu, epu is None),
    }


def geo_values(g, worst):
    return {
        "STXGALT": (g.alt, False),
        "STXVFOM": (worst["STXVFOM"] if g.vfom_bad else g.vfom, g.vfom_bad),
        "STXVWARN": (g.vwarn, False),
    }


class OwnshipWriter(object):
    # Raises KeyError naming the first STX key the database lacks.
    def __init__(self, get_item):
        self.items = {key: get_item(key) for key in KEYS}
        self.worst = {
            key: self.items[key].max for key in ("STXRC", "STXEPU", "STXVFOM")
        }

    def handle(self, msg):
        if not msg:
            return
        if msg[0] == gdl90.OWNSHIP:
            r = gdl90.parse_report(msg)
            if r is not None:
                self._write(report_values(r, self.worst))
        elif msg[0] == gdl90.GEO_ALTITUDE:
            g = gdl90.parse_geo_altitude(msg)
            if g is not None:
                self._write(geo_values(g, self.worst))

    def _write(self, values):
        for key, (value, bad) in values.items():
            self.items[key].set(value, bad=bad)



M_TO_FT = 1 / 0.3048


# Whether a report carries a fix the position select may use.  NIC and NACp
# 0 are "unknown" and 12-15 unused (G§3.5.1.6 Table 10), so either one
# there is no fix (Bill, fix-gateway#685, 2026-12-25).  Stratux sends NIC 8 always and NACp 0 without a fix of its
# own, which covers the report it builds from our own transponder's ADS-B
# Out when its GPS is lost: that is another receiver's position, never this
# slot's (main/gen_gdl90.go makeOwnshipReport, main/gps.go isGPSValid).
def has_fix(r):
    return not r.pos_bad and 1 <= r.nic <= 11 and 1 <= r.nacp <= 11


class SlotWriter(object):
    """The receiver's own fix into position slot ``slot`` (GPSnLAT and the
    rest, fixgw.position), beside the STX block.

    A report with a fix writes the position, ground speed, true track,
    GPSnFIX_TYPE 2 and GPSnACCURACY_HORIZ, the NACp's EPU bound in feet
    (G§3.5.1.6 Table 10, gdl90.NACP_EPU_M).  GDL90 says nothing of 2-D or
    3-D, so the fix type is 2, the most the report shows.  A report without a
    fix writes GPSnFIX_TYPE 0 only, so the select finds the slot unhealthy at
    once and the rest goes old by its tol, as gpsd's does.

    The 0x0B height is above the WGS-84 ellipsoid (G§3.8), so it writes
    GPSnELLIPSOID_ALT, unless the ForeFlight ID message says the receiver
    sends MSL, when it writes GPSnTALT.  Stratux sends the ellipsoid, so its
    slot has no TALT.  Neither is written without a fix."""

    def __init__(self, write, slot):
        self.write = write
        self.slot = slot
        self.fix = False
        self.geo_msl = False

    def handle(self, msg):
        if not msg:
            return
        if msg[0] == gdl90.OWNSHIP:
            r = gdl90.parse_report(msg)
            if r is not None:
                self.report(r)
        elif msg[0] == gdl90.GEO_ALTITUDE:
            g = gdl90.parse_geo_altitude(msg)
            if g is not None and self.fix:
                self.geo(g)
        elif msg[0] == gdl90.FOREFLIGHT:
            msl = gdl90.parse_ff_geo_msl(msg)
            if msl is not None:
                self.geo_msl = msl

    def report(self, r):
        self.fix = has_fix(r)
        if not self.fix:
            self.write("GPS%dFIX_TYPE" % self.slot, 0)
            return
        self.write("GPS%dLAT" % self.slot, r.lat)
        self.write("GPS%dLONG" % self.slot, r.lon)
        if not r.gs_bad:
            self.write("GPS%dGS" % self.slot, r.gs)
        # Heading (m = 2 or 3) is not track, as for STXTRACK.
        if r.ttype == TRUE_TRACK:
            self.write("GPS%dTRACK" % self.slot, r.trk)
        self.write("GPS%dACCURACY_HORIZ" % self.slot, gdl90.NACP_EPU_M[r.nacp] * M_TO_FT)
        self.write("GPS%dFIX_TYPE" % self.slot, 2)

    def geo(self, g):
        if self.geo_msl:
            self.write("GPS%dTALT" % self.slot, g.alt)
        else:
            self.write("GPS%dELLIPSOID_ALT" % self.slot, g.alt)
