#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The Final Approach Segment data block's CRC, re-checked by the engine
#  (VNAV2c, fix-gateway#664).
#
"""Re-compute a FAS data block's CRC-32Q from the pack's decoded columns.

LP and LPV are flown from the FAS data block, and the block is protected
by its CRC (RTCA DO-229 Appendix D; ARINC 424 section 6.10). makerplane-data
checks every block against the CRC the FAA publishes before it stores one
(``docs/fas_blocks.md``, AER-5623). The engine checks again when it loads
the approach, and it encodes the block from the **decoded columns it will
fly**, not from the record's text: a block whose columns were decoded at the
wrong scale, or changed after the build, then fails here too.

The bit layout is the one makerplane-data's ``docs/fas_blocks.md`` sets out
and proved on every block of cycles 2605, 2611 and 2612: 288 bits, each
field least significant bit first; airport and reference path ident as
four 6-bit characters plus two zero bits, rightmost character first;
latitudes and longitudes in 0.0005 arc-second steps, two's complement,
rounded to the nearest step, the FPAP as its difference from the LTP; LTP
height as (metres + 512) in 0.1 m; TCH in 0.1 ft or 0.05 m; course width as
(metres - 80) in 0.25 m; length offset in 8 m steps, 255 when blank; HAL
and VAL in 0.2 m. The remainder is taken MSB-first over that stream with
no initial value and no final XOR, and written as four bytes, each byte's
bits reversed.

Pure Python, like the engine.
"""

#: CRC-32Q, ARINC 424 section 6.10.2:
#: x^32+x^31+x^24+x^22+x^16+x^14+x^8+x^7+x^5+x^3+x+1.
CRC32Q_POLY = 0x814141AB
RUNWAY_LETTER_CODE = {" ": 0, "R": 1, "C": 2, "L": 3}
#: The pack's columns that the CRC wraps (makerplane-data fas_blocks).
COLUMNS = ("airport", "runway", "route_indicator", "operation_type", "sbas_provider",
           "ref_path_data_selector", "ref_path_ident", "apd", "ltp_lat", "ltp_lon",
           "ltp_ellipsoid_height_m", "fpap_lat", "fpap_lon", "glidepath_angle_deg", "tch",
           "tch_units", "course_width_m", "length_offset_m", "hal_m", "val_m")


def _chars(text):
    """Four characters of six bits plus two zero bits, rightmost first."""
    text = (text or "").ljust(4)
    if len(text) != 4:
        raise ValueError(text)
    return [(ord(c) & 0x3F, 8) for c in text[::-1]]


def _step(deg):
    """Degrees to the block's 0.0005 arc-second step, nearest. The column
    holds the record's 0.0001 arc-second value to 1e-10 degrees, so the
    count of 0.0001 arc-seconds is exact; a fifth of it is never a tie."""
    tenth_ms = round(deg * 36_000_000.0)
    return round(tenth_ms / 5)


def block_bits(row):
    """The 288-bit block as (value, width) pairs in transmission order, from
    a mapping of COLUMNS. Raises ValueError (or KeyError, TypeError) when a
    column is missing or does not encode."""
    rwy = row["runway"] or ""
    if not rwy.startswith("RW") or len(rwy) not in (4, 5):
        raise ValueError(f"runway {rwy!r}")
    letter = RUNWAY_LETTER_CODE[rwy[4:5] or " "]
    ri = row["route_indicator"] or " "
    route = 0 if ri == " " else ord(ri) - ord("A") + 1
    lat, lon = _step(row["ltp_lat"]), _step(row["ltp_lon"])
    flat, flon = _step(row["fpap_lat"]), _step(row["fpap_lon"])
    units = row["tch_units"]
    if units == "F":
        tch = round(row["tch"] * 10.0)
    elif units == "M":
        tch = round(row["tch"] * 100.0) // 5
    else:
        raise ValueError(f"tch_units {units!r}")
    offset = row["length_offset_m"]
    return [
        (int(row["operation_type"]), 4),
        (int(row["sbas_provider"]), 4),
        *_chars(row["airport"]),
        (int(rwy[2:4]), 6), (letter, 2),
        (int(row["apd"]), 3), (route, 5),
        (int(row["ref_path_data_selector"]), 8),
        *_chars(row["ref_path_ident"]),
        (lat & 0xFFFFFFFF, 32), (lon & 0xFFFFFFFF, 32),
        (round(row["ltp_ellipsoid_height_m"] * 10.0) + 5120, 16),
        ((flat - lat) & 0xFFFFFF, 24), ((flon - lon) & 0xFFFFFF, 24),
        (tch, 15), (0 if units == "F" else 1, 1),
        (round(row["glidepath_angle_deg"] * 100.0), 16),
        ((round(row["course_width_m"] * 100.0) - 8000) // 25, 8),
        (255 if offset is None else int(offset) // 8, 8),
        (round(row["hal_m"] * 10.0) // 2, 8), (round(row["val_m"] * 10.0) // 2, 8),
    ]


def crc(row):
    """The block's CRC-32Q as the 8 hex digits the record carries, or None
    when the columns do not encode."""
    try:
        packed = block_bits(row)
    except (KeyError, ValueError, TypeError):
        return None
    reg = 0
    for value, width in packed:
        if not 0 <= value < (1 << width):
            return None
        for i in range(width):
            top = (reg >> 31) & 1
            reg = ((reg << 1) & 0xFFFFFFFF) | ((value >> i) & 1)
            if top:
                reg ^= CRC32Q_POLY
    for _ in range(32):
        top = (reg >> 31) & 1
        reg = (reg << 1) & 0xFFFFFFFF
        if top:
            reg ^= CRC32Q_POLY
    out = bytes(int(f"{b:08b}"[::-1], 2) for b in reg.to_bytes(4, "big"))
    return out.hex().upper()


def crc_ok(row):
    """True when the columns re-compute to the block's published crc."""
    computed = crc(row)
    return computed is not None and computed == (row["crc"] or "").strip().upper()
