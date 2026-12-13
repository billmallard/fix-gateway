"""The World Magnetic Model behind MAGVAR (BRF49, fix-gateway#466).

Held to two outside references: every row of NCEI's own WMM2025 test values
(tests/fixtures/wmm/WMM2025_TestValues.txt, from WMM2025COF.zip, unchanged),
and NOAA's online declination calculator at three airports.
"""

import calendar
import pathlib

import pytest

from fixgw import magmodel

TEST_VALUES = pathlib.Path(__file__).parent / "fixtures" / "wmm" / "WMM2025_TestValues.txt"


def _rows():
    for line in TEST_VALUES.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            yield [float(x) for x in line.split()]


def test_the_shipped_model_is_wmm2025():
    m = magmodel.model()
    assert (m.name, m.epoch, m.valid_until, m.nmax) == ("WMM-2025", 2025.0, 2030.0, 12)
    assert m.valid(2026.9) and m.valid(2025.0)
    assert not m.valid(2030.0) and not m.valid(1970.0)


def test_every_ncei_test_value():
    # NCEI prints declination to 0.01 deg, so 0.006 is its rounding and no more.
    rows = list(_rows())
    assert len(rows) == 100
    m = magmodel.model()
    for year, alt_km, lat, lon, decl, _incl, h, *_ in rows:
        d, got_h = m.field(lat, lon, alt_km, year)
        assert d == pytest.approx(decl, abs=0.006), (year, alt_km, lat, lon)
        assert got_h == pytest.approx(h, abs=0.1), (year, alt_km, lat, lon)


# NOAA's calculator (ngdc.noaa.gov/geomag-web, model WMM-2025), queried
# 2026-12-11 for 2026-12-11 (2026.9425), elevation 0: declination, deg east.
NOAA = [
    ("KSBA", 34.42621, -119.84037, 11.71162),
    ("PAFA", 64.81500, -147.85639, 14.67209),
    ("KBOS", 42.36454, -71.00518, -13.93612),
]


def test_three_airports_agree_with_noaas_calculator():
    m = magmodel.model()
    for name, lat, lon, decl in NOAA:
        d, _ = m.field(lat, lon, 0.0, 2026.9425)
        # The DoD asks for 0.5 deg; the model is NOAA's own, so it is far closer.
        assert d == pytest.approx(decl, abs=0.001), name


def test_decimal_year():
    assert magmodel.decimal_year(calendar.timegm((2026, 1, 1, 0, 0, 0))) == 2026.0
    # 2026-12-11 00:00Z is day 344 of 365.
    t = calendar.timegm((2026, 12, 11, 0, 0, 0))
    assert magmodel.decimal_year(t) == pytest.approx(2026 + 344 / 365)
