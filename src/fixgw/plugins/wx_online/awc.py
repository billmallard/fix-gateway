# Text products from the aviationweather.gov cache files (WXNET1).
#
# The Aviation Weather Center publishes every current METAR, TAF, PIREP and
# AIRMET/SIGMET as gzipped XML "cache files", rebuilt every minute, and asks
# bulk users to read those rather than query its API
# (https://aviationweather.gov/data/api/, "Data Cache").  Each report carries
# its own observation, issue or valid time as a full UTC date, so a product is
# dated from that, never from when it was fetched, and is stored by the same
# constructors and age rules as a FIS-B one (stratux/weather.py).  A report
# that cannot be dated is not stored.

import calendar
import re
import time
import xml.etree.ElementTree as ET
import zlib

from fixgw.plugins.stratux import weather

BASE = "https://aviationweather.gov/data/cache/"
METARS = BASE + "metars.cache.xml.gz"
TAFS = BASE + "tafs.cache.xml.gz"
PIREPS = BASE + "aircraftreports.cache.xml.gz"
ADVISORIES = BASE + "airsigmets.cache.xml.gz"

# The station a PIREP is filed against: "<id> UA" or "<id> UUA" (urgent),
# after any bulletin header the feed left on the front of the report.
PIREP_STATION_RE = re.compile(r"(?:^|\s)([0-9A-Z]{3,4}) (UUA|UA)(?=\s|$)")


def parse_time(text):
    """UTC epoch seconds from "2026-12-03T21:45:00.000Z", or None."""
    if not text:
        return None
    try:
        return float(calendar.timegm(time.strptime(text.strip()[:19], "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return None


def in_box(elem, box):
    """Whether a report's latitude and longitude are inside box (south,
    west, north, east in degrees, west past east across 180), or True with
    no box.  A report with no position is outside a box."""
    if box is None:
        return True
    try:
        lat = float(elem.findtext("latitude"))
        lon = float(elem.findtext("longitude"))
    except (TypeError, ValueError):
        return False
    south, west, north, east = box
    if not south <= lat <= north:
        return False
    if west <= east:
        return west <= lon <= east
    return lon >= west or lon <= east


def _records(xml_bytes, tag):
    root = ET.fromstring(xml_bytes)
    data = root.find("data")
    if data is None:
        raise ValueError("no <data> element")
    return data.findall(tag)


def _text(elem, tag):
    return " ".join((elem.findtext(tag) or "").split())


def parse_metars(xml_bytes, rx, box=None):
    """(products, undated) from metars.cache.xml: a weather.Product per
    METAR or SPECI inside box, and how many could not be dated."""
    out, undated = [], 0
    for e in _records(xml_bytes, "METAR"):
        if not in_box(e, box):
            continue
        text = _text(e, "raw_text")
        station = _text(e, "station_id")
        kind = _text(e, "metar_type") or "METAR"
        issued = parse_time(e.findtext("observation_time"))
        if issued is None or not station or not text or kind not in ("METAR", "SPECI"):
            undated += 1
            continue
        if not text.startswith(kind + " "):
            text = kind + " " + text
        out.append(weather.metar_product(kind, station, text, issued, rx))
    return out, undated


def taf_kind(text):
    """TAF, TAF.AMD or TAF COR, the kinds a FIS-B TAF is stored under."""
    words = text.split()
    if len(words) > 1 and words[1] == "AMD":
        return "TAF.AMD"
    if len(words) > 1 and words[1] == "COR":
        return "TAF COR"
    return "TAF"


def parse_tafs(xml_bytes, rx, box=None):
    """(products, undated) from tafs.cache.xml: a TAF per station inside
    box, old at the end of its valid period."""
    out, undated = [], 0
    for e in _records(xml_bytes, "TAF"):
        if not in_box(e, box):
            continue
        text = _text(e, "raw_text")
        station = _text(e, "station_id")
        issued = parse_time(e.findtext("issue_time"))
        valid_to = parse_time(e.findtext("valid_time_to"))
        if issued is None or valid_to is None or valid_to < issued or not station or not text:
            undated += 1
            continue
        if not text.startswith("TAF"):
            text = "TAF " + text
        out.append(weather.taf_product(taf_kind(text), station, text, issued, valid_to, rx))
    return out, undated


def parse_pireps(xml_bytes, rx, box=None):
    """(products, undated) from aircraftreports.cache.xml: the PIREPs and
    urgent PIREPs inside box, under the station they are filed against.  The
    feed's AIREPs (airline position reports, mostly oceanic) are skipped."""
    out, undated = [], 0
    for e in _records(xml_bytes, "AircraftReport"):
        if _text(e, "report_type") not in ("PIREP", "Urgent PIREP"):
            continue
        if not in_box(e, box):
            continue
        raw = _text(e, "raw_text")
        m = PIREP_STATION_RE.search(raw)
        issued = parse_time(e.findtext("observation_time"))
        if issued is None or m is None:
            undated += 1
            continue
        text = raw[m.start(1):]
        out.append(weather.pirep_product(m.group(1), text, issued, rx))
    return out, undated


def parse_advisories(xml_bytes, rx):
    """(products, undated) from airsigmets.cache.xml: the AIRMETs and
    SIGMETs (convective included) for the US, stored with no station, as
    FIS-B stores them.  The issue time is the start of the valid period, and
    each is old at its end."""
    out, undated = [], 0
    for e in _records(xml_bytes, "AIRSIGMET"):
        kind = _text(e, "airsigmet_type") or "SIGMET"
        text = (e.findtext("raw_text") or "").strip()
        issued = parse_time(e.findtext("valid_time_from"))
        valid_to = parse_time(e.findtext("valid_time_to"))
        if issued is None or valid_to is None or valid_to < issued or not text:
            undated += 1
            continue
        key = ("AWC", kind, "%08x" % zlib.crc32(text.encode("utf-8", "replace")))
        out.append(weather.advisory_product(key, kind, text, issued, valid_to, rx))
    return out, undated
