"""
The METAR flight category, AIM 7-1-7 a (WXD5, AER-7106).

Every boundary the AIM draws is tested from both sides: ceilings of 500,
1,000 and 3,000 feet, visibilities of 1, 3 and 5 statute miles.  The METAR
texts are the FIS-B form, as the store holds them.
"""
import json
import os
import re

import pytest

from fixgw.plugins.stratux import category
from fixgw.plugins.stratux.category import IFR, LIFR, MVFR, VFR


@pytest.mark.parametrize(
    "ceiling,expected",
    [
        (499, LIFR),
        (500, IFR),
        (999, IFR),
        (1000, MVFR),
        (3000, MVFR),
        (3001, VFR),
        (None, VFR),  # no ceiling: "includes sky clear"
    ],
)
def test_ceiling_boundaries(ceiling, expected):
    assert category.ceiling_category(ceiling) == expected


@pytest.mark.parametrize(
    "vis,expected",
    [
        (0.999, LIFR),
        (1.0, IFR),
        (2.999, IFR),
        (3.0, MVFR),
        (5.0, MVFR),
        (5.001, VFR),
    ],
)
def test_visibility_boundaries(vis, expected):
    assert category.visibility_category(vis) == expected


def _metar(vis, sky):
    return "METAR KSBA 011553Z 27008KT %s %s 12/08 A3001 RMK AO2=" % (vis, sky)


# The same boundaries at a METAR's resolution: ceilings in hundreds of feet,
# visibility in the reportable values.  The other element is VFR, so the
# element under test decides.
@pytest.mark.parametrize(
    "sky,expected",
    [
        ("OVC004", LIFR),
        ("OVC005", IFR),
        ("BKN009", IFR),
        ("BKN010", MVFR),
        ("BKN030", MVFR),
        ("BKN031", VFR),
        ("VV004", LIFR),  # an obscuration is a ceiling
        ("VV005", IFR),
        ("CLR", VFR),
    ],
)
def test_metar_ceiling_boundaries(sky, expected):
    assert category.flight_category(_metar("10SM", sky)) == expected


@pytest.mark.parametrize(
    "vis,expected",
    [
        ("3/4SM", LIFR),
        ("M1/4SM", LIFR),
        ("1SM", IFR),
        ("2 1/2SM", IFR),
        ("3SM", MVFR),
        ("5SM", MVFR),
        ("6SM", VFR),
        ("P6SM", VFR),
    ],
)
def test_metar_visibility_boundaries(vis, expected):
    assert category.flight_category(_metar(vis, "SKC")) == expected


def test_worse_element_decides():
    # 2 1/2 SM is IFR, 300 ft is LIFR; 4 SM is MVFR, 800 ft is IFR.
    assert category.flight_category(_metar("2 1/2SM", "OVC003")) == LIFR
    assert category.flight_category(_metar("4SM", "OVC008")) == IFR


def test_ceiling_is_lowest_broken_or_overcast():
    # FEW and SCT are not a ceiling, however low (14 CFR 1.1).
    assert category.flight_category(_metar("10SM", "FEW002 SCT004 BKN045")) == VFR
    assert category.flight_category(_metar("10SM", "SCT004 BKN020 OVC008")) == IFR
    assert category.flight_category(_metar("10SM", "BKN008CB")) == IFR


def test_remarks_are_not_read():
    text = "METAR KSBA 011553Z 27008KT 10SM SKC 12/08 A3001 RMK AO2 VIS 1/2 CIG 002="
    assert category.flight_category(text) == VFR
    # A trend forecast is not the observation either.
    text = "METAR TJSJ 011553Z 27008KT 9999 FEW030 28/22 Q1015 TEMPO 2000 BKN004="
    assert category.flight_category(text) == VFR


def test_missing_element_gives_no_category():
    # No visibility group: clear sky alone could still be IFR by visibility.
    assert category.flight_category(
        "METAR KBAN 240352Z AUTO 00000KT CLR M02/M14 A3049 RMK AO2="
    ) is None
    # No sky condition.
    assert category.flight_category(
        "METAR KMWS 240345Z 36004G08KT 10SM 07/M14 A3049="
    ) is None
    # A broken layer with no height could be the ceiling.
    assert category.flight_category(_metar("10SM", "BKN///")) is None


def test_missing_element_still_lifr_when_the_other_is():
    # Nothing the missing element could say makes LIFR any better.
    assert category.flight_category(
        "METAR KMHR 240345Z 19003KT 1/4SM FG 08/08 A3029="
    ) == LIFR
    assert category.flight_category(
        "METAR KMHR 240345Z 19003KT OVC002 08/08 A3029="
    ) == LIFR


def test_metric_visibility():
    assert category.flight_category(
        "METAR TJSJ 011553Z 27008KT 9999 FEW030 28/22 Q1015="
    ) == VFR
    # 4,000 m is 2.49 SM.
    assert category.flight_category(
        "METAR TJSJ 011553Z 27008KT 4000 BR FEW030 28/22 Q1015="
    ) == IFR
    assert category.flight_category(
        "METAR TJSJ 011553Z 27008KT CAVOK 28/22 Q1015="
    ) == VFR


def test_every_metar_in_the_tg30_capture():
    """The real FIS-B METARs in the capture, categorised by hand from their
    text: every one is decided, or undecidable for the reason given."""
    path = os.path.join(os.path.dirname(__file__), "data", "fisb_oracle.json")
    with open(path) as f:
        raw = json.dumps(json.load(f))
    texts = {
        m.replace("\\n", "\n")
        for m in re.findall(r"(?:METAR|SPECI) [A-Z0-9]{3,4} [0-9]{6}Z[^\"]*", raw)
    }
    got = {}
    for t in texts:
        got.setdefault(category.flight_category(t), set()).add(t.split()[1])
    assert len(texts) == 133
    # Read by eye from each report's visibility and sky groups.
    assert got[LIFR] == {"KHAF", "KMCE", "KMER", "KMHR", "KMOD"}
    assert got[IFR] == {"KFAT", "KHJO", "KMAE", "KPTV", "KSAC", "KVIS", "KSCK"}
    assert got[MVFR] == {"KBFL", "KCEC", "KMYV", "KSMF", "KSUU", "KVCB"}
    # No visibility group (KBAN, KNLC) or no sky condition (KMWS, KP68, KREO).
    assert got[None] == {"KBAN", "KNLC", "KMWS", "KP68", "KREO"}
