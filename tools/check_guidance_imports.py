#!/usr/bin/env python3
"""Does anything ArduPilot-specific cross the inner-loop interface?  (FGC1,
AER-8479; doc/flight_guidance.md sections 3.2 and 3.5)

The guidance computer drives its inner loop only through the IL* keys, so a
second inner loop can replace ArduPlane without touching the mode logic.
That holds only while the mode logic never learns ArduPilot. This check
fails when a checked file

- imports pymavlink, mavutil or the MAVLink plugin;
- names a MAVLink command or constant (``MAV_CMD_...``, ``MAV_...``,
  ``MAVLINK_...``) or a guided-slew command (``GUIDED_CHANGE_...``);
- names an ArduPlane mode (``GUIDED``, ``FBWA``, ``CRUISE``, ...), as a whole
  upper-case word. ``AUTO`` is left out: it is also ``APDISCSRC``'s cause;
- names an ArduPilot parameter (``TECS_...``, ``ARSPD_...``,
  ``SERVO3_FUNCTION``, ...).

Code, strings and comments are all read: a comment that names GUIDED is the
start of a law tuned to ArduPlane. The checked files are everything under
``src/fixgw/plugins/guidance/``, the interface (``src/fixgw/inner_loop.py``),
the stand-in inner loop (``tests/standin_inner_loop.py``), the conformance
suite every provider is run against (``tests/inner_loop_conformance.py``,
ILMON2) and the SITL
harness's sequences (``tests/sitl/*_sequence.py``, FGCCI), which must run
unchanged on any inner loop.

Usage:
    python tools/check_guidance_imports.py [ROOT]   # exit 1 on a hit
"""

import ast
import os
import re
import sys

GUIDANCE_DIR = "src/fixgw/plugins/guidance"
FILES = ("src/fixgw/inner_loop.py", "tests/standin_inner_loop.py", "tests/inner_loop_conformance.py")
SEQUENCE_DIR = "tests/sitl"

BANNED_IMPORTS = ("pymavlink", "mavutil", "fixgw.plugins.mavlink")

# pymavlink's mode_mapping_apm (ArduPlane), less AUTO.
MODES = ("ACRO", "AUTOTUNE", "AVOID_ADSB", "CIRCLE", "CRUISE", "FBWA", "FBWB",
         "GUIDED", "INITIALISING", "LOITER", "LOITERALTQLAND", "MANUAL",
         "QACRO", "QAUTOTUNE", "QHOVER", "QLAND", "QLOITER", "QRTL",
         "QSTABILIZE", "RTL", "STABILIZE", "TAKEOFF", "THERMAL", "TRAINING")

# ArduPlane parameter groups. GPS_ is left out: it is also a FIX key prefix.
PARAM_PREFIXES = ("TECS", "ARSPD", r"SERVO\d+", r"RC\d+", "THR", "RLL",
                  "PTCH", "RLL2SRV", "PTCH2SRV", "YAW2SRV", "NAVL1", "LIM",
                  "TRIM", "EK2", "EK3", "AHRS", "FLTMODE", "AIRSPEED", "KFF",
                  "STAB", "Q", "FS", "SCALING", "TKOFF", "LAND", "ARMING",
                  "MIS", "INS", "COMPASS", "AUTOTUNE")

WORDS = [
    ("a MAVLink name", re.compile(r"\b(MAV_[A-Z0-9_]+|MAVLINK_[A-Z0-9_]+|GUIDED_CHANGE_[A-Z_]+)\b")),
    ("an ArduPilot parameter", re.compile(r"\b(?:%s)_[A-Z0-9_]+\b" % "|".join(PARAM_PREFIXES))),
    ("an ArduPlane mode", re.compile(r"\b(%s)\b" % "|".join(MODES))),
]


def checked_files(root):
    paths = [os.path.join(root, f) for f in FILES if os.path.exists(os.path.join(root, f))]
    top = os.path.join(root, GUIDANCE_DIR)
    for d, _dirs, files in os.walk(top):
        for f in sorted(files):
            if f.endswith((".py", ".yaml", ".yml")):
                paths.append(os.path.join(d, f))
    top = os.path.join(root, SEQUENCE_DIR)
    if os.path.isdir(top):
        paths += [os.path.join(top, f) for f in sorted(os.listdir(top))
                  if f.endswith("_sequence.py")]
    return paths


def _banned(module):
    return any(module == b or module.startswith(b + ".") or module.endswith("." + b)
               for b in BANNED_IMPORTS)


def hits_in(path, text):
    """(line, what) for each hit in one file's text."""
    hits = []
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            return [(exc.lineno or 0, "does not parse")]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base] + ["%s.%s" % (base, a.name) for a in node.names]
            else:
                continue
            for name in names:
                if _banned(name):
                    hits.append((node.lineno, "imports %s" % name))
                    break
    for n, line in enumerate(text.splitlines(), 1):
        for what, rx in WORDS:
            for m in rx.finditer(line):
                hits.append((n, "names %s, %s" % (what, m.group(0))))
    return sorted(hits)


def check(root):
    """(relative path, line, what) for every hit under ``root``."""
    out = []
    for path in checked_files(root):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        out += [(rel, line, what) for line, what in hits_in(path, text)]
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = argv[0] if argv else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    hits = check(root)
    for rel, line, what in hits:
        print("::error file={0},line={1}::{0}:{1}: {2}. ArduPilot stays behind the "
              "inner-loop interface (doc/flight_guidance.md 3.2); move it to "
              "plugins/mavlink/inner_loop.py".format(rel, line, what))
    if not hits:
        print("Nothing ArduPilot-specific in %d guidance and interface files"
              % len(checked_files(root)))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
