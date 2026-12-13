#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The makerplane-data `gnss` pack (RAIM1, schema `mp-gnss/1`), read for
#  the prediction.
#
#  RAIM3 (AER-8027; makerplane/briefs/flight_plan_plan.md section 3.3.2).
#  The pack is one JSON document: the YUMA almanac as numbers, and the NANU
#  outage windows already resolved by the builder (makerplane-data
#  docs/gnss.md). This module turns it into what predict() takes: almanac
#  entries and exclusions. It is strict for the same reason the builder is:
#  a prediction from a damaged almanac would quietly drop satellites, so a
#  pack that does not read is no pack (NO DATA), never part of one.

import calendar
import json
import time
from dataclasses import dataclass

from fixgw.raim.almanac import GPS_EPOCH_UNIX, GPS_UTC_LEAP_SECONDS, SECONDS_PER_WEEK, AlmanacEntry
from fixgw.raim.availability import Exclusion

SCHEMA = "mp-gnss/1"

# mp-gnss/1 satellite field -> AlmanacEntry field (YUMA units: rad, rad/s,
# m^1/2, s, s/s).
_SAT_FIELDS = {
    "prn": "prn",
    "health": "health",
    "e": "eccentricity",
    "toa_s": "toa",
    "i0": "inclination",
    "omega_dot": "omega_dot",
    "sqrt_a": "sqrt_a",
    "omega0": "omega0",
    "w": "arg_perigee",
    "m0": "mean_anomaly",
    "af0": "af0",
    "af1": "af1",
}


class PackError(ValueError):
    pass


@dataclass(frozen=True)
class GnssPack:
    entries: tuple  # AlmanacEntry
    exclusions: tuple  # Exclusion, one per NANU outage window
    toa_gps_seconds: float  # the almanac's time of applicability, GPS time
    nanu_latest: str  # the newest NANU's date-time group, ISO, or ""

    def age_days(self, unix_seconds, leap_seconds=GPS_UTC_LEAP_SECONDS):
        """Days from the almanac's time of applicability to `unix_seconds`
        (negative before it: NAVCEN's TOA is usually a day or two ahead)."""
        gps = unix_seconds - GPS_EPOCH_UNIX + leap_seconds
        return (gps - self.toa_gps_seconds) / 86400.0


def _iso_unix(text, where):
    try:
        return float(calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError):
        raise PackError(f"{where}: {text!r} is not an ISO UTC time") from None


def parse(doc):
    """A GnssPack from an mp-gnss/1 document (a dict). Raises PackError."""
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise PackError(f"not an {SCHEMA} document")
    alm = doc.get("almanac")
    if not isinstance(alm, dict) or alm.get("format") != "yuma":
        raise PackError("no yuma almanac")
    try:
        week = int(alm["week"])
        toa = float(alm["toa_s"])
        sats = list(alm["satellites"])
    except (KeyError, TypeError, ValueError):
        raise PackError("almanac: week, toa_s or satellites missing") from None
    entries = []
    for i, s in enumerate(sats):
        if not isinstance(s, dict):
            raise PackError(f"almanac satellite {i}: not an object")
        missing = set(_SAT_FIELDS) - set(s)
        if missing:
            raise PackError(f"almanac satellite {i}: missing {sorted(missing)}")
        try:
            fields = {dst: float(s[src]) for src, dst in _SAT_FIELDS.items()}
        except (TypeError, ValueError):
            raise PackError(f"almanac satellite {i}: a field is not a number") from None
        fields["prn"] = int(fields["prn"])
        fields["health"] = int(fields["health"])
        entries.append(AlmanacEntry(week=week, **fields))
    if not entries:
        raise PackError("almanac has no satellites")
    prns = [e.prn for e in entries]
    if len(set(prns)) != len(prns):
        raise PackError("almanac: a PRN appears twice")

    nanu = doc.get("nanu")
    if not isinstance(nanu, dict) or not isinstance(nanu.get("outages"), list):
        raise PackError("no nanu outages list")
    exclusions = []
    for i, w in enumerate(nanu["outages"]):
        where = f"nanu outage {i}"
        try:
            prn = int(w["prn"])
        except (KeyError, TypeError, ValueError):
            raise PackError(f"{where}: no prn") from None
        start = _iso_unix(w.get("start"), where)
        stop = None if w.get("stop") is None else _iso_unix(w["stop"], where)
        exclusions.append(Exclusion(prn, start, stop))
    return GnssPack(
        tuple(entries),
        tuple(exclusions),
        week * SECONDS_PER_WEEK + toa,
        nanu.get("latest_dtg") or "",
    )


def load(path):
    """Read and parse the pack file. Raises OSError when it cannot be
    read, PackError when it is not a usable mp-gnss/1 document."""
    with open(path, encoding="utf-8") as f:
        try:
            doc = json.load(f)
        except ValueError as e:
            raise PackError(f"not JSON: {e}") from None
    return parse(doc)
