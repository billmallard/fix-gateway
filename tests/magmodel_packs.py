"""Magmodel data packs for tests (MAGVAR2, AER-7889).

make_pack() writes an `mp-magmodel/1` document, the shape a makerplane-data
`magmodel` pack installs (fixgw/magmodel load_pack).  The real WMM2025 pack
carries NCEI's own test values as its checks; a test model (a stand-in for
a future out-of-cycle release) carries checks computed from itself, since
nothing outside this repo has published values for it.
"""

import hashlib
import json
import pathlib

from fixgw import magmodel

TEST_VALUES = pathlib.Path(__file__).parent / "fixtures" / "wmm" / "WMM2025_TestValues.txt"


def builtin_cof():
    return pathlib.Path(magmodel.MODEL_FILE).read_text()


def ncei_checks():
    """NCEI's WMM2025 test values as pack checks."""
    out = []
    for line in TEST_VALUES.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            f = [float(x) for x in line.split()]
            out.append({"year": f[0], "alt_km": f[1], "lat": f[2], "lon": f[3], "decl": f[4]})
    return out


def variant_cof(name="WMM-2025v2", epoch="2025.0", dg11=300.0, dh11=-300.0):
    """WMM2025 with its header renamed and g(1,1), h(1,1) moved, so its
    declination differs by about a degree in the US: a model that is not the
    built-in one, and not a real release."""
    lines = builtin_cof().splitlines()
    lines[0] = "    {}            {}     06/01/2026".format(epoch, name)
    for i, line in enumerate(lines[1:], 1):
        p = line.split()
        if p[:2] == ["1", "1"]:
            g, h = float(p[2]) + dg11, float(p[3]) + dh11
            lines[i] = "{:>3}{:>3}{:>10.1f}{:>10.1f}{:>11.1f}{:>11.1f}".format(
                1, 1, g, h, float(p[4]), float(p[5]))
    return "\n".join(lines) + "\n"


def self_checks(cof):
    """Checks computed from the model itself, at NCEI's test positions."""
    m = magmodel.Model(text=cof, source="pack")
    return [dict(c, decl=round(m.field(c["lat"], c["lon"], c["alt_km"], c["year"])[0], 2))
            for c in ncei_checks()]


def make_pack(path, cof=None, version=None, epoch=None, valid_until=None, checks=None, **edits):
    """Write a pack to `path` and return the document.  The defaults give a
    good pack of the built-in WMM2025; `edits` overwrite any top-level field
    afterwards, to break one thing at a time."""
    cof = builtin_cof() if cof is None else cof
    head = cof.splitlines()[0].split()
    doc = {
        "schema": magmodel.PACK_SCHEMA,
        "model": "WMM",
        "version": version or head[1].replace("-", ""),
        "epoch": float(epoch if epoch is not None else head[0]),
        "valid_until": float(valid_until if valid_until is not None else float(head[0]) + 5.0),
        "cof": cof,
        "cof_sha256": hashlib.sha256(cof.encode("utf-8")).hexdigest(),
        "checks": checks if checks is not None else (
            ncei_checks() if cof == builtin_cof() else self_checks(cof)),
        "license": "LicenseRef-US-Government-Work",
    }
    doc.update(edits)
    pathlib.Path(path).write_text(json.dumps(doc, sort_keys=True, separators=(",", ":")))
    return doc
