#  SPDX-License-Identifier: GPL-2.0-or-later
#
# A recorded flight as a Garmin G3X Touch data log (BRF55, CAP-309,
# fix-gateway#472), so an owner can upload it to FlySto or Savvy with no
# cloud of ours in between.
"""fixgw.plugins.data_recorder.g3x: convert a gateway run's recordings to a
Garmin G3X Touch CSV data log.

The layout follows a published G3X Touch log (GDU 460, software 9.14,
``log_version="1.00"``, ``log_content_version="1.02"``): an
``#airframe_info`` line, a row of display names with their units, a row of
short column keys (the row importers match on), then one row a second.  The
first 71 columns are the G3X Touch's fixed block, in its order and with its
names; the engine block after them uses the G3X's names for the stock FIX
engine keys.  ``tests/fixtures/g3x/`` holds the reference header and where it
came from.

One gateway run is one flight, as a G3X writes one log per power-up: the run
is read through :func:`segments.runs`, the recorder's own definition of its
files.

A cell is blank, never zero, when the key is not in the recording, when the
recording never saw a plugin write it, or when the key is old, bad or failed
at that second.  "Saw a write" means the key appeared, with good flags, in an
interval line rather than only in a segment's opening snapshot: the snapshot
holds every key, written or not, and a key no source writes sits there at its
initial value.  So a setting written before the recorder started and never
changed during the run (a persisted BARO, say) exports blank.  One gap: after
a write the disk cap dropped, the recorder writes every key again with no
header, and that line reads as writes.  A key no source writes is old by then
unless its tol is 0, so only an unwritten tol-0 key (HEADBUG, ALTSEL, VSSEL,
IASSEL, BARO here) can then export its initial value.

Rows before the first with any value are left out: a gateway run starts
before its sources do.  A blank row later in the run stays, as a gap would
otherwise read as continuous data.

Each row's time is the segment's start plus its interval count times the
recording frequency, as playback replays it; intervals the disk cap dropped
are not in the file, so rows after them run early by that much.

Usage::

    python3 -m fixgw.plugins.data_recorder.g3x RECORDING.json [-o OUT.csv]
    python3 -m fixgw.plugins.data_recorder.g3x --list FDR_DIRECTORY

A recording names its whole run: the converter starts from that run's first
segment.
"""

import argparse
import datetime
import json
import math
import os
import re
import sys

from . import segments

LOG_VERSION = "1.00"
LOG_CONTENT_VERSION = "1.02"
PRODUCT = "fix-gateway"


def _f_from_c(c):
    return c * 9.0 / 5.0 + 32.0


def _nonzero(v):
    # IASSEL: 0 is "not set"
    return None if v == 0 else v


# (display name with units, short key, FIX key or None, decimals, convert)
# The first 71 rows are the G3X Touch fixed block, names exactly as the
# reference log has them; a None FIX key is a column the gateway has no
# source for, always blank.
COLUMNS = [
    ("Date (yyyy-mm-dd)", "Lcl Date", None, None, None),
    ("Time (hh:mm:ss)", "Lcl Time", None, None, None),
    ("UTC Time (hh:mm:ss)", "UTC Time", None, None, None),
    ("UTC Offset (hh:mm)", "UTCOfst", None, None, None),
    ("Latitude (deg)", "Latitude", "LAT", 7, None),
    ("Longitude (deg)", "Longitude", "LONG", 7, None),
    # The gateway has an ellipsoid height, not the G3X's GPS altitude.
    ("GPS Altitude (ft)", "AltGPS", None, 0, None),
    ("GPS Fix Status", "GPSfix", None, None, None),
    ("GPS Time of Week (sec)", "", None, None, None),
    ("GPS Ground Speed (kt)", "GndSpd", "GS", 1, None),
    ("GPS Ground Track (deg)", "TRK", "TRACK", 0, None),
    ("GPS Velocity E (m/sec)", "GPSVelE", None, None, None),
    ("GPS Velocity N (m/sec)", "GPSVelN", None, None, None),
    ("GPS Velocity U (m/sec)", "GPSVelU", None, None, None),
    ("Magnetic Heading (deg)", "HDG", "HEAD", 1, None),
    ("GPS PDOP", "PDOP", None, None, None),
    ("GPS Sats", "", "GPS_SATS_TRACKED", 0, None),
    ("Pressure Altitude (ft)", "AltP", "PALT", 0, None),
    ("Baro Altitude (ft)", "AltInd", "ALT", 0, None),
    ("Vertical Speed (ft/min)", "VSpd", "VS", 0, None),
    ("Indicated Airspeed (kt)", "IAS", "IAS", 1, None),
    ("True Airspeed (kt)", "TAS", "TAS", 0, None),
    ("Pitch (deg)", "Pitch", "PITCH", 2, None),
    ("Roll (deg)", "Roll", "ROLL", 2, None),
    ("Lateral Acceleration (G)", "LatAc", "ALAT", 3, None),
    ("Normal Acceleration (G)", "NormAc", "ANORM", 3, None),
    ("Selected Heading (deg)", "SelHDG", "HEADBUG", 0, None),
    ("Selected Altitude (ft)", "SelALT", "ALTSEL", 0, None),
    ("Selected Vertical Speed (ft/min)", "SelVSpd", "VSSEL", 0, None),
    ("Selected Airspeed (kt)", "SelIAS", "IASSEL", 0, _nonzero),
    ("Baro Setting (inch Hg)", "Baro", "BARO", 2, None),
    ("COM Frequency (MHz)", "COM1", None, None, None),
    ("Active Nav Source", "NavSrc", None, None, None),
    ("Nav Annunciation", "", None, None, None),
    ("Nav Identifier", "NavIdent", None, None, None),
    ("Nav Distance (nm)", "NavDist", None, None, None),
    ("Nav Bearing (deg)", "NavBrg", None, None, None),
    ("Nav Course (deg)", "NavCRS", None, None, None),
    ("Nav Cross Track Distance (nm)", "NavXTK", None, None, None),
    ("Horizontal CDI Deflection", "HCDI", None, None, None),
    ("Horizontal CDI Full Scale (ft)", "", None, None, None),
    ("Horizontal CDI Scale", "", None, None, None),
    ("Vertical CDI Deflection", "VCDI", None, None, None),
    ("Vertical CDI Full Scale (ft)", "", None, None, None),
    ("VNAV CDI Deflection", "VNAV CDI", None, None, None),
    ("VNAV Altitude (ft)", "VNAVAlt", None, None, None),
    ("Autopilot State", "", None, None, None),
    ("FD Lateral Mode", "", None, None, None),
    ("FD Vertical Mode", "", None, None, None),
    ("FD Roll Command (deg)", "", None, None, None),
    ("FD Pitch Command (deg)", "", None, None, None),
    ("FD Altitude (ft)", "", None, None, None),
    ("AP Roll Command (deg)", "", None, None, None),
    ("AP Pitch Command (deg)", "", None, None, None),
    ("AP VS Command (ft/min)", "", None, None, None),
    ("AP Altitude Command (ft)", "", None, None, None),
    ("AP Roll Torque (%)", "", None, None, None),
    ("AP Pitch Torque (%)", "", None, None, None),
    ("AP Pitch Trim Motor", "", None, None, None),
    # Both are positive west: the reference log reads -3.1 at EDLD,
    # where the variation is about 3 degrees east.
    ("Magnetic Variation (deg)", "MagVar", "MAGVAR", 1, None),
    ("Outside Air Temp (deg C)", "OAT", "OAT", 1, None),
    ("Density Altitude (ft)", "AltD", "DALT", 0, None),
    ("Height Above Ground (ft)", "AGL", "AGL", 0, None),
    ("Wind Speed (kt)", "WndSpd", "WINDSPD", 0, None),
    ("Wind Direction (deg)", "WndDr", "WINDDIR", 0, None),
    ("AHRS Status", "", None, None, None),
    ("AHRS Dev (%)", "", None, None, None),
    ("Magnetometer Status", "", None, None, None),
    ("Network Status", "", None, None, None),
    ("Transponder Code", "", None, None, None),
    ("Transponder Mode", "", None, None, None),
    # Engine block.  A G3X names these per installation; these are its
    # names for engine 1 (E1), in degrees F as a US-unit G3X logs them.
    ("Oil Temp (deg F)", "E1 OilT", "OILT1", 0, _f_from_c),
    ("Oil Press (PSI)", "E1 OilP", "OILP1", 0, None),
    ("Fuel Press (PSI)", "E1 FPres", "FUELP1", 1, None),
    ("RPM", "E1 RPM", "TACH1", 0, None),
    ("Manifold Press (inch Hg)", "E1 MAP", "MAP1", 1, None),
    ("Fuel Flow (gal/hour)", "E1 FFlow", "FUELF1", 1, None),
    ("Fuel Qty 1 (gal)", "FQty1", "FUELQ1", 1, None),
    ("Fuel Qty 2 (gal)", "FQty2", "FUELQ2", 1, None),
    ("Fuel Qty 3 (gal)", "FQty3", "FUELQ3", 1, None),
    ("Volts 1", "Volts1", "VOLT", 1, None),
    ("Amps", "Amps1", "CURRNT", 1, None),
] + [("CHT%d (deg F)" % n, "E1 CHT%d" % n, "CHT1%d" % n, 0, _f_from_c) for n in range(1, 7)] + [
    ("EGT%d (deg F)" % n, "E1 EGT%d" % n, "EGT1%d" % n, 0, _f_from_c) for n in range(1, 7)
]

#: The fixed block's width: COLUMNS[:FIXED] match the reference log exactly.
FIXED = 71


def _cell(state, key, decimals, convert):
    v = state.get(key)
    if v is None:
        return ""
    if convert is not None:
        v = convert(v)
        if v is None:
            return ""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return ""
    if decimals == 7:
        return "%+.7f" % v
    return "%.*f" % (decimals, v)


def _offset(local, utc_offset):
    """The UTC offset at local time *local*: *utc_offset* if given, else
    this box's zone, which is where the recorder ran."""
    if utc_offset is not None:
        return utc_offset
    off = local.astimezone().utcoffset()
    return off if off is not None else datetime.timedelta(0)


def _fmt_offset(off):
    minutes = int(off.total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    return "%s%02d:%02d" % (sign, abs(minutes) // 60, abs(minutes) % 60)


def parse_offset(text):
    """"+HH:MM" or "-HH:MM" as a timedelta."""
    m = re.fullmatch(r"([+-])(\d{1,2}):(\d{2})", text.strip())
    if not m:
        raise ValueError("a UTC offset is +HH:MM or -HH:MM, not %r" % text)
    off = datetime.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return -off if m.group(1) == "-" else off


def _quoted(v):
    return str(v).replace('"', "").replace(",", " ").replace("\n", " ")


def header(ident="", software_version=""):
    """The three header lines, each ending in a newline."""
    from fixgw import __version__

    info = [
        ("log_version", LOG_VERSION),
        ("log_content_version", LOG_CONTENT_VERSION),
        ("product", PRODUCT),
        ("aircraft_ident", ident),
        ("unit_software_part_number", ""),
        ("software_version", software_version or __version__),
        ("system_id", ""),
        ("unit", ""),
        ("airframe_hours", ""),
        ("engine_hours", ""),
        ("engine_cycles", ""),
    ]
    return [
        "#airframe_info," + ",".join('%s="%s"' % (k, _quoted(v)) for k, v in info) + "\n",
        ",".join(c[0] for c in COLUMNS) + "\n",
        ",".join(c[1] for c in COLUMNS) + "\n",
    ]


def _lines(path):
    """(header or None, data dict or None) for each line of a segment.  A
    line that does not parse (a torn last line after a power cut) is
    (None, None): it still took its interval."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                doc = json.loads(line)
            except ValueError:
                yield None, None
                continue
            if isinstance(doc, dict) and "starttime" in doc and "frequency" in doc:
                yield doc, None
            elif isinstance(doc, dict):
                yield None, doc
            else:
                yield None, None


def rows(run, utc_offset=None):
    """The data rows, one a second, of a run (a list of Segments in order),
    each a list of cell strings."""
    state = {}  # key -> value while live, absent while not
    seen = set()  # keys seen written in an interval line with good flags
    last_sec = None
    for seg in run:
        start = None
        freq = None
        n = 0
        first = True
        for head, data in _lines(seg.path):
            if head is not None:
                try:
                    start = datetime.datetime.fromisoformat(head["starttime"])
                    freq = float(head["frequency"]) / 1000.0
                except (TypeError, ValueError):
                    start = None
                n = 0
                first = True
                continue
            if start is None or not freq or freq <= 0:
                continue
            t = start + datetime.timedelta(seconds=n * freq)
            n += 1
            if data is None:
                continue
            # The first line after a header is a snapshot of every key: no
            # evidence that anything wrote one.
            is_snapshot = first
            first = False
            for key, rec in data.items():
                if not isinstance(rec, list) or len(rec) < 5:
                    continue
                value = rec[0]
                old, bad, fail = (bool(x) for x in rec[2:5])
                good = not (old or bad or fail)
                if good and not is_snapshot:
                    seen.add(key)
                if good:
                    state[key] = value
                else:
                    state.pop(key, None)
            sec = t.replace(microsecond=0)
            if last_sec is not None and sec <= last_sec:
                continue
            live = {k: v for k, v in state.items() if k in seen}
            out = []
            for display, short, key, decimals, convert in COLUMNS:
                out.append("" if key is None else _cell(live, key, decimals, convert))
            if last_sec is None and not any(out):
                # Nothing to say yet: the log starts at the first row with
                # a value, as a G3X's starts with its sensors already up
                continue
            last_sec = sec
            off = _offset(sec, utc_offset)
            utc = sec - off
            out[0] = sec.strftime("%Y-%m-%d")
            out[1] = sec.strftime("%H:%M:%S")
            out[2] = utc.strftime("%H:%M:%S")
            out[3] = _fmt_offset(off)
            yield out


def file_name(run, ident=""):
    """A G3X-style name, log_YYYYMMDD_HHMMSS_<ident>.csv, from the run's
    first segment's local opening time."""
    tag = re.sub(r"[^A-Za-z0-9]", "", ident or "") or "FIXGW"
    return "log_%s_%s.csv" % (run[0].opened.strftime("%Y%m%d_%H%M%S"), tag)


def export(run, out, ident="", utc_offset=None):
    """Write a run as a G3X CSV to the text stream *out*; the row count."""
    for line in header(ident):
        out.write(line)
    count = 0
    for r in rows(run, utc_offset):
        out.write(",".join(r) + "\n")
        count += 1
    return count


def run_of(path):
    """The run, oldest segment first, that the recording at *path* is part
    of: found among the recordings in its directory tree."""
    seg = segments.parse(path)
    if seg is None:
        raise ValueError("%s is not a recording" % path)
    # The tree is <root>/YYYY/MM/DD/<name> for a segment
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(path)))))
    target = os.path.abspath(path)
    for run in segments.runs(root):
        if any(os.path.abspath(s.path) == target for s in run):
            return run
    raise ValueError("%s is not under a recordings directory" % path)


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="python3 -m fixgw.plugins.data_recorder.g3x",
        description="Convert a recorded flight (one gateway run) to a Garmin G3X Touch CSV data log.",
    )
    p.add_argument("recording", help="any segment of the run, or with --list the recordings directory")
    p.add_argument("-o", "--output", help="the CSV to write; default the G3X-style name in the current "
                   "directory, - for standard output")
    p.add_argument("--ident", default="", help="aircraft ident for the header and file name")
    p.add_argument("--utc-offset", help="+HH:MM, or =-HH:MM for a negative one; default this box's "
                   "time zone at the recorded time")
    p.add_argument("--list", action="store_true", help="list the runs under a recordings directory")
    args = p.parse_args(argv)
    if args.list:
        for run in segments.runs(args.recording):
            print("%s  %d segment(s)  %s" % (run[0].opened.isoformat(sep=" "), len(run), run[0].path))
        return 0
    try:
        offset = parse_offset(args.utc_offset) if args.utc_offset else None
        run = run_of(args.recording)
    except ValueError as e:
        p.error(str(e))
    if args.output == "-":
        n = export(run, sys.stdout, args.ident, offset)
    else:
        target = args.output or file_name(run, args.ident)
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            n = export(run, f, args.ident, offset)
        print("%s: %d rows from %d segment(s)" % (target, n, len(run)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
