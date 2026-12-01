# The flight category of a METAR: LIFR, IFR, MVFR or VFR.
#
# The category is a derived fact, so the gateway computes it and the display
# only colours it (roadmap section 9, governing rule; CAP-402, WXD5).  A wrong
# category is the hazard: a station shown VFR that is IFR.  So a report whose
# ceiling or visibility cannot be read gets no category at all, unless the
# element that can be read already makes it LIFR, which nothing can worsen.
#
# Definitions, AIM 7-1-7 a (change of 2/20/25, page 7-1-22):
#   1. LIFR (Low IFR). Ceiling less than 500 feet and/or visibility less than
#      1 mile.
#   2. IFR. Ceiling 500 to less than 1,000 feet and/or visibility 1 to less
#      than 3 miles.
#   3. MVFR (Marginal VFR). Ceiling 1,000 to 3,000 feet and/or visibility 3 to
#      5 miles inclusive.
#   4. VFR. Ceiling greater than 3,000 feet and visibility greater than 5
#      miles; includes sky clear.
# "and/or": the category is the worse of the two elements.
#
# Ceiling, 14 CFR 1.1: "the height above the earth's surface of the lowest
# layer of clouds or obscuring phenomena that is reported as 'broken',
# 'overcast', or 'obscuration', and not classified as 'thin' or 'partial'."
# In a METAR that is the lowest BKN, OVC or VV (vertical visibility) layer.
# FEW and SCT layers, CLR, SKC, NSC, NCD and CAVOK are no ceiling.
#
# Visibility is the prevailing visibility in statute miles, the group before
# the sky condition.  Remarks (after RMK) are never read: a tower or sector
# visibility there is not the prevailing one.

import re

LIFR = "LIFR"
IFR = "IFR"
MVFR = "MVFR"
VFR = "VFR"

# Worst first.
ORDER = (LIFR, IFR, MVFR, VFR)

METERS_PER_SM = 1609.344


def ceiling_category(ceiling_ft):
    """AIM 7-1-7 a by ceiling alone; ceiling_ft None is no ceiling."""
    if ceiling_ft is None:
        return VFR  # "includes sky clear"
    if ceiling_ft < 500:
        return LIFR
    if ceiling_ft < 1000:
        return IFR
    if ceiling_ft <= 3000:
        return MVFR
    return VFR


def visibility_category(vis_sm):
    """AIM 7-1-7 a by visibility alone, in statute miles."""
    if vis_sm < 1:
        return LIFR
    if vis_sm < 3:
        return IFR
    if vis_sm <= 5:
        return MVFR
    return VFR


def worse(a, b):
    return a if ORDER.index(a) <= ORDER.index(b) else b


# Sky condition: cover and height in hundreds of feet.  A height of /// is not
# reported.  A CB or TCU suffix does not change the layer.
SKY_RE = re.compile(r"^(FEW|SCT|BKN|OVC|VV)([0-9]{3}|///)(CB|TCU|///)?$")
CLEAR = ("CLR", "SKC", "NSC", "NCD")
# Visibility in statute miles: 10SM, 1/2SM, M1/4SM (less than), P6SM (more
# than).  A whole number and a fraction are two groups: 1 1/2SM.
VIS_SM_RE = re.compile(r"^([MP])?(?:([0-9]+)|([0-9]+)/([0-9]+))SM$")
WHOLE_RE = re.compile(r"^[0-9]$")
# Visibility in metres, four digits (9999 is 10 km or more), outside the US.
VIS_M_RE = re.compile(r"^([0-9]{4})(NDV)?$")
# The body of a report ends at its remarks or a trend forecast.
END = ("RMK", "BECMG", "TEMPO", "NOSIG")


def _body(text):
    """The groups of a METAR or SPECI after its station and time."""
    groups = text.replace("=", " ").split()
    out = []
    for g in groups[3:]:
        if g in END:
            break
        out.append(g)
    return out


def visibility_sm(text):
    """The prevailing visibility in statute miles, or None if not reported.

    M1/4SM reads as just under 1/4 and P6SM as just over 6, so each falls in
    the category its bound implies.
    """
    groups = _body(text)
    if "CAVOK" in groups:
        return 10000 / METERS_PER_SM
    for i, g in enumerate(groups):
        m = VIS_SM_RE.match(g)
        if m:
            if m.group(2) is not None:
                v = float(m.group(2))
            else:
                den = int(m.group(4))
                if den == 0:
                    return None
                v = int(m.group(3)) / den
                if i > 0 and WHOLE_RE.match(groups[i - 1]):
                    v += int(groups[i - 1])
            if m.group(1) == "M":
                v -= 1e-6
            elif m.group(1) == "P":
                v += 1e-6
            return v
    # No statute-mile group: the metric form follows the wind group.
    for i, g in enumerate(groups):
        if g.endswith("KT") or g.endswith("MPS"):
            for h in groups[i + 1:i + 3]:
                m = VIS_M_RE.match(h)
                if m:
                    metres = int(m.group(1))
                    if metres == 9999:
                        metres = 10000
                    return metres / METERS_PER_SM
            break
    return None


def ceiling_ft(text):
    """(known, ceiling) for a METAR: the lowest BKN, OVC or VV layer in feet,
    or None for no ceiling.  known is False when the sky condition is missing
    or a layer that could be the ceiling has no height."""
    groups = _body(text)
    lowest = None
    seen = False
    for g in groups:
        if g in CLEAR or g == "CAVOK":
            seen = True
            continue
        m = SKY_RE.match(g)
        if not m:
            continue
        seen = True
        if m.group(1) in ("FEW", "SCT"):
            continue
        if m.group(2) == "///":
            return (False, None)
        h = int(m.group(2)) * 100
        if lowest is None or h < lowest:
            lowest = h
    if not seen:
        return (False, None)
    return (True, lowest)


def flight_category(text):
    """The AIM 7-1-7 a category of a METAR or SPECI text, or None if it cannot
    be decided."""
    vis = visibility_sm(text)
    known, ceiling = ceiling_ft(text)
    by_vis = visibility_category(vis) if vis is not None else None
    by_ceiling = ceiling_category(ceiling) if known else None
    if by_vis is not None and by_ceiling is not None:
        return worse(by_vis, by_ceiling)
    # One element missing: only LIFR is certain, since the other could only
    # make it worse.
    if LIFR in (by_vis, by_ceiling):
        return LIFR
    return None
