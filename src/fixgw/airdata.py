#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Shared air-data helpers.
#
#  Extracted from fixgw.plugins.compute (CERT13h, AER-6082) so the compute
#  plugin's PALT function and the onspeed plugin's ALT share one altimeter-
#  setting formula.  The expression is what altPressure() used inline; no
#  behaviour change.  A source that sends pressure altitude and one that sends
#  indicated altitude therefore round-trip exactly through compute's PALT.

# Altimeter settings no sea-level pressure on record falls outside (the
# extremes are about 25.69 and 32.03 inHg). Anything beyond is a bad input,
# not weather.
BARO_PLAUSIBLE = (25.0, 33.0)


def baro_plausible(setting):
    return BARO_PLAUSIBLE[0] <= setting <= BARO_PLAUSIBLE[1]


def baro_offset_ft(setting):
    """Pressure altitude minus indicated altitude, ft, for an altimeter
    setting in inHg:  PALT = ALT + baro_offset_ft(BARO).

    Negative above 29.92 inHg (the altimeter reads higher than pressure
    altitude), positive below.
    """
    return 145442.2 * (1 - (setting / 29.92126) ** 0.190261)


# The setting a pressure altitude is read at: baro_offset_ft of it is 0.
STANDARD_INHG = 29.92126


def altitude_at_baro(alt_ft, setting, baro):
    """(ALT, bad) for an altitude a source read at its own altimeter setting
    in inHg (STANDARD_INHG for a pressure altitude), re-read at BARO, the
    setting the tape shows (ALTDATUM1, fix-gateway#875).

    baro is BARO's database read, (value, annunciate, old, bad, fail,
    secfail), or None when the database has no BARO.  BARO is a setting with
    no tol, so old is not looked at.  ALT is bad while BARO is missing, bad,
    failed or implausible; and when the source's own setting is implausible
    its datum is not known, so the altitude is passed through uncorrected
    and bad.
    """
    if not baro_plausible(setting):
        return alt_ft, True
    if baro is None:
        return alt_ft, True
    value, _ann, _old, bad, fail, _sec = baro
    if not baro_plausible(value):
        return alt_ft, True
    return alt_ft + baro_offset_ft(setting) - baro_offset_ft(value), bool(bad or fail)


# Pascals in one inch of mercury (3386.39 at 0 C), defined from the ISA
# sea level so that 29.92126 inHg is exactly 101325 Pa.
PA_PER_INHG = 101325.0 / 29.92126


def pressure_altitude_ft(pascals):
    """ISA pressure altitude, ft, of a static pressure in Pa.

    The same curve as baro_offset_ft: a setting's offset is the pressure
    altitude of that pressure.  So the indicated altitude of a static
    pressure, ``pressure_altitude_ft(p) - baro_offset_ft(BARO)``, reads 0 ft
    when BARO equals it, and compute's PALT gives this value back.
    """
    return baro_offset_ft(pascals / PA_PER_INHG)


def static_pressure_pa(palt_ft):
    """The static pressure, Pa, at an ISA pressure altitude in ft: the
    inverse of pressure_altitude_ft.  For simulators that must put a
    pressure on the wire for a given altitude."""
    return PA_PER_INHG * 29.92126 * (1 - palt_ft / 145442.2) ** (1 / 0.190261)


def isa_density_ratio(palt_ft):
    """Air density over sea-level standard at an ISA pressure altitude in
    ft, at the standard temperature for that altitude (troposphere)."""
    return (1 - palt_ft / 145442.2) ** (1 / 0.190261 - 1)


def true_airspeed(eas, palt_ft):
    """True airspeed of an equivalent airspeed at an ISA pressure altitude,
    at standard temperature, in eas's units.  Each 10 degC off standard
    moves the true value about 1.7%."""
    return eas / isa_density_ratio(palt_ft) ** 0.5
