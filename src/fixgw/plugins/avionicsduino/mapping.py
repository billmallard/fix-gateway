#  Copyright (c) 2026 MakerPlane contributors
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

# Maps decoded AvionicsDuino fields onto FIX database keys.  Same shape as
# fixgw.plugins.canaerospace.mapping: items are resolved once at load time
# and the hot path is dictionary lookups.  Freshness comes from each key's
# database tol, exactly as for canaerospace: a node that goes quiet stops
# writing, and database.update() marks its keys old once the tol runs out.

import math
import os

import fixgw.database as database
from fixgw import airdata
from fixgw import cfg
from fixgw import position

from . import protocol

G0 = 9.80665  # m/s^2 per g
KMH_PER_KT = 1.852

# Named unit converters, applied AFTER scale/offset.
CONVERTERS = {
    "none": lambda v: v,
    "rad2deg": math.degrees,
    "mps2_to_g": lambda v: v / G0,
    "kmh2kt": lambda v: v / KMH_PER_KT,
    "ut2gauss": lambda v: v / 100.0,
    "mps2fpm": lambda v: v * 196.850393701,
    "wrap360": lambda v: v % 360.0,
}

# Config options a mapfile row may depend on with `requires:`.  Each is off
# unless the connection config turns it on.
OPTIONS = ("rdam_altitude", "rdam_vertical_speed")

# Keys this plugin must never write, whatever the mapfile says.  BARO is the
# pilot's altimeter setting; ID 46 carries the RDAM's own QNH, which pyEfis
# cannot set (briefs/avionicsduino_compatibility.md, obstacle 1).
FORBIDDEN_FIXIDS = {"BARO"}

# Keys read at an altimeter setting.  A row writing one names, with
# `datum:`, the field of the same frame that carries the setting the node
# read it at, in hundredths of an inHg; the value is then re-read at BARO,
# the setting the tape shows (ALTDATUM1, fix-gateway#875).  ID 46's altitude
# is at the RDAM's own QNH, which pyEfis cannot set.  A row without one (an
# edited mapfile from before) is not refused, which would stop the board's
# attitude too: its datum is unknown, so the key is written bad.
DATUM_FIXIDS = {"ALT"}

# The datum of a row that names none.
NO_DATUM = ""

# The position keys are never a `fixid` either (AVDPOS1, fix-gateway#687).
# Only compute's position select writes LAT, LONG and the rest; the board's
# GPS writes the position slot its connection config names (`position_slot`,
# roadmap 9.1: one writer per slot, by configuration).  A row maps one with
# `position: LAT`, which writes GPS<n>LAT.  A slot key named outright would
# bypass the configured slot, so it is refused too.
POSITION_KEYS = set(position.GROUP)
SLOT_KEYS = {
    position.slot_key(n, key)
    for n in range(1, position.SLOTS + 1)
    for key in position.GROUP
}

# A smoothed value restarts from the raw sample after a gap this long, so a
# node that comes back does not ease in from a stale value.
SMOOTH_RESET_S = 1.0

_KNOWN_TOP_KEYS = {"ignore_fixid_missing", "inputs"}
_KNOWN_INPUT_KEYS = {
    "canid",
    "field",
    "fixid",
    "position",
    "scale",
    "offset",
    "converter",
    "smooth",
    "requires",
    "datum",
}


class Mapping(object):
    def __init__(
        self, mapfile, log=None, options=None, smoothing_tau=0.0, position_slot=1
    ):
        self.log = log
        self.position_slot = position_slot
        options = options or {}
        for name in options:
            if name not in OPTIONS:
                raise ValueError("Unknown mapping option '{}'".format(name))
        self.options = {name: bool(options.get(name, False)) for name in OPTIONS}
        self.smoothing_tau = float(smoothing_tau)
        if self.smoothing_tau < 0:
            raise ValueError("smoothing_tau must be zero or positive")
        self.ignore_fixid_missing = False

        # counters surfaced through the plugin's get_status()
        self.write_count = 0
        self.nonfinite_count = 0
        self.invalid_count = 0
        self.disabled_count = 0

        # canid -> [entry, ...]
        self.input_map = {}
        self.interesting = set()

        if not os.path.exists(mapfile):
            raise ValueError("Unable to open mapfile: '{}'".format(mapfile))
        maps, meta = cfg.from_yaml(mapfile, metadata=True)

        if "ignore_fixid_missing" in maps:
            if not isinstance(maps["ignore_fixid_missing"], bool):
                raise ValueError(
                    cfg.message(
                        "ignore_fixid_missing must be true or false",
                        meta,
                        "ignore_fixid_missing",
                        True,
                    )
                )
            self.ignore_fixid_missing = maps["ignore_fixid_missing"]

        for key in maps:
            if key not in _KNOWN_TOP_KEYS and self.log:
                self.log.warning(
                    "Unknown top-level key '{}' in mapfile '{}' ignored".format(
                        key, mapfile
                    )
                )

        inputs = maps.get("inputs") or []
        meta_inputs = meta.get("inputs", {})
        seen = set()
        for index, each in enumerate(inputs):
            entry = self._validate_input(each, meta_inputs, index)
            if entry is None:
                continue
            pair = (entry["canid"], entry["field"], entry["fixid"])
            if pair in seen:
                raise ValueError(
                    cfg.message(
                        "duplicate row (canid {}, field {}, fixid {})".format(*pair),
                        meta_inputs[index],
                        "canid",
                        True,
                    )
                )
            seen.add(pair)
            if entry["requires"] is not None and not self.options[entry["requires"]]:
                self.disabled_count += 1
                continue
            self.input_map.setdefault(entry["canid"], []).append(entry)
            self.interesting.add(entry["canid"])

    def _resolve_item(self, fixid):
        try:
            return database.get_raw_item(fixid)
        except KeyError:
            return None

    def _validate_input(self, data, meta, index):
        if not isinstance(data, dict):
            raise ValueError(cfg.message("Inputs should be dictionaries", meta, index))
        for k in ["canid", "field"]:
            if k not in data:
                raise ValueError(
                    cfg.message("Key '{}' is missing".format(k), meta, index)
                )
        if ("fixid" in data) == ("position" in data):
            raise ValueError(
                cfg.message("Give one of 'fixid' or 'position'", meta, index)
            )
        for k in data:
            if k not in _KNOWN_INPUT_KEYS:
                raise ValueError(
                    cfg.message("Unknown key '{}'".format(k), meta[index], k, True)
                )
        canid = data["canid"]
        if canid not in protocol.LAYOUTS:
            raise ValueError(
                cfg.message(
                    "canid {} has no AvionicsDuino layout".format(canid),
                    meta[index],
                    "canid",
                    True,
                )
            )
        field = data["field"]
        if field not in protocol.LAYOUTS[canid].fields:
            raise ValueError(
                cfg.message(
                    "canid {} has no field '{}'; it has {}".format(
                        canid, field, ", ".join(protocol.LAYOUTS[canid].fields)
                    ),
                    meta[index],
                    "field",
                    True,
                )
            )
        key = "fixid" if "fixid" in data else "position"
        fixid = data[key]
        if fixid in FORBIDDEN_FIXIDS:
            raise ValueError(
                cfg.message(
                    "the avionicsduino plugin never writes {}".format(fixid),
                    meta[index],
                    key,
                    True,
                )
            )
        if key == "fixid" and (fixid in POSITION_KEYS or fixid in SLOT_KEYS):
            raise ValueError(
                cfg.message(
                    "the avionicsduino plugin never writes {}: only compute's "
                    "position select writes the position keys, and the board "
                    "writes the slot its position_slot names; map it with "
                    "'position: <key>' (doc/position_source.md)".format(fixid),
                    meta[index],
                    key,
                    True,
                )
            )
        if key == "position":
            if fixid not in POSITION_KEYS:
                raise ValueError(
                    cfg.message(
                        "position '{}' is not a position key; choose from {}".format(
                            fixid, ", ".join(position.GROUP)
                        ),
                        meta[index],
                        "position",
                        True,
                    )
                )
            fixid = position.slot_key(self.position_slot, fixid)
        if fixid not in database.listkeys() and not self.ignore_fixid_missing:
            raise ValueError(
                cfg.message(
                    "fixid '{}' is not a valid fixid".format(fixid),
                    meta[index],
                    key,
                    True,
                )
            )
        for k in ("scale", "offset"):
            if k in data and (
                isinstance(data[k], bool) or not isinstance(data[k], (int, float))
            ):
                raise ValueError(
                    cfg.message("{} must be a number".format(k), meta[index], k, True)
                )
        converter = data.get("converter", "none")
        if converter not in CONVERTERS:
            raise ValueError(
                cfg.message(
                    "converter '{}' unknown; choose from {}".format(
                        converter, ", ".join(sorted(CONVERTERS))
                    ),
                    meta[index],
                    "converter",
                    True,
                )
            )
        smooth = data.get("smooth", False)
        if not isinstance(smooth, bool):
            raise ValueError(
                cfg.message("smooth must be true or false", meta[index], "smooth", True)
            )
        if smooth and converter == "wrap360":
            # A low-pass across the 0/360 seam averages 359 and 1 to 180.
            raise ValueError(
                cfg.message(
                    "smooth cannot be used with wrap360", meta[index], "smooth", True
                )
            )
        requires = data.get("requires")
        if requires is not None and requires not in OPTIONS:
            raise ValueError(
                cfg.message(
                    "requires '{}' unknown; choose from {}".format(
                        requires, ", ".join(OPTIONS)
                    ),
                    meta[index],
                    "requires",
                    True,
                )
            )
        datum = data.get("datum")
        if fixid in DATUM_FIXIDS and datum is None:
            datum = NO_DATUM
            if self.log:
                self.log.warning(
                    "canid {} writes {} with no 'datum', the field holding "
                    "the setting it is read at: {} is written bad".format(
                        canid, fixid, fixid
                    )
                )
        elif datum is not None:
            if fixid not in DATUM_FIXIDS:
                raise ValueError(
                    cfg.message(
                        "datum is only for {}".format(", ".join(sorted(DATUM_FIXIDS))),
                        meta[index],
                        "datum",
                        True,
                    )
                )
            if datum not in protocol.LAYOUTS[canid].fields:
                raise ValueError(
                    cfg.message(
                        "canid {} has no field '{}'; it has {}".format(
                            canid, datum, ", ".join(protocol.LAYOUTS[canid].fields)
                        ),
                        meta[index],
                        "datum",
                        True,
                    )
                )
        item = self._resolve_item(fixid)
        if item is None:
            return None
        if item.tol == 0 and self.log:
            self.log.warning(
                "{} has no tol in the database: it will never go old if "
                "the AvionicsDuino node goes quiet".format(fixid)
            )
        return {
            "canid": canid,
            "field": field,
            "fixid": fixid,
            "position": key == "position",
            "item": item,
            "scale": float(data.get("scale", 1.0)),
            "offset": float(data.get("offset", 0.0)),
            "converter": CONVERTERS[converter],
            "smooth": smooth,
            "requires": requires,
            "datum": datum,
            "state": None,  # (value, monotonic time) of the last smoothed write
        }

    def has_position(self):
        """True when a live row writes the position slot."""
        return any(e["position"] for es in self.input_map.values() for e in es)

    def drop_position(self):
        """Stop writing the position slot: another source holds it."""
        for canid in list(self.input_map):
            entries = [e for e in self.input_map[canid] if not e["position"]]
            if entries:
                self.input_map[canid] = entries
            else:
                del self.input_map[canid]
                self.interesting.discard(canid)

    def _smooth(self, entry, value, now):
        state = entry["state"]
        if state is not None and (now - state[1]) <= SMOOTH_RESET_S:
            alpha = 1.0 - math.exp(-(now - state[1]) / self.smoothing_tau)
            value = state[0] + alpha * (value - state[0])
        entry["state"] = (value, now)
        return value

    def _at_baro(self, value, values, datum):
        # The node's own setting is 0 with no display to send it (RDAM
        # V1.2): its datum is then unknown, and the value goes out bad.
        if datum == NO_DATUM:
            return value, True
        try:
            baro = database.read("BARO")
        except KeyError:
            baro = None
        return airdata.altitude_at_baro(value, values[datum] / 100.0, baro)

    def inputMap(self, canid, values, now):
        """Write one decoded frame's fields into the mapped FIX items.

        values is protocol.decode()'s {field: value}; now is a monotonic
        time in seconds, used only by smoothing.
        """
        entries = self.input_map.get(canid)
        if entries is None:
            return
        for entry in entries:
            value = values[entry["field"]]
            if isinstance(value, float) and not math.isfinite(value):
                # Write nothing: the key ages to old on its own tol.
                self.nonfinite_count += 1
                continue
            value = value * entry["scale"] + entry["offset"]
            value = entry["converter"](value)
            bad = None
            if entry["datum"] is not None:
                value, bad = self._at_baro(value, values, entry["datum"])
            if entry["smooth"] and self.smoothing_tau > 0:
                value = self._smooth(entry, value, now)
            item = entry["item"]
            try:
                if item.fail:
                    item.fail = False
                if bad is None:
                    item.value = value
                else:
                    item.set(value, bad=bad)
                self.write_count += 1
            except ValueError:
                self.invalid_count += 1
                if self.log:
                    self.log.debug(
                        "Database rejected {} = {}".format(entry["fixid"], value)
                    )
