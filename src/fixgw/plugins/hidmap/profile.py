#  Copyright (c) 2026 Bill Mallard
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

"""HID profiles: which device to open, and how its input reports become FIX
writes.

A profile is a YAML file (doc/plugins/hidmap.md has the format). Loading it
checks everything that can be checked without the device: every field inside
its report, no key written by two entries, and, given the database, no
unknown key. An error names the profile file and line.

Fields are addressed the way HID lays them out: bits counted from the least
significant bit of the first byte after the report ID, little-endian across
bytes.
"""

import time

import yaml


class ProfileError(ValueError):
    pass


class _Map(dict):
    """A mapping that remembers the line it and each of its keys start on."""

    line = 0
    key_lines = None


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        out = _Map()
        out.line = node.start_mark.line + 1
        out.key_lines = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in out:
                raise ProfileError(
                    "line {0}: '{1}' appears twice in one entry".format(
                        key_node.start_mark.line + 1, key
                    )
                )
            out[key] = self.construct_object(value_node, deep=True)
            out.key_lines[key] = key_node.start_mark.line + 1
        return out


_Loader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _Loader.construct_mapping
)

KINDS = ("encoder", "button", "selector")
COMMON = {"byte", "bit", "bits"}
OPTIONS = {
    "encoder": COMMON | {"signed", "scale", "direction"},
    "button": COMMON | {"long_press_key", "long_press_time"},
    "selector": COMMON | {"positions"},
}


class Field:
    """An unsigned or signed integer at a bit offset in a report."""

    def __init__(self, offset, bits, signed):
        self.offset = offset
        self.bits = bits
        self.signed = signed
        self.mask = (1 << bits) - 1

    def read(self, data):
        raw = (int.from_bytes(data, "little") >> self.offset) & self.mask
        if self.signed and raw >> (self.bits - 1):
            raw -= 1 << self.bits
        return raw


class Entry:
    def __init__(self, kind, key, field, line, options):
        self.kind = kind
        self.key = key
        self.field = field
        self.line = line
        self.scale = options.get("scale", 1)
        self.direction = options.get("direction", 1)
        self.long_press_key = options.get("long_press_key") or None
        self.long_press_time = float(options.get("long_press_time", 1.0))
        self.positions = options.get("positions")

    def keys(self):
        return [k for k in (self.key, self.long_press_key) if k]


class Report:
    def __init__(self, report_id, size, entries, line):
        self.id = report_id
        self.size = size
        self.entries = entries
        self.line = line


class Profile:
    def __init__(self, name, vendor_id, product_id, serial, interface, reports):
        self.name = name
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.serial = serial
        self.interface = interface
        self.reports = reports
        self.numbered = any(r.id for r in reports.values())

    def entries(self):
        for report in self.reports.values():
            for entry in report.entries:
                yield entry

    def keys(self):
        return [k for e in self.entries() for k in e.keys()]

    def check_keys(self, known):
        """Raise ProfileError for the first key `known(key)` rejects."""
        for entry in self.entries():
            for key in entry.keys():
                if not known(key):
                    raise ProfileError(
                        "{0} line {1}: {2} is not a FIX key in this "
                        "database".format(self.name, entry.line, key)
                    )


def _int(value, what, where):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProfileError("{0}: {1} must be a whole number, not {2!r}".format(where, what, value))
    return value


def load(path, serial=None):
    with open(path) as f:
        text = f.read()
    return parse(text, path, serial)


def parse(text, name="<profile>", serial=None):
    try:
        doc = yaml.load(text, Loader=_Loader)
    except ProfileError as e:
        raise ProfileError("{0} {1}".format(name, e)) from None
    except yaml.YAMLError as e:
        raise ProfileError("{0}: not valid YAML: {1}".format(name, e)) from None
    if not isinstance(doc, _Map):
        raise ProfileError("{0}: a profile is a mapping with device and reports".format(name))

    def at(node, key=None):
        line = node.key_lines.get(key, node.line) if key else node.line
        return "{0} line {1}".format(name, line)

    device = doc.get("device")
    if not isinstance(device, _Map):
        raise ProfileError("{0}: device (vendor_id, product_id) is missing".format(at(doc)))
    for key in ("vendor_id", "product_id"):
        if key not in device:
            raise ProfileError("{0}: device {1} is missing".format(at(device), key))
    vid = _int(device["vendor_id"], "vendor_id", at(device, "vendor_id"))
    pid = _int(device["product_id"], "product_id", at(device, "product_id"))
    for key, value in (("vendor_id", vid), ("product_id", pid)):
        if not 0 <= value <= 0xFFFF:
            raise ProfileError("{0}: {1} must be 0x0000 to 0xFFFF".format(at(device, key), key))
    if serial is None:
        serial = device.get("serial")
    interface = device.get("interface")
    if interface is not None:
        interface = _int(interface, "interface", at(device, "interface"))

    report_list = doc.get("reports")
    if not isinstance(report_list, list) or not report_list:
        raise ProfileError("{0}: reports must be a list of at least one report".format(at(doc)))
    reports = {}
    writer = {}
    for rep in report_list:
        if not isinstance(rep, _Map):
            raise ProfileError("{0}: each report is a mapping".format(at(doc, "reports")))
        rid = _int(rep.get("id", 0), "id", at(rep, "id"))
        if not 0 <= rid <= 255:
            raise ProfileError("{0}: a report id is 0 to 255".format(at(rep, "id")))
        if rid in reports:
            raise ProfileError(
                "{0}: report id {1} is already described on line {2}".format(at(rep), rid, reports[rid].line)
            )
        if "size" not in rep:
            raise ProfileError("{0}: report size (bytes after the report id) is missing".format(at(rep)))
        size = _int(rep["size"], "size", at(rep, "size"))
        if not 1 <= size <= 4096:
            raise ProfileError("{0}: size must be 1 to 4096 bytes".format(at(rep, "size")))
        entries = []
        for item in rep.get("entries") or []:
            entry = _entry(item, size, at, rep)
            for key in entry.keys():
                if key in writer:
                    raise ProfileError(
                        "{0} line {1}: {2} is already written by the entry on "
                        "line {3}; one key, one writer".format(name, entry.line, key, writer[key])
                    )
                writer[key] = entry.line
            entries.append(entry)
        if not entries:
            raise ProfileError("{0}: report {1} has no entries".format(at(rep), rid))
        reports[rid] = Report(rid, size, entries, rep.line)
    if 0 in reports and len(reports) > 1:
        raise ProfileError(
            "{0}: a device either numbers all its reports or none; report id 0 "
            "cannot sit beside numbered reports".format(at(reports[0]))
        )
    return Profile(name, vid, pid, serial, interface, reports)


def _entry(item, size, at, rep):
    if not isinstance(item, _Map):
        raise ProfileError("{0}: each entry is a mapping".format(at(rep, "entries")))
    where = at(item)
    kinds = [k for k in KINDS if k in item]
    if len(kinds) != 1:
        raise ProfileError("{0}: an entry is exactly one of encoder, button or selector".format(where))
    kind = kinds[0]
    key = item[kind]
    if not isinstance(key, str) or not key:
        raise ProfileError("{0}: {1} names the FIX key it writes".format(where, kind))
    unknown = set(item) - OPTIONS[kind] - {kind}
    if unknown:
        raise ProfileError(
            "{0}: {1} does not take {2}".format(where, kind, ", ".join(sorted(map(str, unknown))))
        )
    if "byte" not in item:
        raise ProfileError("{0}: byte is missing".format(where))
    byte = _int(item["byte"], "byte", at(item, "byte"))
    bit = _int(item.get("bit", 0), "bit", at(item, "bit"))
    default_bits = {"encoder": 8, "button": 1, "selector": 8}[kind]
    bits = _int(item.get("bits", default_bits), "bits", at(item, "bits"))
    if byte < 0 or not 0 <= bit <= 7:
        raise ProfileError("{0}: byte is 0 or more and bit is 0 to 7".format(where))
    if not 1 <= bits <= 32:
        raise ProfileError("{0}: bits is 1 to 32".format(at(item, "bits")))
    if kind == "button" and bits != 1:
        raise ProfileError("{0}: a button is one bit".format(at(item, "bits")))
    offset = byte * 8 + bit
    if offset + bits > size * 8:
        raise ProfileError(
            "{0}: the field (byte {1} bit {2}, {3} bits) runs past the end of "
            "the {4}-byte report".format(where, byte, bit, bits, size)
        )
    signed = item.get("signed", kind == "encoder")
    if not isinstance(signed, bool):
        raise ProfileError("{0}: signed is true or false".format(at(item, "signed")))
    if kind == "encoder" and bits < 2:
        raise ProfileError("{0}: an encoder field needs at least 2 bits".format(where))
    options = dict(item)
    if kind == "encoder":
        scale = item.get("scale", 1)
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or scale == 0:
            raise ProfileError("{0}: scale is a non-zero number".format(at(item, "scale")))
        if item.get("direction", 1) not in (1, -1) or isinstance(item.get("direction", 1), bool):
            raise ProfileError("{0}: direction is 1 or -1".format(at(item, "direction")))
    elif kind == "button":
        lpk = item.get("long_press_key")
        if lpk is not None and (not isinstance(lpk, str) or not lpk):
            raise ProfileError("{0}: long_press_key names a FIX key".format(at(item, "long_press_key")))
        lpt = item.get("long_press_time", 1.0)
        if isinstance(lpt, bool) or not isinstance(lpt, (int, float)) or lpt <= 0:
            raise ProfileError("{0}: long_press_time is seconds, above 0".format(at(item, "long_press_time")))
    else:
        positions = item.get("positions")
        if not isinstance(positions, dict) or not positions:
            raise ProfileError(
                "{0}: a selector lists its positions (field value: value written)".format(where)
            )
        for value in positions:
            pwhere = at(positions, value) if isinstance(positions, _Map) else where
            _int(value, "a position", pwhere)
            lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
            if not lo <= value <= hi:
                raise ProfileError(
                    "{0}: position {1} cannot occur in a {2}-bit field".format(pwhere, value, bits)
                )
    return Entry(kind, key, Field(offset, bits, signed), item.line, options)


class Decoder:
    """Turns input reports into FIX writes, by a profile.

    Encoders write their signed step, times scale and direction, whenever it
    is not zero. Buttons and selectors write on a change only. A button
    starts released, so one held at connect writes True; a selector starts
    unknown, so its first report publishes its position. A field value no
    position names (a selector between detents) writes nothing.
    """

    def __init__(self, profile, write, clock=time.monotonic):
        self.profile = profile
        self.write = write
        self.clock = clock
        self.reports = 0
        self.dropped = 0
        self.last_drop = ""
        self.writes = 0
        self.reset()

    def reset(self):
        self.state = {}
        self.pressed_at = {}

    def _put(self, key, value):
        self.writes += 1
        self.write(key, value)

    def _drop(self, why):
        self.dropped += 1
        self.last_drop = why
        return False

    def feed(self, report):
        """Decode one report as read from hidraw (report id first when the
        device numbers its reports). False if it was dropped."""
        if self.profile.numbered:
            if not report:
                return self._drop("empty report")
            rid, data = report[0], report[1:]
        else:
            rid, data = 0, report
        spec = self.profile.reports.get(rid)
        if spec is None:
            return self._drop("report id {0} is not in the profile".format(rid))
        if len(data) != spec.size:
            return self._drop(
                "report {0} is {1} bytes, the profile says {2}".format(rid, len(data), spec.size)
            )
        self.reports += 1
        for entry in spec.entries:
            value = entry.field.read(data)
            if entry.kind == "encoder":
                if value:
                    self._put(entry.key, value * entry.scale * entry.direction)
            elif entry.kind == "button":
                self._button(entry, bool(value))
            else:
                self._selector(entry, value)
        return True

    def _button(self, entry, down):
        if down == self.state.get(entry.key, False):
            return
        self.state[entry.key] = down
        if down:
            self.pressed_at[entry.key] = self.clock()
            self._put(entry.key, True)
            return
        held = self.clock() - self.pressed_at.pop(entry.key)
        self._put(entry.key, False)
        if entry.long_press_key and held >= entry.long_press_time:
            self._put(entry.long_press_key, True)
            self._put(entry.long_press_key, False)

    def _selector(self, entry, value):
        if value not in entry.positions:
            return
        written = entry.positions[value]
        if self.state.get(entry.key, _UNSET) == written:
            return
        self.state[entry.key] = written
        self._put(entry.key, written)

    def disconnected(self):
        """Release every held button, with no long press, and forget all
        state so the next session starts fresh."""
        for entry in self.profile.entries():
            if entry.kind == "button" and self.state.get(entry.key):
                self._put(entry.key, False)
        self.reset()


_UNSET = object()
