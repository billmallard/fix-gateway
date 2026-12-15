"""A recorded flight as a Garmin G3X Touch CSV (BRF55, AER-7863, fix-gateway#472).

The header is held to a published G3X Touch log (tests/fixtures/g3x): the
fixed block name for name, and the unit of every engine column the reference
also has.  A flight recorded by the real data_recorder from the real database
converts with a blank, never a zero, for a key nothing wrote, a key that
failed, and a key the recording does not hold; a key written as 0 stays 0.
"""

import csv
import datetime
import io
import json
import os
import re
import threading
import time

from fixgw.plugins import data_recorder
from fixgw.plugins.data_recorder import g3x, segments

REFERENCE = os.path.join(os.path.dirname(__file__), "..", "..", "fixtures", "g3x", "g3x_touch_header.csv")
# The #airframe_info fields the reference log carries; the open-source
# g3xtools refuses a log missing any but engine_cycles.
AIRFRAME_FIELDS = ["log_version", "log_content_version", "product", "aircraft_ident",
                   "unit_software_part_number", "software_version", "system_id", "unit",
                   "airframe_hours", "engine_hours", "engine_cycles"]


def reference():
    with open(REFERENCE, newline="") as f:
        display, short = list(csv.reader(f))
    return display, short


def unit(name):
    m = re.search(r"\(([^)]*)\)\s*$", name)
    return m.group(1) if m else None


def parse(text):
    lines = text.splitlines()
    return lines[0], next(csv.reader([lines[1]])), next(csv.reader([lines[2]])), [
        r for r in csv.reader(lines[3:])]


def test_fixed_block_is_the_reference_logs():
    display, short = reference()
    assert [c[0] for c in g3x.COLUMNS[:g3x.FIXED]] == display[:g3x.FIXED]
    assert [c[1] for c in g3x.COLUMNS[:g3x.FIXED]] == short[:g3x.FIXED]


def test_engine_columns_carry_the_reference_logs_units():
    display, short = reference()
    by_short = {s: d for s, d in zip(short, display) if s}
    matched = 0
    for name, key, *_ in g3x.COLUMNS[g3x.FIXED:]:
        if key in by_short:
            assert unit(name) == unit(by_short[key]), key
            matched += 1
    # Every engine column but FQty2 (the reference airframe has tanks 1 and 3)
    assert matched == len(g3x.COLUMNS) - g3x.FIXED - 1


def test_header_has_every_airframe_info_field_and_one_name_per_column():
    info, names, keys, _ = parse("".join(g3x.header("N123AB")))
    assert info.startswith("#airframe_info,")
    assert re.findall(r'(\w+)="', info) == AIRFRAME_FIELDS
    assert 'aircraft_ident="N123AB"' in info
    assert len(names) == len(keys) == len(g3x.COLUMNS)


def write_segment(root, opened, index, lines, frequency=500):
    path = segments.segment_path(str(root), opened, index)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(json.dumps({"frequency": str(frequency), "starttime": opened.isoformat()}) + "\n")
        for line in lines:
            f.write(line if isinstance(line, str) else json.dumps(line) + "\n")
    return path


def good(v):
    return [v, 0, 0, 0, 0, 0]


def column(rows, short):
    i = [c[1] for c in g3x.COLUMNS].index(short)
    return [r[i] for r in rows]


def test_a_run_is_one_csv_across_its_segments_with_one_row_a_second(tmp_path):
    t0 = datetime.datetime(2026, 12, 11, 14, 0, 0)
    snap = {"IAS": good(0.0), "VS": good(0.0)}
    # Four intervals of 500 ms in each segment, then a second run
    write_segment(tmp_path, t0, 0, [snap] + [{"IAS": good(90.0 + n)} for n in range(3)])
    t1 = t0 + datetime.timedelta(seconds=2)
    write_segment(tmp_path, t1, 1, [dict(snap, IAS=good(95.0))] + [{"IAS": good(96.0 + n)} for n in range(3)])
    write_segment(tmp_path, t0 + datetime.timedelta(hours=1), 0, [snap, {"IAS": good(50.0)}])
    runs = segments.runs(str(tmp_path))
    assert [len(r) for r in runs] == [2, 1]

    out = io.StringIO()
    n = g3x.export(runs[0], out, utc_offset=g3x.parse_offset("-05:00"))
    _, _, _, rows = parse(out.getvalue())
    assert n == len(rows) == 4
    assert column(rows, "Lcl Time") == ["14:00:00", "14:00:01", "14:00:02", "14:00:03"]
    assert column(rows, "UTC Time") == ["19:00:00", "19:00:01", "19:00:02", "19:00:03"]
    assert set(column(rows, "UTCOfst")) == {"-05:00"}
    # Each row is the state at the first interval of its second with a
    # value: the snapshot at 14:00:00.0 has none written yet, 14:00:00.5
    # does.  The new segment's snapshot carries IAS on, written before it.
    assert column(rows, "IAS") == ["90.0", "91.0", "95.0", "97.0"]
    assert all(len(r) == len(g3x.COLUMNS) for r in rows)


def test_missing_failed_and_unwritten_keys_are_blank_and_zero_stays_zero(tmp_path):
    t0 = datetime.datetime(2026, 12, 11, 14, 0, 0)
    snapshot = {"VS": good(0.0), "CHT15": good(0.0), "PITCH": good(0.0), "OILT1": good(0.0)}
    lines = [snapshot]
    for n in range(8):
        line = {"VS": good(0.0), "OILT1": good(100.0)}
        # PITCH writes good, then fails
        line["PITCH"] = good(2.5) if n < 4 else [2.5, 0, 0, 0, 1, 0]
        lines.append(line)
    lines.append('{"VS":[0.0,0,0,0,')  # a torn last line
    write_segment(tmp_path, t0, 0, lines)
    _, _, _, rows = parse(_export(tmp_path))
    assert len(rows) == 5
    assert column(rows, "VSpd") == ["0"] * 5  # a real zero
    assert column(rows, "E1 OilT") == ["212"] * 5  # 100 C
    assert set(column(rows, "E1 CHT5")) == {""}  # only in the snapshot
    assert set(column(rows, "E1 CHT6")) == {""}  # not recorded at all
    assert column(rows, "Pitch") == ["2.50", "2.50", "2.50", "", ""]


def test_rows_start_at_the_first_value_and_a_gap_later_stays(tmp_path):
    t0 = datetime.datetime(2026, 12, 11, 14, 0, 0)
    # 500 ms intervals: nothing written until 2.5 s, a failure at 3.5 s
    lines = [{"IAS": good(0.0)}, {}, {}, {}, {}, {"IAS": good(80.0)}, {}, {"IAS": [80.0, 0, 0, 0, 1, 0]}, {},
             {}, {"IAS": good(81.0)}]
    write_segment(tmp_path, t0, 0, lines)
    _, _, _, rows = parse(_export(tmp_path))
    assert column(rows, "Lcl Time") == ["14:00:02", "14:00:03", "14:00:04", "14:00:05"]
    assert column(rows, "IAS") == ["80.0", "80.0", "", "81.0"]


def _export(root):
    out = io.StringIO()
    g3x.export(segments.runs(str(root))[0], out, utc_offset=datetime.timedelta(0))
    return out.getvalue()


def test_a_flight_recorded_by_the_real_recorder(database, tmp_path):
    """The real recorder on the real database, fed like a source for about
    3 s; CHT15 and CHT16 are never written and must never export, though
    the snapshot holds them at 0.0 (32 F) with good flags."""
    rec = data_recorder.Plugin("data_recorder", {
        "CONFIGPATH": str(tmp_path), "filepath": "{CONFIG}/fdr", "frequency": 100,
        "key_prefixes": "all", "flush_seconds": 0}, {})
    stop = threading.Event()

    def feed():
        n = 0
        while not stop.is_set():
            n += 1
            database.write("LAT", 34.9 + n * 1e-4)
            database.write("LONG", -120.4)
            database.write("GS", 100.0)
            database.write("VS", 0.0)
            database.write("OILT1", 100.0)
            database.write("OILP1", 55.0)
            database.write("TACH1", 2400.0)
            for c in range(1, 5):
                database.write("CHT1%d" % c, 180.0)
            time.sleep(0.05)

    rec.run()
    feeder = threading.Thread(target=feed)
    feeder.start()
    try:
        time.sleep(3.2)
    finally:
        stop.set()
        feeder.join()
        rec.stop()

    runs = segments.runs(str(tmp_path / "fdr"))
    assert len(runs) == 1
    text = _export(tmp_path / "fdr")
    _, _, _, rows = parse(text)
    assert len(rows) >= 3
    written = rows
    assert set(column(written, "VSpd")) == {"0"}
    assert set(column(written, "E1 OilT")) == {"212"}
    assert set(column(written, "E1 OilP")) == {"55"}
    assert set(column(written, "E1 CHT1")) == {"356"}
    for never in ("E1 CHT5", "E1 CHT6", "E1 EGT1", "IAS", "SelIAS"):
        assert set(column(rows, never)) == {""}, never
    assert all(re.fullmatch(r"\+34\.9\d{6}", v) for v in column(written, "Latitude"))


# The FIX unit each mapped key must carry for its column's unit to be right
FIX_UNITS = {
    "LAT": "deg", "LONG": "deg", "GS": "knots", "TRACK": "deg", "HEAD": "deg", "GPS_SATS_TRACKED": "",
    "PALT": "ft", "ALT": "ft", "VS": "ft/min", "IAS": "knots", "TAS": "knots", "PITCH": "deg",
    "ROLL": "deg", "ALAT": "g", "ANORM": "g", "HEADBUG": "deg", "ALTSEL": "ft", "VSSEL": "ft/min",
    "IASSEL": "knots", "BARO": "inHg", "MAGVAR": "deg", "OAT": "degC", "DALT": "ft", "AGL": "ft",
    "WINDSPD": "knots", "WINDDIR": "deg", "OILT1": "degC", "OILP1": "psi", "FUELP1": "psi",
    "TACH1": "RPM", "MAP1": "inHg", "FUELF1": "gal/hr", "FUELQ1": "gal", "FUELQ2": "gal",
    "FUELQ3": "gal", "VOLT": "volt", "CURRNT": "amps",
}


def test_every_mapped_key_is_stock_with_the_unit_the_column_assumes(database):
    mapped = [c[2] for c in g3x.COLUMNS if c[2] is not None]
    for key in mapped:
        units = database.get_raw_item(key).units
        if key.startswith(("CHT", "EGT")):
            assert units == "degC", key
        else:
            assert units == FIX_UNITS[key], key
    # Every converted column is a Celsius key
    for _, _, key, _, convert in g3x.COLUMNS:
        if convert is g3x._f_from_c:
            assert database.get_raw_item(key).units == "degC", key
