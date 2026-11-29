# CFX1 (AER-6930): the shipped CAN-FIX maps follow canfix-spec, the CAN-FIX
# contract, and not the parameter table inside python-canfix.  The library's
# table (0.3.0, pinned in pyproject.toml) predates the spec's 2024 renumbering
# of 1342-1350, so a map row written against the library can name the wrong
# parameter.  tests/arch/canfix_spec/canfix.json is a pinned copy of the
# spec's table; canfix_spec.pin names the commit.  Static: nothing under
# plugins/ is imported.

import json
import os
import re
import subprocess
import sys

import pytest
import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_key_writers as ckw  # noqa: E402

SPEC_DIR = os.path.join(os.path.dirname(__file__), "canfix_spec")
SPEC_JSON = os.path.join(SPEC_DIR, "canfix.json")
SPEC_PIN = os.path.join(SPEC_DIR, "canfix_spec.pin")
MAPS = ("src/fixgw/config/canfix/map.yaml", "src/fixgw/config/canfix/two_lane_map.yaml")
SECTIONS = ("inputs", "outputs", "encoders", "switches")

# The CAN-FIX parameter each FIX key is read from or sent as, by the spec's
# name without the " #n".  A key whose number is an engine is on instance #n;
# fuel tank n is on instance ((n-1) mod 4) + 1 at index (n-1) // 4
# (canfix-spec #7).  A new map row names its key here first.
PARAMETERS = [
    (r"PITCH", "Pitch Angle", None),
    (r"ROLL", "Roll Angle", None),
    (r"IAS", "Indicated Airspeed", None),
    (r"ALT", "Indicated Altitude", None),
    (r"TAS", "True Airspeed", None),
    (r"HEAD", "Heading", None),
    (r"VS", "Vertical Speed", None),
    (r"BARO", "Altimeter Setting", None),
    (r"TACH(\d)", "N1 or Engine RPM", "engine"),
    (r"PROP(\d)", "N2, Prop RPM or Rotor RPM", "engine"),
    (r"MAP(\d)", "Manifold Pressure", "engine"),
    (r"OILP(\d)", "Oil Pressure", "engine"),
    (r"OILT(\d)", "Oil Temperature", "engine"),
    (r"CHT(\d)c", "Cylinder Head Temperature", "engine"),
    (r"EGT(\d)c", "Exhaust Gas Temperature", "engine"),
    (r"FUELQ(\d)", "Fuel Quantity", "tank"),
    (r"FUELF(\d)", "Fuel Flow", "engine"),
    (r"FUELP(\d)", "Fuel Pressure", "engine"),
    (r"NAV1GSI", "Glideslope Deviation", None),
    (r"FTIME", "Flight Time", None),
    (r"HOBBS(\d)", "Total Engine Time", "engine"),
    (r"VOLT", "Electrical Bus Voltage", None),
    (r"CURRNT", "Electrical Bus Current", None),
    # dev reads OAT from Total Air Temperature, not Static Air Temperature
    # (1031).  Recorded as found; CFX1 does not move it.
    (r"OAT", "Total Air Temperature", None),
    (r"ALAT", "Lateral Acceleration", None),
    (r"AOA", "Angle of Attack", None),
    (r"AGL", "Radar Altitude", None),
    (r"ROT", "Turn Rate", None),
    (r"ALTSEL", "Selected Altitude", None),
]
# A row that carries several keys is one encoder or switch parameter.
GROUP_PARAMETER = {"encoders": "Encoder Input", "switches": "Generic Switches",
                   "outputs": "Generic Switches"}

# The spec's unit strings, as the FIX database spells them.
UNITS = {"°": "deg", "°c": "degc", "ºc": "degc", "v": "volt", "a": "amps",
         "°/sec": "deg/sec"}

# Ids where python-canfix decodes a different parameter than the spec puts
# there, and the map compensates with `scale` until the gateway decodes from
# the spec's table (CFX1 step 2).  canid -> the scale the row must carry.
LIBRARY_BEHIND = {
    0x546: 10,  # FTIME: the library has Strut Pressure #3 x0.01, the spec Flight Time x0.1
}


def spec_parameters():
    """id -> the spec's parameter, counts expanded the way python-canfix
    expands them: a parameter with count n covers n ids, named "#1".."#n"."""
    with open(SPEC_JSON) as f:
        cf = json.load(f)
    out = {}
    for p in cf["parameters"]:
        for n in range(p["count"]):
            out[p["id"] + n] = {
                "name": p["name"],
                "full": p["name"] + (" #%d" % (n + 1) if p["count"] > 1 else ""),
                "instance": n + 1 if p["count"] > 1 else None,
                "units": p.get("units"),
                "type": p["type"],
                "multiplier": float(p["multiplier"]) if "multiplier" in p else None,
                "index": p["index"],
            }
    return out


def map_rows():
    """(map, section, row, [fixid]) for every row of every shipped map."""
    for path in MAPS:
        with open(os.path.join(ROOT, path)) as f:
            y = yaml.safe_load(f)
        for section in SECTIONS:
            for row in y.get(section) or []:
                keys = [k.strip() for k in str(row["fixid"]).split(",")]
                yield os.path.basename(path), section, row, keys


def where(spec, name):
    ids = sorted(i for i, p in spec.items() if p["name"] == name)
    if not ids:
        return "the spec has no '%s'" % name
    return "the spec's %s is %s" % (name, ", ".join("0x%X (%d)" % (i, i) for i in ids))


def expected(key):
    """(parameter name, instance, index) for a FIX key, or None if the key
    is not in PARAMETERS."""
    for pattern, name, kind in PARAMETERS:
        m = re.fullmatch(pattern, key)
        if not m:
            continue
        if kind == "engine":
            return name, int(m.group(1)), None
        if kind == "tank":
            n = int(m.group(1))
            return name, (n - 1) % 4 + 1, (n - 1) // 4
        return name, None, None
    return None


@pytest.fixture(scope="module")
def spec():
    return spec_parameters()


@pytest.fixture(scope="module")
def catalog():
    return ckw.load_catalog(ROOT)


def test_the_pinned_copy_is_the_spec_at_the_pinned_commit():
    with open(SPEC_PIN) as f:
        lines = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    assert len(lines) == 2 and all(re.fullmatch(r"[0-9a-f]{40}", ln) for ln in lines), lines
    blob = subprocess.run(["git", "hash-object", SPEC_JSON], capture_output=True,
                          text=True, check=True).stdout.strip()
    assert blob == lines[1], "canfix.json is not src/canfix.json at canfix-spec %s" % lines[0]


def test_every_map_row_names_the_spec_parameter_for_its_key(spec):
    fails = []
    for mapname, section, row, keys in map_rows():
        canid = row["canid"]
        p = spec.get(canid)
        at = "%s %s: %s on 0x%X (%d)" % (mapname, section, ",".join(keys), canid, canid)
        if len(keys) > 1 or section in ("encoders", "switches"):
            want = (GROUP_PARAMETER[section], None, None)
        else:
            want = expected(keys[0])
            if want is None:
                fails.append("%s: %s is not in PARAMETERS; say which CAN-FIX parameter it is"
                             % (at, keys[0]))
                continue
        name, instance, index = want
        if p is None:
            fails.append("%s: the spec has no parameter there; %s" % (at, where(spec, name)))
        elif p["name"] != name:
            fails.append("%s: the spec has '%s' (%s) there, not '%s'; %s"
                         % (at, p["full"], p["units"], name, where(spec, name)))
        elif instance is not None and p["instance"] != instance:
            fails.append("%s: that is %s, not #%d" % (at, p["full"], instance))
        elif index is not None and row["index"] != index:
            fails.append("%s: index %s, the spec puts it at index %d" % (at, row["index"], index))
        elif row["index"] == "c" and p["index"] != "Cylinder":
            fails.append("%s: index c needs a parameter indexed by cylinder" % at)
    assert not fails, "\n" + "\n".join(fails)


def test_every_map_row_has_the_units_of_its_key(spec, catalog):
    fails = []
    for mapname, section, row, keys in map_rows():
        p = spec.get(row["canid"])
        if len(keys) > 1 or section in ("encoders", "switches") or p is None or "scale" in row:
            continue  # a group, a missing id (the test above), or a stated conversion
        key = re.sub(r"c$", "1", keys[0])
        if key not in catalog:  # an engine 2 or tank 4 key the default database lacks
            key = re.sub(r"\d", "1", key, count=1)
        have = (catalog.get(key, {}).get("units") or "").lower()
        if not have:
            continue  # the key states no units
        units = (p["units"] or "").lower()
        if UNITS.get(units, units) != have:
            fails.append("%s %s: %s on 0x%X is '%s' in the spec, the key is '%s'"
                         % (mapname, section, keys[0], row["canid"], p["units"], have))
    assert not fails, "\n" + "\n".join(fails)


def test_python_canfix_decodes_each_mapped_id_as_the_spec_does(spec):
    """The gateway decodes with python-canfix's table.  Where that table is
    behind the spec, the map row must carry the scale in LIBRARY_BEHIND, and
    the entry goes when the library catches up."""
    canfix = pytest.importorskip("canfix")
    lib = canfix.protocol.parameters
    fails = []
    for mapname, section, row, keys in map_rows():
        canid = row["canid"]
        p, q = spec.get(canid), lib.get(canid)
        if p is None:
            continue  # named by the test above
        at = "%s %s: %s on 0x%X" % (mapname, section, ",".join(keys), canid)
        same = (q is not None and q.name == p["full"] and q.type == p["type"]
                and (q.multiplier or None) == p["multiplier"])
        if canid in LIBRARY_BEHIND:
            scale = LIBRARY_BEHIND[canid]
            if same:
                fails.append("%s: python-canfix now decodes it as the spec does; drop it from "
                             "LIBRARY_BEHIND and drop the row's scale" % at)
            elif row.get("scale") != scale:
                fails.append("%s: needs scale %s for python-canfix's table" % (at, scale))
            elif q is None or q.type != p["type"] or abs(
                    (q.multiplier or 1) * scale - (p["multiplier"] or 1)) > 1e-9:
                fails.append("%s: scale %s does not turn python-canfix's %s into the spec's %s"
                             % (at, scale, q and q.name, p["full"]))
        elif not same:
            fails.append("%s: python-canfix decodes it as %s, the spec has %s"
                         % (at, q and "%s (%s x%s)" % (q.name, q.type, q.multiplier),
                            "%s (%s x%s)" % (p["full"], p["type"], p["multiplier"])))
    assert not fails, "\n" + "\n".join(fails)
