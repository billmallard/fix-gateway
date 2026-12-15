"""The aviationweather.gov cache-file parsers (WXNET1), on trimmed real
responses recorded 2026-12-03 (data/make_fixtures.py)."""

import calendar
import gzip
import os

import pytest

from fixgw.plugins.stratux import weather
from fixgw.plugins.wx_online import awc

DATA = os.path.join(os.path.dirname(__file__), "data")
US = (18.0, -180.0, 72.0, -60.0)


def _t(s):
    return float(calendar.timegm((int(s[0:4]), int(s[5:7]), int(s[8:10]),
                                  int(s[11:13]), int(s[14:16]), 0)))


RX = _t("2026-12-03T22:00")


def _xml(name):
    with open(os.path.join(DATA, name + ".cache.xml.gz"), "rb") as f:
        return gzip.decompress(f.read())


def test_metars_are_dated_from_their_observation_time():
    products, undated = awc.parse_metars(_xml("metars"), RX, US)
    assert undated == 0
    by = {p.station: p for p in products}
    # EGLL is outside the box; the rest are in it, Canada and Hawaii too
    assert set(by) == {"KSWF", "KGVW", "CYKL", "KORD", "KATL", "KDFW", "PHNL"}
    p = by["KSWF"]
    assert p.kind == "METAR"
    assert p.text == "METAR KSWF 032145Z 24006KT 10SM SKC 12/04 A3013"
    assert p.issued == _t("2026-12-03T21:45")
    # the FIS-B age rule, unchanged
    assert p.old_at == p.issued + weather.METAR_OLD_S
    assert p.purge_at == p.issued + weather.METAR_PURGE_S
    assert (p.first_rx, p.last_rx) == (RX, RX)
    assert by["CYKL"].kind == "SPECI"
    assert weather.state(by["KORD"], RX) == weather.CURRENT
    # observed 20:51, so old at 22:06
    assert weather.state(by["KORD"], _t("2026-12-03T22:06")) == weather.OLD


def test_metars_without_a_box_keep_every_station():
    products, _ = awc.parse_metars(_xml("metars"), RX)
    assert "EGLL" in {p.station for p in products}


def test_box_across_the_180th_meridian():
    xml = (b"<response><data><METAR><raw_text>METAR PHNL 032053Z</raw_text>"
           b"<station_id>PHNL</station_id><observation_time>2026-12-03T20:53:00Z"
           b"</observation_time><latitude>21.3</latitude><longitude>-157.9</longitude>"
           b"<metar_type>METAR</metar_type></METAR></data></response>")
    assert len(awc.parse_metars(xml, RX, (10.0, 170.0, 30.0, -150.0))[0]) == 1
    assert awc.parse_metars(xml, RX, (10.0, 170.0, 30.0, -160.0))[0] == []


def test_a_report_that_cannot_be_dated_is_not_stored():
    xml = (b"<response><data><METAR><raw_text>METAR KXYZ 032053Z</raw_text>"
           b"<station_id>KXYZ</station_id><observation_time>yesterday"
           b"</observation_time><latitude>40</latitude><longitude>-90</longitude>"
           b"</METAR></data></response>")
    assert awc.parse_metars(xml, RX, US) == ([], 1)


def test_a_body_with_no_data_element_is_refused():
    with pytest.raises(ValueError):
        awc.parse_metars(b"<html>maintenance</html>", RX, US)


def test_tafs_are_old_at_the_end_of_their_valid_period():
    products, undated = awc.parse_tafs(_xml("tafs"), RX, US)
    assert undated == 0
    by = {p.station: p for p in products}
    assert set(by) == {"KJBR", "KORD", "KATL"}
    p = by["KJBR"]
    assert p.kind == "TAF"
    assert p.text.startswith("TAF KJBR 032144Z 0322/0418 ")
    assert p.issued == _t("2026-12-03T21:44")
    assert p.old_at == _t("2026-12-04T18:00")
    assert p.purge_at == p.old_at + weather.FORECAST_PURGE_S
    amended = {p.station: p for p in awc.parse_tafs(_xml("tafs"), RX)[0]}["EGLL"]
    assert amended.kind == "TAF.AMD"


def test_taf_kinds_match_the_fisb_ones():
    assert awc.taf_kind("TAF KORD 031720Z") == "TAF"
    assert awc.taf_kind("TAF AMD KORD 031720Z") == "TAF.AMD"
    assert awc.taf_kind("TAF COR KORD 031720Z") == "TAF COR"


def test_pireps_are_filed_under_their_station_and_aireps_are_skipped():
    products, undated = awc.parse_pireps(_xml("aircraftreports"), RX, US)
    assert undated == 0
    by = {p.station: p for p in products}
    # the AIREP (an airline position report) is not a PIREP
    assert set(by) == {"FAT", "OKC", "AGS", "SLC"}
    assert by["FAT"].text.startswith("FAT UA /OV FRA318015/TM 2141/FL150")
    assert by["FAT"].issued == _t("2026-12-03T21:41")
    assert by["FAT"].old_at == by["FAT"].issued + weather.PIREP_OLD_S
    # the bulletin header the feed left on one report is cut off
    assert by["AGS"].text.startswith("AGS UA /OV COLON")
    # an urgent PIREP is kept, its UUA in the text
    assert by["SLC"].text.startswith("SLC UUA /OV KTVY")
    assert all(p.kind == "PIREP" for p in products)


def test_advisories_have_no_station_and_age_like_fisb_ones():
    products, undated = awc.parse_advisories(_xml("airsigmets"), RX)
    assert undated == 0
    assert len(products) == 3
    for p in products:
        assert p.station == ""
        assert p.kind == "SIGMET"
        assert "CONVECTIVE SIGMET" in p.text
        assert p.issued == _t("2026-12-03T20:55")
        assert p.old_at == _t("2026-12-03T21:55")
        assert p.retain_s == weather.TWGO_RETAIN_S
    # three different SIGMETs, three keys
    assert len({p.key for p in products}) == 3
    # valid until 21:55, so old at 22:00
    assert {weather.state(p, RX) for p in products} == {weather.OLD}
