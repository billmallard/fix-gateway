#!/usr/bin/env python3
"""Who writes each FIX key, and the CI ratchet on it (ARCHG1, AER-6350).

A static scan of this tree for proven writes to FIX keys, checked against two
committed records:

  src/fixgw/database/writers.yaml    the writer register: every key a module
                                     writes, its writers, its units, the datum
                                     of an altitude or position key, and the
                                     selector of a selected key.  A design
                                     record; the gateway never loads it.
  tests/arch/key_writers_baseline.yaml
                                     the keys allowed more than one live
                                     writer today, each with its writers.  It
                                     may only shrink.

and a third, `tests/arch/concept_names.yaml`, which pins where the classes
named for the route concepts (`Waypoint`, `Leg`, ...), or shaped like a
waypoint by their fields, are defined.

The write detection is a port of the ARCH0 inventory (maos-workspace
`makerplane/briefs/architecture_audit/inventory.py`): an AST walk over the
write calls, wrapper functions that hand a parameter to a write, module
constants that name a key, `item = get_item(KEY); item.value = v` (and
`.set()`, `.output_value()`, and an item from a function that returns one for
a key parameter), a loop over a module-level table of keys, and the
`outputs:`/`inputs:` paths of the shipped YAML (a canfix map's `inputs` are
bus-to-database writes; a compute function's `output` is its write).  For
pyEfis (ARCHG2b): a wrapper over such a getter, a function that returns a key
name built from its parameters, a loop over a module-level tuple of rows, a
`BugBinding("KEY")`'s `.item`, and a `# writes: KEY` comment on a write whose
item comes from elsewhere.  And (BRF37) a name bound to a write (`w =
self.parent.db_write`), a dict from a word to a key name (`self.keys["supp"]`
for `f"NAV{n}SUPP"`), and `get_item(KEY).set()`.  Static only: nothing under
`plugins/` is imported.  The key catalog comes from the real database loader,
so templated keys (`CHTec` -> `CHT11`) expand as the running gateway expands
them, with two engines (CATALOG_VARS).

Usage:
    python tools/check_key_writers.py                 # check; exit 1 on a failure
    python tools/check_key_writers.py --generate [--pyefis PYEFIS_CHECKOUT]

and, for the provider declaration (SRC4, AER-6455), the per-writer `datum`,
`quality`, `on_loss` and `rate_hz` columns of the ARCH2 section 3.2 source
keys, with `tests/arch/datum_baseline.yaml`: the keys whose writers declare
more than one datum today.  It may only shrink.

and, for the reader half (PROV1, AER-7016), a read pass over the same
literal forms: each module the register lists under a key's `readers` must
read the key in its code, and the `on_invalid`, `substitute` and `handoff`
cells must hold.  A read the register does not declare is printed as a
notice.  tools/check_provider_coverage.py joins the halves for an install.

Writers count by class, as roadmap 9.1 states them (ARCHG3b, AER-6683): a
key's pyEfis modules are the panel, one writer; and a pilot setting
(`SETTING_KEYS`, `kind: setting` in the register) may have the panel and
external devices as writers, when each device declares an `echo` that follows
the panel; and a command channel (`COMMAND_KEYS`, `kind: command`) may have
the writers granted to it, because `seq` arbitrates it (AER-7036).

`--generate` rewrites the records from the scan.  It keeps what a scan cannot
know -- the provider columns and the pyEfis writers -- from the existing register,
or takes the pyEfis writers from a scan of a pyEfis checkout when one is given.
The ratchet is the check; regenerating to make it pass is the thing a reviewer
looks for.
"""
import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tokenize
from collections import defaultdict

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REGISTER = os.path.join("src", "fixgw", "database", "writers.yaml")
BASELINE = os.path.join("tests", "arch", "key_writers_baseline.yaml")
CONCEPTS = os.path.join("tests", "arch", "concept_names.yaml")
DATUM_BASELINE = os.path.join("tests", "arch", "datum_baseline.yaml")
COMPUTE_CONFIG = os.path.join("src", "fixgw", "config", "connections", "compute.yaml")

SKIP_DIRS = {".git", "node_modules", "tests", "test", "doc", "docs", "evidence",
             "__pycache__", "build", "dist", ".venv", "venv"}

# ---- FIX access API, by call name ----------------------------------------
WRITE_CALLS = {"db_write", "write", "set_value", "setValue"}
# Methods of an item that write it: `set(v)`, and pyEfis's `output_value()`,
# which sends the item's value to the gateway (a local `.value =` alone does
# not reach the bus in pyEfis).
ITEM_WRITES = {"set", "output_value"}
# A callback on a key is a read of every write to it (xplane's COM requests),
# and so is RequestChannel.listen (src/fixgw/request_channel.py), which adds one.
READ_CALLS = {"db_read", "read", "db_get_item", "get_item", "get_raw_item",
              "getItem", "db_get_value", "get_value", "db_callback_add", "listen"}
# Objects made for one key whose `.item` is that key's item: pyEfis's
# `bugs.BugBinding("BANKBUG", self)`.
BINDINGS = {"BugBinding"}
# A write whose item the scan cannot name -- it comes from the panel config,
# through another module -- says which keys it reaches (ARCHG2b):
#     item.output_value()  # writes: HEADBUG, NAV1CRS
# on the write's line, or alone on the line above it.
WRITES_COMMENT = re.compile(r"#\s*writes:\s*(.*)$")

# ---- writer categories (fix-gateway module -> category) ------------------
# ilbox: our own inner loop's box on the simulator bench (ILOOP2): its sensors
# and its surfaces are X-Plane's, so it can fly only a simulator. It leaves this
# set, and needs a new pass, when ILOOP6 puts it on its own hardware.
SIM = {"xplane", "fgfs", "demo", "data_playback", "test", "sim", "flown_baseline", "ilbox"}
RELAY = {"netfix", "command", "state_persist", "db_persister", "data_recorder",
         "client", "server", "database", "plugins", "tools"}
COMPUTE = {"compute", "quorum", "cas", "annunciate", "flightplan", "system",
           "dimmer", "gdl90_out", "audio"}
# Categories whose writers count toward "more than one live writer".  A
# simulator or a relay (netfix carrying a client's write) stands in for, or
# passes on, a live writer; it is declared, but it is not a second source.
LIVE = ("source", "compute", "display")
REGISTER_LISTS = ("writers", "pyefis", "sim", "relay")   # register field per category
FIELD_OF = {"source": "writers", "compute": "writers", "display": "pyefis",
            "sim": "sim", "relay": "relay"}

TOOL_FILE = re.compile(r"(^|/)(tools|scripts|bench|examples?)/|(^|/)conftest\.py$|"
                       r"(^|/)(render_|bench_|make_|svs_capture)[^/]*\.py$")

# Altitude and position keys, by the catalog's description: these carry a datum.
DATUM_KEY = re.compile(r"altitude|latitude|longitude|el+ipsoid|above ground", re.I)

# ---- the provider declaration (SRC4, AER-6455) ---------------------------
# The source keys of ARCH2 section 3.2 (maos-workspace
# makerplane/briefs/architecture_audit.md): position, GPS altitude and
# quality, indicated altitude, attitude, accelerations, airspeed, the baro
# setting, the active waypoint and the navigation guidance.  Each writer of
# one of these declares, per key, what it signals about quality and what it
# does when it loses its input; altitude, position, heading, track and
# accuracy keys also declare the datum or statistic it writes.
#
# Position and its qualifiers come from the position slots (SRC5a): each
# source writes its own slot, GPS1LAT and the rest, and declares there; the
# canonical keys are the position select's, one writer, with the selected
# slot's datum and flags.
POSITION_GROUP = ("LAT", "LONG", "TALT", "GS", "TRACK",
                  "GPS_FIX_TYPE", "GPS_ACCURACY_HORIZ", "GPS_ACCURACY_VERTICAL",
                  "GPS_ACCURACY_SPEED", "GPS_SATS_VISIBLE", "GPS_SATS_TRACKED",
                  "GPS_ELLIPSOID_ALT", "GPS_PROTECTION_HORIZ",
                  "GPS_PROTECTION_VERT")   # fixgw.position.GROUP; a test holds them equal
POSITION_SLOTS = 3


def slot_key(n, key):
    """fixgw.position.slot_key: LAT -> GPS<n>LAT, GPS_FIX_TYPE -> GPS<n>FIX_TYPE."""
    return "GPS%d%s" % (n, key[4:] if key.startswith("GPS_") else key)


# slot key -> its canonical key
SLOT_OF = {slot_key(n, k): k for n in range(1, POSITION_SLOTS + 1) for k in POSITION_GROUP}

PROVIDER_KEYS = tuple(sorted(SLOT_OF)) + (
    "ALT",
    "PITCH", "ROLL", "HEAD",
    "ALAT", "ANORM", "ROT",
    "IAS", "TAS",
    "BARO",
    "WPLAT", "WPLON", "WPNAME",
    "EXTCRS", "EXTCDI", "EXTTF", "EXTXTK", "GPSCRS", "GPSCDI", "COURSE", "CDI",
)
DIRECTION_KEYS = {"HEAD", "TRACK"} | {k for k, c in SLOT_OF.items() if c == "TRACK"}
STATISTIC_KEYS = {"GPS_ACCURACY_HORIZ", "GPS_ACCURACY_VERTICAL", "GPS_ACCURACY_SPEED"}
STATISTIC_KEYS |= {k for k, c in SLOT_OF.items() if c in STATISTIC_KEYS}
# A sign that differs between writers turns the reading upside down (ANORMSIGN1).
ACCEL_KEYS = {"ANORM", "ALONG"}
COLUMNS = ("datum", "quality", "on_loss", "rate_hz", "echo", "origin")

# A cell is "<token>[, <token>...][: note]".
DATUMS = {
    # altitude
    "indicated", "pressure", "msl", "ellipsoid", "above_home", "above_ground", "density",
    # position
    "wgs84",
    # heading and track
    "magnetic", "true",
    # normal acceleration: the load factor on the body normal axis, +1 g in
    # level flight, whatever sign the sensor's own axis reads (ANORMSIGN1)
    "load_factor",
    # longitudinal acceleration: the specific force on the body's forward
    # axis, +sin(pitch) g at rest and more accelerating (AIRLAG1)
    "body_forward",
    # the statistic of an accuracy key: a 95 % bound, one sigma, a constant
    # the writer assumes, or a source that does not say
    "p95", "one_sigma", "assumed", "unstated",
    # nobody has read the writer's code
    "unrecorded",
}
# These two cannot be shown to agree with anything, even each other.
UNKNOWN_DATUMS = {"unrecorded", "unstated"}
# A flag the writer sets on the key itself, `passthrough` for one that copies
# its source's flags (the canfix sender's, a compute select's), or the FIX
# keys it writes that qualify this one (GPS_FIX_TYPE, GPS_ACCURACY_HORIZ).
QUALITY_FLAGS = {"none", "bad", "fail", "passthrough"}
ON_LOSS = {
    "silence",      # stops writing; the key goes old after its tol
    "fail",         # sets the fail flag
    "holds_last",   # keeps writing its last value, so a dead source stays fresh
    "writes_zero",  # writes a valid 0 or a default
    "on_change",    # a setting or an engine output, written when it changes
    "follows",      # a compute select: the chosen source's value and flags
}

# ---- writer classes (ARCHG3b, AER-6683) ----------------------------------
# Roadmap 9.1 counts writers by class (Bill, 2026-11-26, card 08ec3c22 on
# AER-6623).  The panel, all of pyEfis's modules together, is one writer.
# A pilot setting may be written by the panel and by external devices, each
# device under the echo rule; extending the list of settings is Bill's
# ruling, so it lives here, and a `kind: setting` on another key fails.
SETTING_KEYS = ("ALTSEL", "VSSEL", "IASSEL", "HEADBUG", "NAV1CRS", "NAV2CRS", "BARO")
PANEL = "pyefis"
# How an external writer of a setting keeps from fighting the panel.
ECHO = {
    "echo_rule",     # writes only when its device moved past its eps from the value it last
                     # agreed with the bus, and holds a value it was sent until the device
                     # shows it or a settle time passes (xplane/autopilot.py)
    "overwrites",    # anything short of that: it writes each value its device reports,
                     # whatever the panel set (MAOS-DESIGN 3c3970f names only the echo rule)
    "on_request",    # writes only in answer to the pilot's own request, at that moment:
                     # the guidance computer sets VSSEL to the current rate on three
                     # requests only, AP pressed to engage, VS pressed in VS and ALT
                     # pressed in ALT hold (the engage default, D2; SITLAP1, Elon on
                     # AER-8535), and FD pressed (FGCFD); and writes a VSSEL entered
                     # past the vertical-speed limits back at the limit (VSLIM1, Bill
                     # on fix-gateway#813: "not possible to enter an extreme number");
                     # a test holds it to zero writes otherwise
}
# Where a writer's value comes from (PROV1, ORG-020): its own sensor, or
# another device's value passed on, which a redundant lane must not count as
# independent.  A writer with no cell is `own`.
ORIGIN = {"own", "relayed"}

# ---- the reader half (PROV1, AER-7016) -----------------------------------
# Per key, each fix-gateway module that reads it:
#   readers     requires (the reader's output is withheld, or useless to the
#               device it feeds, without the key) or optional
#   on_invalid  what the reader sends or does when the key is old, bad,
#               failed or never written; required of a `requires` reader
#   substitute  what stands in when no source writes the key: a setting of
#               the reader's (`assumed_accuracy_ft`) or another key it reads
#               (`TALT`), and in the note, its guard
# and per key, for an exchange between modules:
#   handoff     echo_rule (a pilot setting, roadmap 9.1(b)) or
#               `staging: <SEQ key>`: the block is complete when the SEQ key
#               changes, which its writer writes last
NEEDS = {"requires", "optional"}
ON_INVALID = {
    "not_available",  # sends its protocol's "not available" code for the field
    "withholds",      # does not send the message, or produce the output, that needs it
    "flags_output",   # produces its output with the input's old/bad/fail flags, or sets one
    "substitute",     # uses its declared substitute (the `substitute` cell)
    "ignores",        # carries on without it: an input left out, a request not acted on
    "uses_value",     # uses the value whatever its flags
    "unrecorded",     # nobody has read the reader's code for this
}
HANDOFF = {"echo_rule", "staging"}
READER_COLUMNS = ("readers", "on_invalid", "substitute")
CONNECTIONS = os.path.join("src", "fixgw", "config", "connections")

# The echo that lets a setting have the panel and the device as writers.
# A key with an `overwrites` writer is counted as any other key.
ECHO_FOLLOWS = {"echo_rule", "on_request"}
# 9.1(c): a command channel is arbitrated by `seq` rather than held to one
# writer.  Each write is an event, so no `select` applies.  The grant is per
# key and closed: 9.1's FPLCMD block grants the panel and says a third writer
# needs its own ruling, and Elon granted the panel and the Tessera head on
# APCMD under 9.1(c) (AER-7033, 2026-11-30).  A key or a writer added here is
# a ruling, routed through Elon, then a change a reviewer sees.  APCMD carries
# its seq in the line since AFC9 (AER-8335), so 9.1(c) holds across writers.
COMMAND_KEYS = {
    "APCMD": (PANEL, "tessera"),
    "FPLCMD": (PANEL,),
    # One per COM radio (Bill's ruling on AER-7243, 2026-12-03; TESS6): the
    # Tessera COM page's FLIP-FLOP writes "<seq> SWAP".
    "COMCMD1": (PANEL, "tessera"),
    "COMCMD2": (PANEL, "tessera"),
    "COMCMD3": (PANEL, "tessera"),
    "COMCMD4": (PANEL, "tessera"),
    # The audio panel's one request channel (AUD0, doc/audio_panel_keys.md
    # section 3; AUD1): every verb an absolute target or a signed step, so
    # two heads writing at once agree.  A ruling for Elon (ORG-019), routed
    # in AUD1's PR.
    "AUDCMD": (PANEL, "tessera"),
    # One per NAV radio (NAVR1, AER-7529; Bill's NAVR1 item, 2026-12-06: the
    # shape the COM contract proved, a `kind: command` key for SWAP). No head
    # writes it yet; the Tessera NAV page (NAVR2) and the glass radio (NAVR3)
    # are the grants, as for COMCMDd.  A ruling for Elon (ORG-019), routed in
    # NAVR1's PR.
    "NAVCMD1": (PANEL, "tessera"),
    "NAVCMD2": (PANEL, "tessera"),
    # The fuel computer's command channel (FUELC2; roadmap 9.1 "Fuel
    # computer", D1 ratified by Bill on AER-7686, 2026-12-10).  Closed, as
    # for FPLCMD: a Tessera fuel page needs its own ruling.
    "FUELCMD": (PANEL,),
    # The transponder's command channel (XPDR1, AER-8407;
    # doc/transponder_control_spec.md section 4.2, passed by Architecture on
    # AER-8341, 2026-12-17): CODE, VFR, MODE, IDENT and FLTID, every verb
    # but IDENT an absolute target.  The Tessera XPDR page (XPDR2) and the
    # glass instrument (XPDR3) are the grants, closed as COMCMDd's: a CAN
    # control head (XPDR6) needs its own ruling.  A ruling for Elon
    # (ORG-019), routed in XPDR1's PR.
    "XPDRCMD": (PANEL, "tessera"),
}
# A claimed key (SITLAP1, AER-8434; doc/flight_guidance.md section 8): the
# autopilot state keys, which one autopilot source holds per process.
# fixgw.autopilot.claim gives them to the first source to open, and every
# other stays off with a log line naming the holder, so two of the granted
# writers never write them in one gateway.  The grant is closed: a writer
# added here is a ruling for Elon (ORG-019).  The keys are
# fixgw.autopilot.STATE_KEYS (tests/arch/test_key_writers.py holds them
# equal).  mavlink left the grant with AFC7's direct writing (FGCSRC, D6,
# Bill 2026-12-19; Elon's condition on AER-8535), so the guidance computer
# is the one live writer and X-Plane's adapter the sim writer.
CLAIMED_WRITERS = ("guidance",)
CLAIMED_KEYS = dict.fromkeys(
    ("APENG", "FDENG", "YDENG", "APLAT", "APLATARM", "APVERT", "APVERTARM",
     "APALTCAP", "APALTREF", "FDPITCH", "FDROLL", "APCAPS", "APMSG", "APDISC",
     "APDISCSRC"), CLAIMED_WRITERS)
# The traffic source slots (TFCNET4; roadmap 9.1, "Traffic source slots"):
# each traffic source writes its own slot, TFS1 or TFS2, a whole copy of the
# TFC block, one writer per slot by configuration, and compute's traffic
# select is the TFC block's one writer.  fixgw.plugins.stratux.traffic
# .open_slot (or .claim) gives a slot to the first source to open it, and
# another leaves its traffic off with a log line naming the holder.  The
# grant is Elon's ruling for the TFC block (TFCREG1, ORG-019, on AER-8760,
# 2026-12-23), carried to the slots: stratux and tfcnet live, demo the sim
# writer.  A writer added here is a ruling for Elon.  The writes are under
# names the scan cannot follow (TrafficWriter's prefix + "%d" % n, and the
# counters through self._block(...)), so a module that takes a slot is read
# as writing every key of both slots, since its config names the slot
# (claim_writes).  The keys come from the slot catalog file: an indexed key
# stands for each of its target slots.
TRAFFIC_CATALOG = os.path.join("src", "fixgw", "config", "database", "traffic_slots.yaml")
TRAFFIC_CLAIM = "fixgw.plugins.stratux.traffic"
TRAFFIC_CLAIM_CALLS = ("claim", "open_slot")
TRAFFIC_WRITERS = ("stratux", "tfcnet")


def catalog_patterns(rel):
    """One pattern per key a database file declares, its lowercase index
    letter standing for any slot number (TFCkTGT -> TFC1TGT..TFC32TGT)."""
    with open(os.path.join(ROOT, rel)) as f:
        items = yaml.safe_load(f)["items"]
    return [re.compile("^" + re.sub("[a-z]", "[0-9]+", i["key"]) + "$") for i in items]


TRAFFIC_KEYS = catalog_patterns(TRAFFIC_CATALOG)
# claim -> (what a key of it is, what one source holds it for, the claim,
# the constant that grants it)
CLAIMS = {
    "autopilot": ("an autopilot state key", "process", "fixgw.autopilot.claim",
                  "CLAIMED_WRITERS"),
}
# The position slots (SRC5a; roadmap 9.1, "Source selection for position"):
# one writer per slot, by configuration.  A position source's config names
# its slot (`position_slot`), and the first to start takes it for the process
# (fixgw.position.claim_slot); another stays off it with a log line naming
# the holder, so two of the granted writers never write one slot in one
# gateway.  The grant is closed, like CLAIMED_WRITERS: a new live position
# source is a ruling.  The sims write a slot too, and are not live writers.
# avionicsduino: Bill, 2026-12-25 (fix-gateway#687, AVDPOS1), the board's GPS
# writes the slot its connection config names.
# stratux joined on Bill's ruling, fix-gateway#685 (STXPOS1, 2026-12-25).
SLOT_WRITERS = ("avionicsduino", "gpsd", "mavlink", "navigator_adapter", "stratux")
SLOT_KEYS = dict.fromkeys(SLOT_OF, SLOT_WRITERS)


def is_traffic_slot_key(key):
    return any(rx.match(key) for rx in TRAFFIC_KEYS)


def slot_grant(key):
    """(what a slot key is, how its source takes it, the granted writers, the
    constant that grants them) for a position or traffic slot key, or None."""
    if key in SLOT_KEYS:
        return ("a position slot key", "fixgw.position.claim_slot", SLOT_KEYS[key],
                "SLOT_WRITERS")
    if is_traffic_slot_key(key):
        return ("a traffic source slot key", TRAFFIC_CLAIM + ".open_slot", TRAFFIC_WRITERS,
                "TRAFFIC_WRITERS")
    return None
KINDS = ("setting", "command", "claimed", "slot")

FIX_DECLARE = ("declare it in src/fixgw/database/writers.yaml and add the roadmap "
               "9.1 block (doc/key_writers.md)")
FIX_SELECTOR = ("add a selector: each source writes its own key and one compute "
                "`select` writes {key} (the bearing-pointer pattern, roadmap 9.1; "
                "doc/key_writers.md)")


class ScanError(ValueError):
    """A `# writes:` comment the scan cannot honour."""


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def walk(root, exts):
    for d, subdirs, files in os.walk(root):
        subdirs[:] = sorted(s for s in subdirs if s not in SKIP_DIRS)
        for f in sorted(files):
            if f.startswith("test_") or f.endswith("_test.py"):
                continue
            if os.path.splitext(f)[1] in exts:
                yield os.path.join(d, f)


def module_of(repo, rel):
    """fix-gateway: the plugin directory or file; pyEfis: the instrument."""
    parts = rel.split("/")
    if repo == "fix-gateway":
        if "plugins" in parts:
            i = parts.index("plugins")
            nxt = parts[i + 1] if len(parts) > i + 1 else ""
            return os.path.splitext(nxt)[0]
        if "sim" in parts:
            return "sim"
        if parts[0] == "tools":
            return "tools"
        if "config" in parts:
            if "avionicsduino" in parts:
                return "avionicsduino"
            stem = os.path.splitext(parts[-1])[0]
            return {"map": "canfix", "two_lane_map": "canfix", "fix_fgfs": "fgfs"}.get(stem, stem)
        return parts[-2] if len(parts) > 1 else parts[0]
    if "instruments" in parts:
        i = parts.index("instruments")
        return "pyefis/instruments/" + os.path.splitext(parts[i + 1])[0]
    return "pyefis/" + (parts[-2] if len(parts) > 2 else parts[-1])


def category(repo, module, rel=""):
    if TOOL_FILE.search(rel):
        return "tool"
    if repo == "pyEfis":
        return "display"
    if module in SIM:
        return "sim"
    if module in RELAY:
        return "relay"
    if module in COMPUTE:
        return "compute"
    return "source"


# ---- catalog ---------------------------------------------------------------
# variables.yaml counts the scan widens: the shipped config has one engine,
# and a plugin that writes the second engine's keys (shadin's FUELF2) wrote
# keys outside the catalog, so the scan never saw them (BRF37).
CATALOG_VARS = {"e": 2}


def load_catalog(root):
    """key -> {"key", "description", "type", "units"}, from the real database
    loader (tools/dump_fix_keys.py), run in a child process so the caller's
    fixgw.database is left alone, with the counts of CATALOG_VARS."""
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "fix_keys.json")
        var = [a for k, n in sorted(CATALOG_VARS.items()) for a in ("--var", "%s=%d" % (k, n))]
        subprocess.run([sys.executable, os.path.join(root, "tools", "dump_fix_keys.py"), "-o", out] + var,
                       cwd=root, check=True, stdout=subprocess.DEVNULL)
        with open(out) as f:
            return {k["key"]: k for k in json.load(f)["keys"]}


def key_pattern_match(prefix, suffix, catalog):
    rx = re.compile("^" + re.escape(prefix) + r"[A-Za-z0-9]{1,3}" + re.escape(suffix) + "$")
    return sorted(k for k in catalog if rx.match(k))


# A placeholder in a key name: any short instance (`QVOTE{n}`), or digits
# where the format says so (`"FPLIMP%dID" % i`).
ANY_PART = r"[A-Za-z0-9]{1,3}"
DIGIT_PART = r"[0-9]{1,3}"
INT = "int"                    # a loop counter: range() or enumerate()
PCT_SPEC = re.compile(r"%(?:\([^)]*\))?[-#0 +]*[0-9*]*(?:\.[0-9*]+)?([diouxXeEfFgGcrsa%])")
BRACE_SPEC = re.compile(r"\{([^{}!:]*)(?:![rsa])?(?::[^{}]*)?\}")


def template_match(parts, catalog):
    """The keys a built name can be: `parts` alternates literal text with
    placeholder regexes.  None unless it starts with literal text."""
    if not parts or not isinstance(parts[0], str) or not parts[0]:
        return []
    rx = re.compile("^" + "".join(re.escape(p) if isinstance(p, str) else p[0]
                                  for p in parts) + "$")
    return sorted(k for k in catalog if rx.match(k))


# ---- python writes ---------------------------------------------------------
class KeyVisitor(ast.NodeVisitor):
    def __init__(self, catalog, consts, wrappers=None, tables=None, getters=None,
                 builders=None, literals=None, declared=None, keymaps=None, via=None):
        self.wrappers = wrappers or {}
        self.cat = catalog
        self.consts = consts          # module-level NAME = "KEY"
        self.tables = tables or {}    # module-level NAME = [keys]
        self.getters = getters or {}  # functions returning the item for a key
        self.builders = builders or {}  # functions returning a key name: params, expr
        self.literals = literals or {}  # module-level NAME = (literal rows)
        self.declared = declared or {}  # line -> keys of its `# writes:` comment
        self.keymaps = keymaps or {}  # dotted name -> {"word": key name expr}
        self.via = via or {}          # wrapper -> the key map its key argument indexes
        self.declared_used = {}       # line -> "declared" or "named" (the scan knew it)
        self.subst = [{}]             # a name function's parameters -> the call's arguments
        self.refs = []                # (line, key, how)
        self.items = [{}]             # scopes: var/attr name -> key
        self.loops = [{}]             # `for x in ("A", "B")` or a table: x -> its strings; a counter -> INT

    def keys_of(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in self.cat:
                return [node.value], "literal"
        if isinstance(node, ast.Name) and node.id in self.consts:
            return [self.consts[node.id]], "constant"
        if isinstance(node, ast.Attribute) and node.attr in self.consts:
            return [self.consts[node.attr]], "constant"
        if isinstance(node, ast.Name) and isinstance(self.loop_values(node), list):
            ks = [k for k in self.loop_values(node) if k in self.cat]
            if ks:
                return ks, "loop over %s" % (self.loop_values(node, "/table") or "literals")
        if isinstance(node, ast.Subscript) and dotted(node.value) in self.keymaps:
            return self.keymap_keys(dotted(node.value), node.slice)
        if isinstance(node, ast.Call) and call_name(node) in self.builders:
            params, expr = self.builders[call_name(node)]
            sub = dict(zip(params, node.args))
            sub.update((k.arg, k.value) for k in node.keywords if k.arg in params)
            self.subst.append(sub)
            try:
                ks, how = self.keys_of(expr)
            finally:
                self.subst.pop()
            return ks, ("%s() %s" % (call_name(node), how)) if ks else ""
        parts, how = self.name_parts(node)
        if parts:
            ks = template_match(parts, self.cat)
            if ks:
                return ks, "%s %s" % (how, "".join(p if isinstance(p, str) else p[1] for p in parts))
        return [], ""

    def keymap_keys(self, name, word):
        """The keys `name[word]` can be, for a key map and a literal word."""
        expr = self.keymaps.get(name, {}).get(word.value) \
            if isinstance(word, ast.Constant) and isinstance(word.value, str) else None
        if expr is None:
            return [], ""
        ks, how = self.keys_of(expr)
        return ks, ("%s[%r] %s" % (name, word.value, how)) if ks else ""

    def loop_values(self, node, suffix=""):
        for scope in reversed(self.loops):
            if node.id in scope:
                return scope.get(node.id + suffix)
        return None

    def placeholder(self, node, spec_char=""):
        """(regex, shown) for one placeholder: the strings a loop binds it
        to, else an instance.  In a name function, a parameter stands for the
        call's argument."""
        if isinstance(node, ast.Name) and node.id in self.subst[-1]:
            node = self.subst[-1][node.id]
            if isinstance(node, ast.Constant) and isinstance(node.value, (str, int)):
                return re.escape(str(node.value)), str(node.value)
        vals = self.loop_values(node) if isinstance(node, ast.Name) else None
        if vals == INT or (spec_char and spec_char in "diu"):
            return DIGIT_PART, "{n}"
        if vals:
            return "(?:%s)" % "|".join(re.escape(v) for v in vals), "{%s}" % node.id
        return ANY_PART, "{}"

    def name_parts(self, node):
        """A key name built at run time, as literal text and placeholders:
        an f-string, `"FPL%dID" % i`, or `"FPL{}ID".format(i)`."""
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant):
                    parts.append(str(v.value))
                else:
                    parts.append(self.placeholder(v.value))
            return parts, "f-string"
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and \
                isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            args = list(node.right.elts) if isinstance(node.right, ast.Tuple) else [node.right]
            parts, pos, text = [], 0, node.left.value
            for m in PCT_SPEC.finditer(text):
                parts.append(text[pos:m.start()])
                if m.group(1) == "%":
                    parts.append("%")
                else:
                    arg = args.pop(0) if args else None
                    parts.append(self.placeholder(arg, m.group(1)))
                pos = m.end()
            parts.append(text[pos:])
            return merge_literals(parts), "%-format"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                node.func.attr == "format" and isinstance(node.func.value, ast.Constant) and \
                isinstance(node.func.value.value, str):
            text = node.func.value.value.replace("{{", "\0").replace("}}", "\1")
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            parts, pos, auto = [], 0, 0
            for m in BRACE_SPEC.finditer(text):
                parts.append(text[pos:m.start()])
                field = m.group(1)
                if field == "":
                    arg = node.args[auto] if auto < len(node.args) else None
                    auto += 1
                elif field.isdigit():
                    arg = node.args[int(field)] if int(field) < len(node.args) else None
                else:
                    arg = kw.get(field)
                parts.append(self.placeholder(arg))
                pos = m.end()
            parts.append(text[pos:])
            parts = [p.replace("\0", "{").replace("\1", "}") if isinstance(p, str) else p
                     for p in parts]
            return merge_literals(parts), ".format"
        return [], ""

    def visit_For(self, node):
        # for key in ("A", "B"): / for key, v in (("A", 1), ("B", 2)):
        bound = {}
        elts = node.iter.elts if isinstance(node.iter, (ast.Tuple, ast.List)) else \
            self.literals.get(node.iter.id, []) if isinstance(node.iter, ast.Name) else []
        counter = isinstance(node.iter, ast.Call) and call_name(node.iter) in ("range", "enumerate")
        if counter and call_name(node.iter) == "range" and isinstance(node.target, ast.Name):
            bound[node.target.id] = INT
        if counter and call_name(node.iter) == "enumerate" and isinstance(node.target, ast.Tuple) \
                and node.target.elts and isinstance(node.target.elts[0], ast.Name):
            bound[node.target.elts[0].id] = INT
        if isinstance(node.target, ast.Name):
            vals = [e.value for e in elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if elts and len(vals) == len(elts):
                bound[node.target.id] = vals
        elif isinstance(node.target, ast.Tuple):
            for i, t in enumerate(node.target.elts):
                if not isinstance(t, ast.Name):
                    continue
                vals = [e.elts[i].value for e in elts
                        if isinstance(e, (ast.Tuple, ast.List)) and len(e.elts) > i
                        and isinstance(e.elts[i], ast.Constant) and isinstance(e.elts[i].value, str)]
                if elts and len(vals) == len(elts):
                    bound[t.id] = vals
        # for key in TABLE / for key, v in zip(TABLE, ...) / enumerate(TABLE):
        # the loop variable stands for each key of a module-level table.
        it, tgt = node.iter, node.target
        if isinstance(it, ast.Call) and call_name(it) == "enumerate" and it.args \
                and isinstance(tgt, ast.Tuple) and len(tgt.elts) == 2:
            it, tgt = it.args[0], tgt.elts[1]
        if isinstance(it, ast.Call) and call_name(it) == "zip" and isinstance(tgt, ast.Tuple):
            pairs = zip(it.args, tgt.elts)
        else:
            pairs = [(it, tgt)]
        for src, var in pairs:
            if isinstance(src, ast.Name) and src.id in self.tables and isinstance(var, ast.Name):
                bound[var.id] = self.tables[src.id]
                bound[var.id + "/table"] = src.id
        # the bindings hold in the body only
        self.visit(node.iter)
        self.loops.append(bound)
        for n in node.body:
            self.visit(n)
        self.loops.pop()
        for n in node.orelse:
            self.visit(n)

    def lookup_item(self, node):
        name = dotted(node)
        for scope in reversed(self.items):
            if name in scope:
                return scope[name]
        return None

    def visit_FunctionDef(self, node):
        self.items.append({})
        self.generic_visit(node)
        self.items.pop()
    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node):
        # x = get_item("KEY")  -> remember x (and self.x) for later .value writes;
        # b = BugBinding("KEY") -> remember b.item; y = x / y = b.item -> y too.
        ks, suffix = None, ""
        if isinstance(node.value, ast.Call):
            fn = call_name(node.value)
            idx = 0 if fn in READ_CALLS or fn in BINDINGS else self.getters.get(fn)
            if idx is not None and len(node.value.args) > idx:
                ks, _ = self.keys_of(node.value.args[idx])
                suffix = ".item" if fn in BINDINGS else ""
        elif isinstance(node.value, (ast.Name, ast.Attribute)):
            ks = self.lookup_item(node.value)
        if ks:
            for t in node.targets:
                n = dotted(t) if isinstance(t, (ast.Name, ast.Attribute)) else None
                if n and n.count(".") <= 1:
                    scope = self.items[0] if n.startswith("self.") else self.items[-1]
                    scope[n + suffix] = ks
        for t in node.targets:
            if isinstance(t, ast.Attribute) and t.attr == "value":
                self.item_write(node.lineno, self.lookup_item(t.value), "item.value =")
        self.generic_visit(node)

    def item_write(self, line, keys, how):
        """A write to an item: the keys the scan names, else the keys a
        `# writes:` comment on the line declares."""
        if keys:
            if line in self.declared:
                self.declared_used.setdefault(line, "named")
            for k in keys:
                self.refs.append((line, k, how))
        elif line in self.declared:
            self.declared_used[line] = "declared"
            for k in self.declared[line]:
                self.refs.append((line, k, how + " (# writes:)"))

    def visit_Call(self, node):
        fn = call_name(node)
        idx = self.wrappers.get(fn, 0)
        if (fn in WRITE_CALLS or fn in self.wrappers) and len(node.args) > idx:
            ks, how = self.keymap_keys(self.via[fn], node.args[idx]) if fn in self.via \
                else self.keys_of(node.args[idx])
            if ks:
                for k in ks:
                    self.item_write(node.lineno, [k], "%s(%s)" % (fn, how))
            else:
                self.item_write(node.lineno, [], "%s()" % fn)
        elif fn in ITEM_WRITES and isinstance(node.func, ast.Attribute):
            item = node.func.value
            # get_item(KEY).set(v): the item is fetched on the line it is written
            idx = (0 if call_name(item) in READ_CALLS else self.getters.get(call_name(item))) \
                if isinstance(item, ast.Call) else None
            if idx is not None and len(item.args) > idx:
                ks, how = self.keys_of(item.args[idx])
                self.item_write(node.lineno, ks, "%s(%s).%s()" % (call_name(item), how, fn))
            else:
                self.item_write(node.lineno, self.lookup_item(item), "item.%s()" % fn)
        self.generic_visit(node)


def merge_literals(parts):
    out = []
    for p in parts:
        if isinstance(p, str) and out and isinstance(out[-1], str):
            out[-1] += p
        elif p != "":
            out.append(p)
    return out


def find_wrappers(tree, getters=None, keymaps=None, via=None):
    """name -> positional index of the key argument, for module functions that
    hand a parameter to a write (`_setval(key, v)` -> db_write(key, v),
    `_set(key, v)` -> items[key].set(v), or `item = self._get(key)` from a
    getter, then `item.value = v` / `item.output_value()`), and for a name
    bound to a write (`w = self.parent.db_write`, BRF37).  A parameter may
    reach the write as an index into a key map (`db_get_item(self.keys[key])`,
    sdr_vor): `via`, when given, gets name -> the map.  Two passes, so a
    wrapper of a wrapper is found too."""
    getters = getters or {}
    keymaps = keymaps or {}
    via = {} if via is None else via
    wr = {}

    def param(node):
        """`key` -> ('key', None); `self.keys[key]` on a key map -> ('key', 'self.keys')."""
        if isinstance(node, ast.Name):
            return node.id, None
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Name) and \
                dotted(node.value) in keymaps:
            return node.slice.id, dotted(node.value)
        return None, None

    for _ in range(2):
        for fn in ast.walk(tree):
            if isinstance(fn, ast.Assign) and len(fn.targets) == 1 and \
                    isinstance(fn.targets[0], ast.Name) and isinstance(fn.value, (ast.Name, ast.Attribute)):
                name = fn.value.attr if isinstance(fn.value, ast.Attribute) else fn.value.id
                if name in WRITE_CALLS or name in wr:
                    wr.setdefault(fn.targets[0].id, wr.get(name, 0))
                    if name in via:
                        via.setdefault(fn.targets[0].id, via[name])
                continue
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            params = [a.arg for a in fn.args.args if a.arg not in ("self", "cls")]
            alias = {}   # item = db_get_item(key)  ->  item stands for key
            for n in ast.walk(fn):
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and \
                        isinstance(n.targets[0], ast.Name):
                    k = subscript_name(n.value) or getter_arg(n.value, getters)
                    if k in params:
                        alias[n.targets[0].id] = (k, None)
                    elif isinstance(n.value, ast.Call) and call_name(n.value) in READ_CALLS \
                            and n.value.args:
                        k, m = param(n.value.args[0])
                        if m and k in params:
                            alias[n.targets[0].id] = (k, m)
            for n in ast.walk(fn):
                key, m = None, None
                if isinstance(n, ast.Call):
                    name = call_name(n)
                    idx = wr.get(name, 0) if (name in WRITE_CALLS or name in wr) else None
                    if idx is not None and len(n.args) > idx:
                        key, m = param(n.args[idx])
                    if name in ITEM_WRITES and isinstance(n.func, ast.Attribute):
                        v = n.func.value
                        key, m = (subscript_name(v), None) if subscript_name(v) else \
                            alias.get(v.id, (None, None)) if isinstance(v, ast.Name) else \
                            param(v.args[0]) if isinstance(v, ast.Call) and \
                            call_name(v) in READ_CALLS and v.args else (None, None)
                elif isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Attribute) and t.attr == "value" and key is None:
                            v = t.value
                            key, m = (subscript_name(v), None) if subscript_name(v) else \
                                alias.get(v.id, (None, None)) if isinstance(v, ast.Name) else (None, None)
                if key in params and fn.name not in WRITE_CALLS:
                    wr[fn.name] = params.index(key)
                    if m:
                        via[fn.name] = m
    return wr


def module_keymaps(tree):
    """NAME -> {"word": expr}, for dicts from a literal word to a key name,
    bound anywhere in the module (`self.keys = {"supp": f"NAV{n}SUPP"}`,
    sdr_vor), so `self.keys["supp"]` resolves as the f-string would (BRF37).
    The name is dotted (`self.keys`), as the code indexes it."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and node.value.keys and \
                all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in node.value.keys):
            for t in node.targets:
                name = dotted(t)
                if name:
                    out.setdefault(name, {}).update(
                        (k.value, v) for k, v in zip(node.value.keys, node.value.values))
    return out


def getter_arg(node, getters):
    """`self._get(key)` -> 'key', for a getter's key argument that is a bare name."""
    if isinstance(node, ast.Call) and call_name(node) in getters:
        idx = getters[call_name(node)]
        if len(node.args) > idx and isinstance(node.args[idx], ast.Name):
            return node.args[idx].id
    return None


def find_name_builders(tree):
    """name -> (params, expr), for functions whose whole body returns a key
    name built from their parameters (`_slot_key(n, name)`: `return
    f"FPL{n}{name}"`), so `_set(_slot_key(i, name), v)` resolves as the
    f-string would at the call."""
    out = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = [n for n in fn.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
        if len(body) != 1 or not isinstance(body[0], ast.Return):
            continue
        v = body[0].value
        built = isinstance(v, ast.JoinedStr) or \
            (isinstance(v, ast.BinOp) and isinstance(v.op, ast.Mod) and isinstance(v.left, ast.Constant)
             and isinstance(v.left.value, str)) or \
            (isinstance(v, ast.Call) and call_name(v) == "format" and isinstance(v.func, ast.Attribute)
             and isinstance(v.func.value, ast.Constant) and isinstance(v.func.value.value, str))
        if built:
            out[fn.name] = ([a.arg for a in fn.args.args if a.arg not in ("self", "cls")], v)
    return out


def module_literals(tree):
    """NAME -> rows, for module-level tuples and lists written out in the
    source (`SLOT_FIELDS = (("ID", "str", ""), ...)`), so `for name, _, _ in
    SLOT_FIELDS` binds name to the first column."""
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Tuple, ast.List)):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = node.value.elts
    return out


def writes_comments(text):
    """line -> (comment line, keys) for each `# writes:` comment: on the line
    of the code it follows, or alone on the line above the next code line."""
    out, pending = {}, []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                m = WRITES_COMMENT.match(tok.string)
                if m:
                    keys = [k for k in re.split(r"[,\s]+", m.group(1).strip()) if k]
                    if tok.line[:tok.start[1]].strip():
                        out[tok.start[0]] = (tok.start[0], keys)
                    else:
                        pending.append((tok.start[0], keys))
            elif pending and tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                                              tokenize.DEDENT, tokenize.COMMENT):
                line, keys = pending[-1][0], [k for _, ks in pending for k in ks]
                out[tok.start[0]] = (line, keys)
                pending = []
    except (tokenize.TokenError, IndentationError):
        pass
    for line, keys in pending:
        out[-line] = (line, keys)     # a comment with no code after it: on no write
    return out


def check_writes_comments(rel, comments, used, catalog):
    for line, (cline, keys) in sorted(comments.items(), key=lambda kv: kv[1][0]):
        where = "%s:%d: `# writes: %s`" % (rel, cline, ", ".join(keys))
        bad = [k for k in keys if k not in catalog]
        if not keys or bad:
            raise ScanError("%s: %s is not a key in the database" % (where, ", ".join(bad) or "(none)"))
        if used.get(line) == "named":
            raise ScanError("%s: the scan already names the key this line writes; remove the "
                            "comment" % where)
        if used.get(line) != "declared":
            raise ScanError("%s: the comment is on no write; put it on the line that writes the "
                            "item (`.output_value()`, `.value =`, `.set()`), or remove it" % where)


def find_getters(tree):
    """name -> positional index of the key argument, for functions that
    return the item for a key parameter (`_item(key)`: `item =
    self.lookup(key) ... return item`), so `x = self._item(KEY)` binds x the
    way `x = get_item(KEY)` does."""
    out = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = [a.arg for a in fn.args.args if a.arg not in ("self", "cls")]
        alias = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and \
                    isinstance(n.targets[0], ast.Name):
                k = item_of_param(n.value)
                if k in params:
                    alias[n.targets[0].id] = k
        for n in ast.walk(fn):
            if isinstance(n, ast.Return) and n.value is not None:
                v = n.value
                k = alias.get(v.id) if isinstance(v, ast.Name) else item_of_param(v)
                if k in params:
                    out[fn.name] = params.index(k)
    return out


def item_of_param(node):
    """`f(key)` (any call) or `items[key]` / `items.get(key)` -> 'key'."""
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Name):
        return node.slice.id
    if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Name):
        return node.args[0].id
    return None


def module_tables(tree, catalog):
    """NAME -> keys, for module-level lists of keys: literals, a
    comprehension over `"CASMSG{}".format(n)` or `f"CASMSG{n}"`, and `+` or
    `list()` of tables already found."""
    tables = {}

    def keys(node):
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            ks = [e.value for e in node.elts
                  if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if ks and len(ks) == len(node.elts) and all(k in catalog for k in ks):
                return ks
            return None
        if isinstance(node, ast.ListComp):
            e = node.elt
            if isinstance(e, ast.Call) and call_name(e) == "format" and \
                    isinstance(e.func, ast.Attribute) and isinstance(e.func.value, ast.Constant) \
                    and isinstance(e.func.value.value, str) and e.func.value.value.count("{}") == 1:
                pre, suf = e.func.value.value.split("{}")
            elif isinstance(e, ast.JoinedStr) and e.values and isinstance(e.values[0], ast.Constant):
                pre = e.values[0].value
                suf = e.values[-1].value if len(e.values) > 1 and \
                    isinstance(e.values[-1], ast.Constant) else ""
            else:
                return None
            return key_pattern_match(pre, suf, catalog) if pre else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            a, b = keys(node.left), keys(node.right)
            return a + b if a is not None and b is not None else None
        if isinstance(node, ast.Call) and call_name(node) in ("list", "tuple") and \
                len(node.args) == 1:
            return keys(node.args[0])
        if isinstance(node, ast.Name):
            return tables.get(node.id)
        return None

    for node in tree.body:
        if isinstance(node, ast.Assign):
            ks = keys(node.value)
            if ks:
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        tables[t.id] = ks
    return tables


def subscript_name(node):
    """items[key] or get_item(key) -> 'key' when the index is a bare name."""
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Name):
        return node.slice.id
    if isinstance(node, ast.Call) and call_name(node) in READ_CALLS and node.args \
            and isinstance(node.args[0], ast.Name):
        return node.args[0].id
    return None


def dotted(node):
    """`a` or `a.b.c` for a name or a chain of attributes on one, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([node.id] + parts[::-1])


def call_name(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


def module_consts(tree, catalog):
    consts = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str) and node.value.value in catalog:
            for t in node.targets:
                if isinstance(t, ast.Name):
                    consts[t.id] = node.value.value
                elif isinstance(t, ast.Attribute):
                    consts[t.attr] = node.value.value
    return consts


# ---- yaml writes -----------------------------------------------------------
def yaml_writes(path, catalog, rel):
    """Scalars equal to a key under a write path: a canfix map's `inputs`
    (bus -> database), elsewhere an `output`/`outputs`."""
    if "/config/database" in "/" + rel:
        return []
    try:
        root = yaml.compose(read(path))
    except Exception:
        return []
    out = []
    if "/config/avionicsduino/" in "/" + rel:
        return avionicsduino_writes(root, catalog)
    canfix = "canfix" in rel
    base = path[:-len(rel)] if path.endswith(rel) else ROOT

    def rec(node, trail):
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                rec(v, trail + [str(getattr(k, "value", ""))])
        elif isinstance(node, yaml.SequenceNode):
            for v in node.value:
                rec(v, trail)
        elif isinstance(node, yaml.ScalarNode):
            keys = [node.value] if node.value in catalog else \
                templated_keys(node.value, catalog) if canfix and trail[-1:] == ["fixid"] else []
            t = "/".join(trail).lower()
            if (canfix and "inputs" in t) or \
                    (not canfix and re.search(r"(^|/)outputs?(/|$)", t)):
                for key in keys:
                    out.append((node.start_mark.line + 1, key, "yaml:" + "/".join(trail[-3:])))
        # A compute group select writes each key its `group` maps (SRC5a),
        # a row named with a database variable each of its keys (TFCNET4).
        if isinstance(node, yaml.MappingNode) and trail[-1:] == ["group"] and "compute" in rel:
            for k, _v in node.value:
                for key in expand_variables(base, k.value):
                    if key in catalog:
                        out.append((k.start_mark.line + 1, key,
                                    "yaml:" + "/".join(trail[-2:] + [k.value])))
        # An annunciate item's flag_key: the item writes that bool key, one
        # per key a database variable stands for (FUELMM3, AER-8928).
        if isinstance(node, yaml.ScalarNode) and trail[-1:] == ["flag_key"] \
                and "annunciate" in rel:
            for key in expand_variables(base, node.value):
                if key in catalog:
                    out.append((node.start_mark.line + 1, key,
                                "yaml:" + "/".join(trail[-2:])))
    if root is not None:
        rec(root, [])
    return out


def avionicsduino_writes(root, catalog):
    """An AvionicsDuino mapfile's `inputs` (bus -> database, AVDPOS1): a row's
    `fixid` is a write of that key, and its `position` a write of that group
    key in each position slot, since the connection's `position_slot` picks
    the slot (fixgw.plugins.avionicsduino.mapping)."""
    out = []
    top = root.value if isinstance(root, yaml.MappingNode) else []
    for k, v in top:
        if k.value != "inputs" or not isinstance(v, yaml.SequenceNode):
            continue
        for row in v.value:
            if not isinstance(row, yaml.MappingNode):
                continue
            for rk, rv in row.value:
                if not isinstance(rv, yaml.ScalarNode):
                    continue
                if rk.value == "fixid":
                    keys = [rv.value]
                elif rk.value == "position" and rv.value in POSITION_GROUP:
                    keys = [slot_key(n, rv.value) for n in range(1, POSITION_SLOTS + 1)]
                else:
                    continue
                for key in keys:
                    if key in catalog:
                        out.append((rv.start_mark.line + 1, key, "yaml:inputs/" + rk.value))
    return out


# ---- key tables (SRC4) -----------------------------------------------------
# Some writers take their keys from a table and write in a loop
# (`for key in ...: db_write(key, v)`), so no write call names a key.  The
# scan reads the table instead: a module constant that declares the outputs,
# the X-Plane connection's `recv` rows and `datarefs` map, and the FlightGear
# protocol file's <output> chunk names.
OUTPUT_TABLES = {"SOURCE_KEYS", "ENGINE_KEYS", "OUTPUT_GROUPS"}


def table_writes(tree, catalog):
    """(line, key, how) for each key named in a module-level OUTPUT_TABLES
    constant."""
    out = []
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        names = [t.id for t in node.targets if isinstance(t, ast.Name) and t.id in OUTPUT_TABLES]
        for name in names:
            for n in ast.walk(node.value):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in catalog:
                    out.append((n.lineno, n.value, "table %s" % name))
    return out


# A writer that streams rows another module builds.  demo flies the
# fixgw.sim generator's rows through `live.stream(..., self._write)`, all but
# the REF* keys (`route_rows`), so the keys a row is given in these files
# are demo's writes: the route block (`fplroute.route_block_writes`) and
# FPLCMD (generator.py).  The sensors go through demo's SOURCE_KEYS table.
ROW_STREAMS = {"demo": ("src/fixgw/sim/generator.py", "src/fixgw/sim/fplroute.py")}
ROW_NAMES = {"row", "writes"}
ROW_SKIP = "REF"


class RowVisitor(KeyVisitor):
    """The keys a row is given: `row[KEY] = v`, and the `(KEY, v)` pairs
    put on a `writes` list."""

    def visit_Assign(self, node):
        for t in node.targets:
            if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in ROW_NAMES:
                self.add(node.lineno, t.slice, "row[]")
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if isinstance(node.target, ast.Name) and node.target.id in ROW_NAMES:
            self.pairs(node.value, "+=")
        self.generic_visit(node)

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in ("append", "extend") and \
                isinstance(f.value, ast.Name) and f.value.id in ROW_NAMES and node.args:
            if f.attr == "append":
                self.pairs(ast.List(elts=[node.args[0]]), "append")
            else:
                self.pairs(node.args[0], "extend")
        self.generic_visit(node)

    def pairs(self, seq, how):
        for e in getattr(seq, "elts", []):
            if isinstance(e, ast.Tuple) and len(e.elts) == 2:
                self.add(e.lineno, e.elts[0], how)

    def add(self, line, node, how):
        ks, what = self.keys_of(node)
        for k in ks:
            if not k.startswith(ROW_SKIP):
                self.refs.append((line, k, "row stream %s(%s)" % (how, what)))


def row_stream_writes(root, catalog):
    """(module, rel, line, key, how) for each ROW_STREAMS row key."""
    out = []
    for mod, files in sorted(ROW_STREAMS.items()):
        for rel in files:
            path = os.path.join(root, rel)
            if not os.path.exists(path):
                continue
            tree = ast.parse(read(path))
            v = RowVisitor(catalog, module_consts(tree, catalog))
            v.visit(tree)
            for line, key, how in v.refs:
                for k in slotted(mod, key):
                    out.append((mod, rel, line, k, how))
    return out


# The modules that take the generator's sensor set (canonical names, in
# SOURCE_KEYS and the row stream) and write its position to their configured
# position slot (SRC5a), never the canonical key.
SLOTTED_TABLES = {"demo"}


def slotted(mod, key):
    """The keys a SLOTTED_TABLES module's write of ``key`` lands on."""
    if mod in SLOTTED_TABLES and key in POSITION_GROUP:
        return [slot_key(n, key) for n in range(1, POSITION_SLOTS + 1)]
    return [key]


def claim_writes(tree, catalog):
    """(line, key, how) for every key of the traffic source slots, at each
    call of the traffic claim (TRAFFIC_CLAIM's open_slot or claim) in the
    module: the claimant writes the slot its config names, the whole block,
    through TrafficWriter (TRAFFIC_WRITERS)."""
    mods, funcs = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                if "%s.%s" % (node.module, a.name) == TRAFFIC_CLAIM:
                    mods.add(a.asname or a.name)
                elif node.module == TRAFFIC_CLAIM and a.name in TRAFFIC_CLAIM_CALLS:
                    funcs.add(a.asname or a.name)
        elif isinstance(node, ast.Import):
            mods |= {a.asname for a in node.names if a.name == TRAFFIC_CLAIM and a.asname}
    if not mods and not funcs:
        return []
    keys = sorted(k for k in catalog if any(rx.match(k) for rx in TRAFFIC_KEYS))
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if (isinstance(f, ast.Attribute) and f.attr in TRAFFIC_CLAIM_CALLS
                and isinstance(f.value, ast.Name) and f.value.id in mods) or (
                isinstance(f, ast.Name) and f.id in funcs):
            out += [(node.lineno, k, "takes a traffic slot") for k in keys]
    return out


# A function that writes back a commit another client made.  After a gateway
# restart the flight plan engine republishes the route block the editor last
# committed, unchanged and with the same FPLSEQ, and ignores its own FPLSEQ
# while it does so: "mirroring state_persist restoring NAVSRC"
# (doc/flightplan_keys.md).  Its route-block writes are a relay, like
# state_persist's; any other key it writes (FPLLDSEQ) stays the module's own.
ROUTE_BLOCK = re.compile(r"FPL(?:\d+(?:ID|LAT|LON|TYPE|PT|CRS|DST|ALT|SPD|SGI|FLAGS|CTRLAT"
                         r"|CTRLON|TURN|CRSVAR)|S\d+(?:KIND|ID|ENT|EXT|FIRST|LAST|PID|TRN|RWY)"
                         r"|COUNT|NAME|SEGCNT|APRTYPE|DBCYC|SEQ)")
RELAY_SITES = {("src/fixgw/plugins/flightplan/__init__.py", "_republish_route"): ROUTE_BLOCK}


def relay_spans(tree, rel):
    """(first line, last line, key pattern) of each RELAY_SITES function in a file."""
    names = {fn: rx for (r, fn), rx in RELAY_SITES.items() if r == rel}
    return [(n.lineno, n.end_lineno, names[n.name]) for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]


def xplane_map_writes(path, catalog):
    """The X-Plane connection's sim-to-FIX maps: the keys in each `recv`
    row, and the keys of `datarefs` (`dataref_writes` goes the other way)."""
    try:
        root = yaml.compose(read(path))
    except Exception:
        return []
    out = []

    def rec(node):
        if not isinstance(node, yaml.MappingNode):
            return
        for k, v in node.value:
            if k.value == "recv" and isinstance(v, yaml.MappingNode):
                for _idx, row in v.value:
                    for s in getattr(row, "value", []):
                        if isinstance(s, yaml.ScalarNode) and s.value in catalog:
                            out.append((s.start_mark.line + 1, s.value, "yaml:recv"))
            elif k.value == "datarefs" and isinstance(v, yaml.MappingNode):
                for key, _ref in v.value:
                    if key.value in catalog:
                        out.append((key.start_mark.line + 1, key.value, "yaml:datarefs"))
            else:
                rec(v)
    if root is not None:
        rec(root)
    return out


FG_OUTPUT_NAME = re.compile(r"<name>\s*([A-Za-z0-9_]+)\s*:")


def fgfs_protocol_writes(path, catalog):
    """A FlightGear generic protocol file: each <output> chunk's <name> is
    "FIX_KEY: description", and FlightGear's output is the plugin's input."""
    text = read(path)
    out = []
    for block in re.finditer(r"<output>(.*?)</output>", text, re.S):
        base = text.count("\n", 0, block.start(1)) + 1
        for m in FG_OUTPUT_NAME.finditer(block.group(1)):
            if m.group(1) in catalog:
                out.append((base + block.group(1).count("\n", 0, m.start()), m.group(1), "xml:output"))
    return out


def templated_keys(name, catalog):
    """The keys a canfix input names with a database variable (`index: c`,
    `fixid: CHT1c`): each lower-case letter stands for an instance number."""
    if not re.fullmatch(r"[A-Z][A-Z0-9]*[a-z][A-Za-z0-9]*", name):
        return []
    rx = re.compile("^" + re.sub(r"[a-z]", "[0-9]{1,3}", name) + "$")
    return sorted(k for k in catalog if rx.match(k))


# ---- reads (PROV1, AER-7016) -----------------------------------------------
# The reader half of the register: which keys a module reads, so a declared
# reader can be held to its code.  The literal forms the write scan already
# parses, through the read calls (READ_CALLS) and a module's own functions
# that hand a parameter on to one: gdl90_out's `valid(key)`, `written(key)`
# and `accuracy_ft(key)` sit on `get_item` three deep.  A read under a
# computed name (`self.geo_key`, `"TFC%d" % n + "TGT"`) is not seen.
class ReadVisitor(KeyVisitor):
    """The keys a module reads: a read call, or a read wrapper, on a key."""

    def __init__(self, catalog, consts, readers, tables=None, builders=None, literals=None):
        super().__init__(catalog, consts, tables=tables, builders=builders, literals=literals)
        self.readers = readers        # function name -> positional index of the key

    def visit_Assign(self, node):
        self.generic_visit(node)      # bindings are the write scan's business

    def visit_Call(self, node):
        fn = call_name(node)
        idx = self.readers.get(fn, 0 if fn in READ_CALLS else None)
        if idx is not None and len(node.args) > idx:
            ks, how = self.keys_of(node.args[idx])
            for k in ks:
                self.refs.append((node.lineno, k, "%s(%s)" % (fn, how)))
        self.generic_visit(node)


def find_read_wrappers(tree, inherited=None):
    """name -> positional index of the key argument, for functions that hand
    a parameter on to a read call or to another such function, and for a
    name bound to one (`v = self.r.valid`).  Repeated until nothing new is
    found, so a wrapper of a wrapper of a wrapper is seen.  `inherited` are
    the wrappers of a base class the module subclasses (`Adapter._read`)."""
    wr = dict(inherited or {})
    while True:
        before = dict(wr)
        for fn in ast.walk(tree):
            if isinstance(fn, ast.Assign) and len(fn.targets) == 1 and \
                    isinstance(fn.targets[0], ast.Name) and isinstance(fn.value, (ast.Name, ast.Attribute)):
                name = fn.value.attr if isinstance(fn.value, ast.Attribute) else fn.value.id
                if name in wr:
                    wr.setdefault(fn.targets[0].id, wr[name])
                continue
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name in READ_CALLS:
                continue
            params = [a.arg for a in fn.args.args if a.arg not in ("self", "cls")]
            for n in ast.walk(fn):
                if not isinstance(n, ast.Call):
                    continue
                name = call_name(n)
                idx = wr.get(name, 0 if name in READ_CALLS else None)
                if idx is not None and len(n.args) > idx and isinstance(n.args[idx], ast.Name) \
                        and n.args[idx].id in params:
                    wr.setdefault(fn.name, params.index(n.args[idx].id))
        if wr == before:
            return wr


# Shipped YAML a module reads keys from: path prefix -> (module, the trail a
# read sits under).  A compute function's `inputs` (and magvar's
# `altitude`, BRF49, and the keys of wind_triangle's `gate`, WIND2), a canfix map's
# `outputs` (database to bus), X-Plane's `send` rows and `dataref_writes`
# (FIX to the sim), the tessera page's `show`, a lamp's `press: {from:}`
# (AUD2, TESS9), and a key's `annunciate: {from:}` and `ring` (XPDR2), and
# gdl90_out's geo altitude.
READ_YAML = (
    ("src/fixgw/config/connections/compute.yaml", "compute", r"(^|/)(inputs|altitude|gate|group/[A-Z][A-Z0-9_]*)$"),
    ("src/fixgw/config/connections/xplane.yaml", "xplane", r"(^|/)(send|dataref_writes)(/|$)"),
    ("src/fixgw/config/canfix/", "canfix", r"(^|/)outputs(/|$)"),
    ("src/fixgw/config/tessera/", "tessera", r"(^|/)(show|press/from|annunciate/from|ring)$"),
    ("src/fixgw/config/connections/gdl90_out.yaml", "gdl90_out", r"(^|/)geo_altitude_key$"),
)


# The READ_YAML trails whose mapping keys, not their scalars, are the reads.
MAPPING_READS = ("send", "dataref_writes", "gate")


def yaml_reads(path, catalog, rule):
    """(line, key, how) for each key a READ_YAML file names under its trail:
    a scalar, or a mapping key (`dataref_writes: {NAVSRC: ...}`, `gate:
    {ROLL: {max: 10.0}}`)."""
    try:
        root = yaml.compose(read(path))
    except Exception:
        return []
    out, rx = [], re.compile(rule)

    def keys(name):
        return [name] if name in catalog else templated_keys(name, catalog)

    def rec(node, trail):
        t = "/".join(trail)
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                name = str(getattr(k, "value", ""))
                if rx.search(t) and t.split("/")[-1] in MAPPING_READS:
                    for key in keys(name):
                        out.append((k.start_mark.line + 1, key, "yaml:" + "/".join(trail[-2:] + [name])))
                rec(v, trail + [name])
        elif isinstance(node, yaml.SequenceNode):
            for v in node.value:
                rec(v, trail)
        elif isinstance(node, yaml.ScalarNode) and rx.search(t):
            for key in keys(node.value):
                out.append((node.start_mark.line + 1, key, "yaml:" + "/".join(trail[-3:])))
    if root is not None:
        rec(root, [])
    return out


def base_classes(root, tree, catalog, cache):
    """(refs, wrappers) a module takes from the fix-gateway classes it
    subclasses: `from fixgw.autopilot import Adapter`, `class
    Autopilot(Adapter)`.  A read in the base class is made for each module
    that subclasses it, so it is that module's read (PROV4 moved the
    autopilot adapters' APCMD reads and `_read` into
    fixgw/autopilot.py)."""
    imported = {}
    for n in tree.body:
        if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("fixgw"):
            for a in n.names:
                imported[a.asname or a.name] = (n.module, a.name)
    refs, wrappers = [], {}
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        for b in cls.bases:
            if not (isinstance(b, ast.Name) and b.id in imported):
                continue
            module, name = imported[b.id]
            base = os.path.join(root, "src", *module.split("."))
            path = base + ".py" if os.path.exists(base + ".py") else os.path.join(base, "__init__.py")
            if not os.path.exists(path):
                continue
            if path not in cache:
                cache[path] = ast.parse(read(path))
            btree = cache[path]
            for c in btree.body:
                if isinstance(c, ast.ClassDef) and c.name == name:
                    wr = find_read_wrappers(c)
                    v = ReadVisitor(catalog, module_consts(btree, catalog), wr,
                                    module_tables(btree, catalog))
                    v.visit(c)
                    rel = os.path.relpath(path, root).replace(os.sep, "/")
                    refs += [(rel, line, k, "%s (%s.%s)" % (how, module, name))
                             for line, k, how in v.refs]
                    wrappers.update(wr)
    return refs, wrappers


def scan_reads(root, catalog):
    """Proven reads in fix-gateway: dicts of key, module, file, line, how."""
    reads = []
    cache = {}
    for path in walk(os.path.join(root, "src"), {".py", ".yaml", ".yml"}):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        if path.endswith(".py"):
            mod = module_of("fix-gateway", rel)
            if category("fix-gateway", mod, rel) == "tool":
                continue
            try:
                tree = ast.parse(read(path))
            except SyntaxError:
                continue
            inherited, base_wr = base_classes(root, tree, catalog, cache)
            v = ReadVisitor(catalog, module_consts(tree, catalog), find_read_wrappers(tree, base_wr),
                            module_tables(tree, catalog), find_name_builders(tree), module_literals(tree))
            v.visit(tree)
            found = v.refs
            for brel, line, key, how in inherited:
                reads.append(dict(key=key, module=mod, file=brel, line=line, how=how))
        else:
            rules = [(m, rx) for prefix, m, rx in READ_YAML if rel.startswith(prefix)]
            if not rules:
                continue
            mod, rx = rules[0]
            found = yaml_reads(path, catalog, rx)
        for line, key, how in found:
            reads.append(dict(key=key, module=mod, file=rel, line=line, how=how))
    return reads


# ---- scan ------------------------------------------------------------------
def scan_writes(root, catalog, repo="fix-gateway"):
    """Proven writes: dicts of key, module, category, file, line, how.
    Tool files are left out: they write to a bench, not to an aircraft."""
    writes = []
    for path in walk(root, {".py", ".yaml", ".yml", ".xml"}):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        mod = module_of(repo, rel)
        cat = category(repo, mod, rel)
        if cat == "tool":
            continue
        spans = []
        if path.endswith(".py"):
            text = read(path)
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            getters = find_getters(tree)
            comments = writes_comments(text) if "writes:" in text else {}
            keymaps, via = module_keymaps(tree), {}
            v = KeyVisitor(catalog, module_consts(tree, catalog), find_wrappers(tree, getters, keymaps, via),
                           module_tables(tree, catalog), getters, find_name_builders(tree),
                           module_literals(tree), {ln: ks for ln, (_, ks) in comments.items()},
                           keymaps, via)
            v.visit(tree)
            check_writes_comments(rel, comments, v.declared_used, catalog)
            found = v.refs + (table_writes(tree, catalog) + claim_writes(tree, catalog)
                              if repo == "fix-gateway" else [])
            found = [(line, k, how) for line, key, how in found for k in slotted(mod, key)]
            spans = relay_spans(tree, rel) if repo == "fix-gateway" else []
        elif repo != "fix-gateway":
            continue
        elif path.endswith(".xml"):
            if mod != "fgfs":
                continue
            found = fgfs_protocol_writes(path, catalog)
        else:
            found = yaml_writes(path, catalog, rel)
            if mod == "xplane":
                found += xplane_map_writes(path, catalog)
        for line, key, how in found:
            relay = any(a <= line <= b and rx.fullmatch(key) for a, b, rx in spans)
            writes.append(dict(key=key, module=mod, category="relay" if relay else cat,
                               file=rel, line=line, how=how))
    if repo == "fix-gateway":
        for mod, rel, line, key, how in row_stream_writes(root, catalog):
            writes.append(dict(key=key, module=mod, category=category(repo, mod),
                               file=rel, line=line, how=how))
    return writes


def expand_variables(root, key):
    """``key`` with each lowercase database variable expanded by the shipped
    variables.yaml counts, as fixgw.database.expand_entry does: TFCkTGT is
    TFC1TGT .. TFC32TGT."""
    counts = (load_yaml(root, VARIABLES).get("variables") or {})
    for i, ch in enumerate(key):
        if ch.islower():
            if ch not in counts:
                return [key]
            return [k for n in range(1, int(counts[ch]) + 1)
                    for k in expand_variables(root, key.replace(ch, str(n)))]
    return [key]


VARIABLES = os.path.join("src", "fixgw", "config", "database", "variables.yaml")


def scan_selectors(root):
    """key -> selector, for each compute `select` in the shipped compute config:
    inputs[0] is the selector key, the rest are the sources."""
    path = os.path.join(root, COMPUTE_CONFIG)
    if not os.path.exists(path):
        return {}
    cfg = (yaml.safe_load(read(path)) or {}).get("compute") or {}
    out = {}
    for f in (cfg.get("functions") or []):
        if f.get("function") != "select" or not f.get("output"):
            continue
        ins = f.get("inputs") or []
        if isinstance(f.get("group"), dict):
            # The group select (SRC5a): each canonical key is its own slot
            # list's selector, and the output reports the slot in use.  A row
            # named with a database variable is one row per index, as compute
            # expands it (TFCNET4: TFCkTGT is TFC1TGT .. TFC32TGT).
            for key, sources in f["group"].items():
                names = expand_variables(root, key)
                lists = [expand_variables(root, s) for s in sources]
                for i, name in enumerate(names):
                    out[name] = {"module": "compute", "by": ins[0] if ins else None,
                                 "sources": [each[i] for each in lists if i < len(each)]}
            continue
        out[f["output"]] = {"module": "compute", "by": ins[0] if ins else None,
                            "sources": list(ins[1:])}
    return out


def writers_by_key(writes):
    """key -> field -> sorted module list."""
    by = defaultdict(lambda: defaultdict(set))
    for w in writes:
        by[w["key"]][FIELD_OF[w["category"]]].add(w["module"])
    return {k: {f: sorted(m) for f, m in v.items()} for k, v in by.items()}


def live_writers(entry):
    return set(entry.get("writers") or []) | set(entry.get("pyefis") or [])


def counted_writers(entry):
    """The live writers as roadmap 9.1 counts them: every pyEfis module of a
    key is the panel, one writer."""
    return set(entry.get("writers") or []) | ({PANEL} if entry.get("pyefis") else set())


def echo_of(entry, m):
    echo = entry.get("echo")
    if not isinstance(echo, dict) or not isinstance(echo.get(m), str):
        return None
    return parse_cell(echo[m])[0][0]


def settled_setting(key, entry):
    """A pilot setting whose every external writer follows the panel: the
    panel and those writers are allowed together."""
    return (key in SETTING_KEYS and entry.get("kind") == "setting"
            and all(echo_of(entry, m) in ECHO_FOLLOWS for m in entry.get("writers") or []))


def granted_command(key, entry):
    """A command channel whose every live writer is granted: the writers
    are allowed together, and `seq` arbitrates them."""
    return (key in COMMAND_KEYS and entry.get("kind") == "command"
            and counted_writers(entry) <= set(COMMAND_KEYS[key]))


def claim_of(key):
    """(claim, granted writers) for a key a claim holds, or None."""
    if key in CLAIMED_KEYS:
        return "autopilot", CLAIMED_KEYS[key]
    return None


def granted_claim(key, entry):
    """A claimed key whose every live writer is granted: one of them holds
    the key per process or installation (CLAIMS)."""
    claim = claim_of(key)
    return (claim is not None and entry.get("kind") == "claimed"
            and counted_writers(entry) <= set(claim[1]))


def granted_slot(key, entry):
    """A position or traffic slot key whose every live writer is granted: the
    config puts one of them on the slot per process (slot_grant)."""
    grant = slot_grant(key)
    return (grant is not None and entry.get("kind") == "slot"
            and counted_writers(entry) <= set(grant[2]))


def multi_writer(key, entry):
    return (len(counted_writers(entry)) > 1 and not settled_setting(key, entry)
            and not granted_command(key, entry) and not granted_claim(key, entry)
            and not granted_slot(key, entry))


def fix_for(key):
    """What to do about a key counted as multi-written."""
    grant = slot_grant(key)
    if grant is not None:
        what, how, writers, const = grant
        return ("it is %s, written by the one source the config puts on the slot (%s); "
                "mark it `kind: slot` in writers.yaml.  %s grants only %s, and another "
                "source needs its own ruling" % (what, how, const, ", ".join(writers)))
    claim = claim_of(key)
    if claim is not None:
        what, per, holder, const = CLAIMS[claim[0]]
        return ("it is %s, held by one source per %s (%s); mark it `kind: claimed` in "
                "writers.yaml.  %s grants only %s, and another writer needs its own ruling"
                % (what, per, holder, const, ", ".join(claim[1])))
    if key in COMMAND_KEYS:
        return ("it is a command channel (roadmap 9.1(c)); mark it `kind: command` in "
                "writers.yaml.  COMMAND_KEYS grants it only %s, and another writer needs "
                "its own ruling" % ", ".join(COMMAND_KEYS[key]))
    return FIX_SELECTOR.format(key=key)


# ---- records ---------------------------------------------------------------
def load_yaml(root, rel):
    p = os.path.join(root, rel)
    if not os.path.exists(p):
        return {}
    return yaml.safe_load(read(p)) or {}


def build_register(catalog, writes, selectors, old, pyefis_writes=None):
    """The register from a scan.  Datum and `no_writer` entries are kept from
    `old`; the pyEfis writers are `old`'s, plus any `pyefis_writes` adds.
    They are never dropped here: a pyEfis scan may miss a write the register
    declares by hand, and ARCHG2 reports a stale one from pyEfis's side."""
    found = writers_by_key(writes)
    pyefis = {k: {"pyefis": set(v["pyefis"])} for k, v in old.items() if v.get("pyefis")}
    for k, v in (writers_by_key(pyefis_writes) if pyefis_writes is not None else {}).items():
        if v.get("pyefis"):
            pyefis.setdefault(k, {"pyefis": set()})["pyefis"] |= set(v["pyefis"])
    pyefis = {k: {"pyefis": sorted(v["pyefis"])} for k, v in pyefis.items()}
    reg = {}
    unwritten = {k for k, v in old.items() if (v or {}).get("no_writer")}
    read = {k for k, v in old.items() if (v or {}).get("readers")}
    for key in sorted(set(found) | set(pyefis) | unwritten | read):
        if key not in catalog:
            continue
        e = {"units": catalog[key].get("units") or ""}
        if (old.get(key) or {}).get("kind") is not None:
            e["kind"] = old[key]["kind"]
        if (old.get(key) or {}).get("datum") and numeric(key, catalog):
            e["datum"] = old[key]["datum"]
        elif needs_datum(key, catalog):
            e["datum"] = "unrecorded"
        for col in COLUMNS[1:]:
            if (old.get(key) or {}).get(col) is not None:
                e[col] = old[key][col]
        for field in REGISTER_LISTS:
            mods = (pyefis.get(key, {}) if field == "pyefis" else found.get(key, {})).get(field)
            if mods:
                e[field] = mods
        if key in selectors:
            e["selector"] = selectors[key]
        if key in unwritten and not any(e.get(f) for f in REGISTER_LISTS):
            e["no_writer"] = old[key]["no_writer"]
        for col in READER_COLUMNS + ("handoff",):
            if (old.get(key) or {}).get(col) is not None:
                e[col] = old[key][col]
        reg[key] = e
    return reg


def needs_datum(key, catalog):
    """Altitude and position keys carry a datum."""
    k = catalog.get(key, {})
    return k.get("type") == "float" and bool(DATUM_KEY.search(k.get("description") or ""))


def numeric(key, catalog):
    """A datum describes a number: a text or flag key never has one (an
    altitude constraint string, a path terminator)."""
    return catalog.get(key, {}).get("type") in ("float", "int")


def parse_cell(cell):
    """'msl: NMEA GGA altitude' -> (['msl'], 'NMEA GGA altitude')."""
    head, _, note = str(cell).partition(": ")
    return [t.strip() for t in head.split(",")], note


def declared_writers(e):
    """Every module the register says writes the key, but the relays."""
    return live_writers(e) | set(e.get("sim") or [])


def needs_provider_datum(key, catalog):
    return (needs_datum(key, catalog) or key in DIRECTION_KEYS or key in STATISTIC_KEYS
            or key in ACCEL_KEYS)


def datum_classes(e):
    """writer -> datum token, from a per-writer datum mapping."""
    d = e.get("datum")
    if not isinstance(d, dict):
        return {}
    return {m: parse_cell(v)[0][0] for m, v in sorted(d.items())}


def disagrees(classes):
    toks = list(classes.values())
    return len(toks) > 1 and (len(set(toks)) > 1 or bool(set(toks) & UNKNOWN_DATUMS))


def datum_families(register):
    """key -> writer -> datum token.  A position slot's keys count as one
    family under the canonical key (SRC5a): GPS1TRACK, GPS2TRACK and GPS3TRACK
    are TRACK's writers, as they were before the slots, and the select puts
    whichever slot it chose on TRACK.  A writer that declares two datums
    across the slots gets both, joined by `|`, which matches no baseline."""
    out = {}
    for key, e in sorted(register.items()):
        family = SLOT_OF.get(key, key)
        merged = out.setdefault(family, {})
        for m, t in datum_classes(e).items():
            if merged.get(m, t) != t:
                t = "|".join(sorted({merged[m], t}))
            merged[m] = t
    return {k: v for k, v in out.items() if v}


def build_datum_baseline(register):
    return {k: c for k, c in datum_families(register).items() if disagrees(c)}


def build_baseline(register):
    return {k: sorted(counted_writers(e)) for k, e in sorted(register.items())
            if multi_writer(k, e)}


def dump_register(reg):
    lines = [
        "# FIX key writer register (ARCHG1, AER-6350).  A design record: the gateway",
        "# never loads this file, and the database format does not change with it.",
        "#",
        "# One entry per key that some module writes or reads:",
        "#   units     the catalog's units (database.yaml)",
        "#   kind      `setting` on the pilot settings of roadmap 9.1, which the panel",
        "#             and external devices may both write (ARCHG3b); `command` on",
        "#             its command channels, which `seq` arbitrates (AER-7036)",
        "#   datum     altitude, position, heading, track, accuracy, ANORM and ALONG keys: the datum",
        "#             (or, for accuracy, the statistic) each writer puts on the bus.",
        "#             A mapping is per writer, and where they differ the key is wrong",
        "#             today (tests/arch/datum_baseline.yaml); `unrecorded` means",
        "#             nobody has read the code yet.",
        "#   quality   per writer (SRC4): the flags it sets on the key, `passthrough`,",
        "#             the FIX keys it writes that qualify this one, or `none`",
        "#   on_loss   per writer: silence, fail, holds_last, writes_zero, on_change",
        "#             or follows -- what the key does when the writer loses its input",
        "#   rate_hz   per writer, where the code or its doc states it",
        "#   echo      per external writer of a setting: echo_rule or overwrites --",
        "#             whether it keeps from fighting the panel",
        "#   origin    per writer (PROV1, ORG-020): own, or relayed: <device> when the",
        "#             value is another device's passed on; no cell is own",
        "#   writers   live writers in fix-gateway: plugins and compute modules",
        "#   pyefis    live writers in pyEfis (ARCHG2 checks these from pyEfis's side);",
        "#             together they are the panel, one writer",
        "#   sim       simulators and replays, which stand in for a live writer",
        "#   relay     modules that pass a client's write on (netfix, command, ...)",
        "#   selector  a compute `select`: `by` picks one of `sources`, and the",
        "#             selector is the key's only live writer",
        "#   no_writer a key declared for a writer nothing shipped provides yet, and",
        "#             why (a panel button's key that no shipped config wires up)",
        "#",
        "# and the reader half (PROV1, AER-7016), per fix-gateway module that reads it:",
        "#   readers     requires or optional: whether the reader's output is",
        "#               withheld, or useless to the device it feeds, without the key",
        "#   on_invalid  what the reader sends or does when the key is old, bad,",
        "#               failed or never written; every `requires` reader fills it",
        "#   substitute  a setting of the reader's, or a key it reads, that stands in",
        "#               when no source writes the key, and its guard",
        "#   handoff     per key, for an exchange: echo_rule (a pilot setting) or",
        "#               `staging: <SEQ key>`, the key its writer writes last",
        "# tools/check_provider_coverage.py joins the two halves for an install.",
        "#",
        "# A cell is \"<token>[, <token>]: note\".  Every writer of an ARCH2 section",
        "# 3.2 source key fills quality and on_loss, and datum where it applies.",
        "#",
        "# tools/check_key_writers.py checks this file against the code; see",
        "# doc/key_writers.md for how to declare a writer.",
        "",
    ]
    for key, e in reg.items():
        lines.append("%s: %s" % (key, flow(e)))
    return "\n".join(lines) + "\n"


def flow(obj):
    return yaml.safe_dump(obj, default_flow_style=True, sort_keys=False, width=10 ** 6).strip()


def dump_datum_baseline(base):
    lines = [
        "# Keys whose writers put more than one datum on the bus today (SRC4,",
        "# AER-6455): each writer and the datum it declares in",
        "# src/fixgw/database/writers.yaml.  `unrecorded` and `unstated` never",
        "# agree, so a key with one of them and a second writer is here too.",
        "# tests/arch/test_key_writers.py fails when a key not listed here",
        "# declares two datums, and when a listed key's writers or datums change",
        "# -- so this file only shrinks.  Remove an entry by giving each datum its",
        "# own key (GALT1) or by fixing the writer (MAVALT1).",
        "# %d keys." % len(base),
        "",
    ]
    for key, classes in base.items():
        lines.append("%s: %s" % (key, flow(classes)))
    return "\n".join(lines) + "\n"


def dump_baseline(base):
    lines = [
        "# Keys allowed more than one live writer today (ARCHG1, AER-6350), each with",
        "# the writers it has.  tests/arch/test_key_writers.py fails when a key not",
        "# listed here gains a second live writer, when a listed key gains a writer,",
        "# and when a listed key has lost one -- so this file only shrinks.  Remove",
        "# an entry by giving the key one writer (a selector, roadmap 9.1).",
        "# Live writers: `writers` in src/fixgw/database/writers.yaml, and `pyefis`,",
        "# whose modules are the panel, one writer.  A pilot setting whose external",
        "# writers follow the panel (`echo`) is not here (ARCHG3b).",
        "# %d keys." % len(base),
        "",
    ]
    for key, mods in base.items():
        lines.append("%s: %s" % (key, flow(mods)))
    return "\n".join(lines) + "\n"


# ---- checks ----------------------------------------------------------------
def check_register(catalog, writes, selectors, register):
    """Failures: undeclared writes, stale declarations, selectors, datums."""
    fails = []
    found = writers_by_key(writes)
    where = {}
    for w in writes:
        where.setdefault((w["key"], w["module"]), "%s:%d" % (w["file"], w["line"]))
    for key in sorted(found):
        declared = register.get(key) or {}
        for field, mods in sorted(found[key].items()):
            for m in mods:
                if m not in (declared.get(field) or []):
                    other = [f for f in REGISTER_LISTS if m in (declared.get(f) or [])]
                    fails.append(
                        "%s: %s writes it (%s) and writers.yaml does not list %s under `%s`%s; %s"
                        % (key, m, where[(key, m)], m, field,
                           " (it is under `%s`)" % other[0] if other else "", FIX_DECLARE))
    for key, e in sorted(register.items()):
        if key not in catalog:
            fails.append("%s: in writers.yaml but not in the database; remove the entry" % key)
            continue
        for field in ("writers", "sim", "relay"):
            for m in e.get(field) or []:
                if m not in found.get(key, {}).get(field, []):
                    fails.append("%s: writers.yaml lists %s under `%s`, and the scan finds no "
                                 "write from it; remove it from writers.yaml" % (key, m, field))
        written = [m for f in REGISTER_LISTS for m in e.get(f) or []]
        if not written and not e.get("no_writer") and not e.get("readers"):
            fails.append("%s: writers.yaml lists no writer; remove the entry, or say why it "
                         "has none in `no_writer`" % key)
        if written and e.get("no_writer"):
            fails.append("%s: writers.yaml says `no_writer`, and %s writes it; remove "
                         "`no_writer`" % (key, ", ".join(written)))
        if needs_datum(key, catalog) and not e.get("datum"):
            fails.append("%s: an altitude or position key needs a `datum` in writers.yaml "
                         "(`unrecorded` if nobody has read the writer)" % key)
        if e.get("datum") and not numeric(key, catalog):
            fails.append("%s: writers.yaml gives a datum for a %s key; a datum describes an "
                         "altitude or position number, so remove it"
                         % (key, catalog[key].get("type")))
        if isinstance(e.get("datum"), dict):
            for m in e["datum"]:
                if m not in live_writers(e) | set(e.get("sim") or []):
                    fails.append("%s: writers.yaml gives a datum for %s, which is not one of "
                                 "its writers" % (key, m))
        sel = e.get("selector")
        if sel != selectors.get(key):
            fails.append("%s: writers.yaml selector %r does not match compute.yaml's %r; "
                         "copy it from compute.yaml" % (key, sel, selectors.get(key)))
        if sel and live_writers(e) != {sel["module"]}:
            extra = sorted(live_writers(e) - {sel["module"]})
            fails.append("%s: has a selector, so %s must be its only live writer; %s also "
                         "write it.  Write a source key instead and add it to the "
                         "selector's inputs" % (key, sel["module"], ", ".join(extra)))
    for key in sorted(selectors):
        if key not in register:
            fails.append("%s: compute.yaml selects it and writers.yaml has no entry; %s"
                         % (key, FIX_DECLARE))
    return fails


def upper_first(s):
    return s[:1].upper() + s[1:]


def check_baseline(register, baseline):
    """Failures: a new multi-writer key, a baseline key that gained or lost a
    writer, and an entry for a key no longer multi-written."""
    fails = []
    for key, e in sorted(register.items()):
        live = counted_writers(e)
        if not multi_writer(key, e) or e.get("selector"):
            continue
        if key not in baseline:
            fails.append("%s: %d live writers (%s), and it is not on the baseline; %s"
                         % (key, len(live), ", ".join(sorted(live)), fix_for(key)))
            continue
        allowed = set(baseline[key] or [])
        if live - allowed:
            fails.append("%s: gained live writer(s) %s; the baseline allows only %s.  %s"
                         % (key, ", ".join(sorted(live - allowed)), ", ".join(sorted(allowed)),
                            upper_first(fix_for(key))))
    for key in sorted(baseline):
        e = register.get(key) or {}
        live = counted_writers(e)
        allowed = set(baseline[key] or [])
        if len(live) > 1 and settled_setting(key, e):
            fails.append("%s: a pilot setting whose external writers all follow the panel "
                         "(roadmap 9.1), and still on the baseline; remove it from "
                         "tests/arch/key_writers_baseline.yaml" % key)
        elif len(live) > 1 and granted_command(key, e):
            fails.append("%s: a command channel whose writers are all granted (roadmap "
                         "9.1(c)), and still on the baseline; remove it from "
                         "tests/arch/key_writers_baseline.yaml" % key)
        elif len(live) > 1 and granted_claim(key, e):
            what, per = CLAIMS[claim_of(key)[0]][:2]
            fails.append("%s: %s held by one source per %s, and still on the baseline; "
                         "remove it from tests/arch/key_writers_baseline.yaml" % (key, what, per))
        elif len(live) > 1 and granted_slot(key, e):
            fails.append("%s: %s held by one source per process, and still on the "
                         "baseline; remove it from tests/arch/key_writers_baseline.yaml"
                         % (key, slot_grant(key)[0]))
        elif len(live) < 2:
            fails.append("%s: now has %d live writer(s) and is still on the baseline; remove "
                         "it from tests/arch/key_writers_baseline.yaml" % (key, len(live)))
        elif allowed - live:
            fails.append("%s: lost writer(s) %s; remove them from its baseline entry"
                         % (key, ", ".join(sorted(allowed - live))))
    return fails


def check_settings(register):
    """Failures in the writer classes: a `kind` that is not `setting` or
    `command`, a setting off SETTING_KEYS or a listed one not marked, an
    `echo` on a key that is not a setting, an external writer of a setting
    with no echo, and a command channel off COMMAND_KEYS or with a writer it
    does not grant."""
    fails = []
    for key, e in sorted(register.items()):
        kind = e.get("kind")
        if kind is not None and kind not in KINDS:
            fails.append("%s: writers.yaml `kind` is %r; a kind is one of %s"
                         % (key, kind, ", ".join(KINDS)))
        elif kind == "command" and key not in COMMAND_KEYS:
            fails.append("%s: writers.yaml marks it `kind: command`, and roadmap 9.1(c) "
                         "grants only %s as command channels.  Adding one is a ruling, "
                         "then a change to COMMAND_KEYS in tools/check_key_writers.py"
                         % (key, ", ".join(COMMAND_KEYS)))
        elif kind == "command":
            for m in sorted(counted_writers(e) - set(COMMAND_KEYS[key])):
                fails.append("%s: %s writes a command channel that grants only %s; a new "
                             "writer needs its own ruling (roadmap 9.1(c)), then a change "
                             "to COMMAND_KEYS in tools/check_key_writers.py"
                             % (key, m, ", ".join(COMMAND_KEYS[key])))
        elif kind == "claimed" and claim_of(key) is None:
            fails.append("%s: writers.yaml marks it `kind: claimed`, and only the autopilot "
                         "state keys (%s) are claimed" % (key, ", ".join(CLAIMED_KEYS)))
        elif kind == "claimed":
            claim, grant = claim_of(key)
            for m in sorted(counted_writers(e) - set(grant)):
                fails.append("%s: %s writes %s, claimed, and the claim grants only %s; a "
                             "new source needs its own ruling, then a change to "
                             "%s in tools/check_key_writers.py"
                             % (key, m, CLAIMS[claim][0], ", ".join(grant), CLAIMS[claim][3]))
        elif kind == "slot" and slot_grant(key) is None:
            fails.append("%s: writers.yaml marks it `kind: slot`, and only the position slot "
                         "keys (GPS1LAT and the rest, SLOT_OF) and the traffic source slot "
                         "keys (%s) are slots" % (key, TRAFFIC_CATALOG))
        elif kind == "slot":
            what, _, writers, const = slot_grant(key)
            for m in sorted(counted_writers(e) - set(writers)):
                fails.append("%s: %s writes %s that grants only %s; a new source needs "
                             "its own ruling, then a change to %s in "
                             "tools/check_key_writers.py"
                             % (key, m, what[:-len(" key")], ", ".join(writers), const))
        elif kind == "setting" and key not in SETTING_KEYS:
            fails.append("%s: writers.yaml marks it `kind: setting`, and roadmap 9.1 names only "
                         "%s as pilot settings.  Adding one is Bill's ruling, then a change to "
                         "SETTING_KEYS in tools/check_key_writers.py" % (key, ", ".join(SETTING_KEYS)))
        elif kind is None and key in SETTING_KEYS:
            fails.append("%s: a pilot setting (roadmap 9.1); mark it `kind: setting` in "
                         "writers.yaml" % key)
        if e.get("echo") is not None and not (kind == "setting" and key in SETTING_KEYS):
            fails.append("%s: writers.yaml gives `echo` on a key that is not a pilot setting; "
                         "remove it" % key)
        elif kind == "setting" and key in SETTING_KEYS:
            for m in e.get("writers") or []:
                if not isinstance(e.get("echo"), dict) or m not in e["echo"]:
                    fails.append("%s: %s writes a pilot setting and declares no `echo` in "
                                 "writers.yaml; say how it keeps from fighting the panel: %s "
                                 "(doc/key_writers.md)" % (key, m, ", ".join(sorted(ECHO))))
    return fails


def module_settings(root):
    """module -> its shipped connection settings, from config/connections:
    the plugin a `module: fixgw.plugins.<name>` entry loads, and its config."""
    out = {}
    d = os.path.join(root, CONNECTIONS)
    if not os.path.isdir(d):
        return out
    for f in sorted(os.listdir(d)):
        if not f.endswith(".yaml"):
            continue
        for entry in (yaml.safe_load(read(os.path.join(d, f))) or {}).values():
            if isinstance(entry, dict) and str(entry.get("module", "")).startswith("fixgw.plugins."):
                out.setdefault(entry["module"].split(".")[2], entry)
    return out


def substitute_of(cell):
    """'assumed_accuracy_ft: note' -> 'assumed_accuracy_ft'."""
    return parse_cell(cell)[0][0]


def proven_reads(reads):
    return {(r["key"], r["module"]) for r in reads}


def check_readers(catalog, reads, register, settings):
    """Failures in the reader half (PROV1): a reader the scan finds no read
    from, a `readers` cell that is not requires/optional, an `on_invalid`
    missing from a `requires` reader or outside its vocabulary, a substitute
    that is neither a key the reader reads nor one of its settings, and a
    `handoff` that does not hold."""
    fails = []
    proven = proven_reads(reads)
    for key, e in sorted(register.items()):
        readers = e.get("readers")
        if readers is None:
            for col in READER_COLUMNS[1:]:
                if e.get(col) is not None:
                    fails.append("%s: writers.yaml gives `%s` and lists no `readers`; remove it"
                                 % (key, col))
        elif not isinstance(readers, dict):
            fails.append("%s: writers.yaml `readers` must map each reader to requires or optional"
                         % key)
            readers = None
        for m, cell in sorted((readers or {}).items()):
            where = "%s: writers.yaml `readers` for %s" % (key, m)
            toks = parse_cell(cell)[0] if isinstance(cell, str) else [cell]
            if len(toks) != 1 or toks[0] not in NEEDS:
                fails.append("%s is %r; a reader is one of %s, then \": note\""
                             % (where, cell, ", ".join(sorted(NEEDS))))
            if (key, m) not in proven:
                fails.append("%s: writers.yaml lists %s as a reader, and the scan finds no read of "
                             "it in %s's code; remove the reader, or read the key under a name the "
                             "scan sees (doc/key_writers.md)" % (key, m, m))
            inv = e.get("on_invalid") if isinstance(e.get("on_invalid"), dict) else {}
            if toks == ["requires"] and m not in inv:
                fails.append("%s: %s requires it and declares no `on_invalid` in writers.yaml; say "
                             "what it sends or does when the key is old, bad, failed or never "
                             "written: %s" % (key, m, ", ".join(sorted(ON_INVALID))))
        for col in READER_COLUMNS[1:]:
            got = e.get(col)
            if got is None or readers is None:
                continue
            if not isinstance(got, dict):
                fails.append("%s: writers.yaml `%s` must map each reader to its cell" % (key, col))
                continue
            for m, cell in sorted(got.items()):
                where = "%s: writers.yaml `%s` for %s" % (key, col, m)
                if m not in readers:
                    fails.append("%s: %s is not one of its readers" % (where, m))
                    continue
                if not isinstance(cell, str) or not cell.strip():
                    fails.append("%s is %r; write \"<token>: note\"" % (where, cell))
                    continue
                toks = parse_cell(cell)[0]
                if col == "on_invalid":
                    bad = [t for t in toks if t not in ON_INVALID]
                    if bad:
                        fails.append("%s names %s; on_invalid is one or more of %s"
                                     % (where, ", ".join(bad), ", ".join(sorted(ON_INVALID))))
                    if "substitute" in toks and m not in (e.get("substitute") or {}):
                        fails.append("%s says `substitute` and %s declares no `substitute`"
                                     % (where, m))
                    continue
                sub = toks[0]
                if sub in catalog:
                    if (sub, m) not in proven:
                        fails.append("%s is the key %s, which %s does not read" % (where, sub, m))
                elif sub not in (settings.get(m) or {}):
                    fails.append("%s is %r, neither a FIX key nor a setting in %s's shipped "
                                 "connection config" % (where, sub, m))
                if "substitute" not in parse_cell((e.get("on_invalid") or {}).get(m, ""))[0]:
                    fails.append("%s: %s declares a substitute, and its `on_invalid` does not say "
                                 "`substitute`" % (key, m))
        fails += handoff_fails(key, e, register, catalog)
    return fails


def handoff_fails(key, e, register, catalog):
    cell = e.get("handoff")
    if cell is None:
        return []
    where = "%s: writers.yaml `handoff`" % key
    if not isinstance(cell, str):
        return ["%s is %r; write \"echo_rule: note\" or \"staging: <SEQ key>\"" % (where, cell)]
    toks, note = parse_cell(cell)
    if len(toks) != 1 or toks[0] not in HANDOFF:
        return ["%s is %r; a handoff is one of %s" % (where, cell, ", ".join(sorted(HANDOFF)))]
    if toks[0] == "echo_rule":
        if not (e.get("kind") == "setting" and key in SETTING_KEYS):
            return ["%s is echo_rule, which roadmap 9.1(b) gives only the pilot settings" % where]
        return []
    seq = note.split()[0].rstrip(",;.") if note.split() else ""
    if seq not in catalog:
        return ["%s names %r as its staging key, which is not a key in the database"
                % (where, seq)]
    shared = declared_writers(e) & declared_writers(register.get(seq) or {})
    if seq != key and not shared:
        return ["%s stages on %s, and no writer of %s writes %s; the block's writer writes its "
                "SEQ key last" % (where, seq, key, seq)]
    return []


def reader_notices(reads, register):
    """Reads the scan finds and the register does not declare, from a
    module that declares a reader somewhere and does not write the key.  A
    notice, not a failure: a read under a computed name is not seen, so the
    declared side cannot be complete from the scan."""
    seeded = {m for e in register.values() for m in (e.get("readers") or {})}
    out = []
    for key, m in sorted(proven_reads(reads)):
        e = register.get(key) or {}
        if m not in seeded or m in (e.get("readers") or {}):
            continue
        if m in set(e.get("writers") or []) | set(e.get("sim") or []):
            continue
        out.append("notice: %s reads %s, and writers.yaml does not list it as a reader" % (m, key))
    return out


def cell_fails(key, m, col, cell, register, catalog):
    where = "%s: writers.yaml `%s` for %s" % (key, col, m)
    if col == "rate_hz":
        if isinstance(cell, bool) or not isinstance(cell, (int, float)) or cell <= 0:
            return ["%s is %r; give a rate in Hz, or leave the writer out when it is not known"
                    % (where, cell)]
        return []
    if not isinstance(cell, str) or not cell.strip():
        return ["%s is %r; write \"<token>: note\" (doc/key_writers.md)" % (where, cell)]
    toks, _note = parse_cell(cell)
    fails = []
    if col == "datum":
        if len(toks) != 1 or toks[0] not in DATUMS:
            fails.append("%s is %r; a datum is one of %s, then \": note\""
                         % (where, ", ".join(toks), ", ".join(sorted(DATUMS))))
    elif col == "origin":
        bad = [t for t in toks if t not in ORIGIN]
        if bad:
            fails.append("%s names %s; origin is one or both of %s"
                         % (where, ", ".join(bad), ", ".join(sorted(ORIGIN))))
        elif "relayed" in toks and not _note.strip():
            fails.append("%s says `relayed` and names no device; write \"relayed: <device> ...\""
                         % where)
    elif col == "echo":
        if len(toks) != 1 or toks[0] not in ECHO:
            fails.append("%s is %r; echo is one of %s, then \": note\""
                         % (where, ", ".join(toks), ", ".join(sorted(ECHO))))
    elif col == "on_loss":
        bad = [t for t in toks if t not in ON_LOSS]
        if bad:
            fails.append("%s names %s; on_loss is one or more of %s"
                         % (where, ", ".join(bad), ", ".join(sorted(ON_LOSS))))
    elif col == "quality":
        if "none" in toks and len(toks) > 1:
            fails.append("%s says `none` and also %s" % (where, ", ".join(t for t in toks if t != "none")))
        for t in toks:
            if t in QUALITY_FLAGS:
                continue
            if t not in catalog:
                fails.append("%s names %s, which is neither a flag (%s) nor a FIX key"
                             % (where, t, ", ".join(sorted(QUALITY_FLAGS))))
            elif m not in declared_writers(register.get(t) or {}):
                fails.append("%s names %s, which %s does not write" % (where, t, m))
    return fails


def check_columns(catalog, register, provider_keys=PROVIDER_KEYS):
    """Failures in the provider declaration: a provider key whose writers do
    not each declare quality, on_loss and (where it applies) a datum; and a
    cell that names a module that does not write the key, or a token outside
    its column's vocabulary."""
    fails = []
    for key in provider_keys:
        e = register.get(key)
        if e is None:
            fails.append("%s: an ARCH2 section 3.2 source key with no entry in writers.yaml" % key)
            continue
        need = ["quality", "on_loss"] + (["datum"] if needs_provider_datum(key, catalog) else [])
        for col in need:
            got = e.get(col)
            if not isinstance(got, dict):
                fails.append("%s: a source key needs a `%s` mapping, one cell per writer, in "
                             "writers.yaml (doc/key_writers.md)" % (key, col))
                continue
            for m in sorted(declared_writers(e) - set(got)):
                fails.append("%s: %s writes it and declares no `%s` in writers.yaml" % (key, m, col))
    for key, e in sorted(register.items()):
        writers = declared_writers(e)
        for col in COLUMNS:
            got = e.get(col)
            if got is None or (col == "datum" and not isinstance(got, dict)):
                continue   # a scalar datum is a note on the key, as before SRC4
            if not isinstance(got, dict):
                fails.append("%s: writers.yaml `%s` must map each writer to its cell" % (key, col))
                continue
            for m, cell in sorted(got.items()):
                if col != "datum" and m not in writers:   # check_register covers datum
                    fails.append("%s: writers.yaml gives `%s` for %s, which is not one of its "
                                 "writers" % (key, col, m))
                fails += cell_fails(key, m, col, cell, register, catalog)
    return fails


def check_datum_baseline(register, base):
    """Failures: a key whose writers declare two datums and is not on the
    datum baseline; a listed key whose writers or datums changed; a listed key
    that now has one datum."""
    fails = []
    families = datum_families(register)
    for key, classes in sorted(families.items()):
        if not disagrees(classes):
            continue
        said = ", ".join("%s %s" % (m, t) for m, t in classes.items())
        if key not in base:
            fails.append("%s: its writers declare more than one datum (%s), and it is not on "
                         "tests/arch/datum_baseline.yaml.  A key has one datum: give the other "
                         "datum its own key, as GALT1 does, or fix the writer, as MAVALT1 did" % (key, said))
            continue
        allowed = base[key] or {}
        for m, t in classes.items():
            if m not in allowed:
                fails.append("%s: %s declares `%s` and the datum baseline does not list it; a "
                             "new writer takes the key's one datum" % (key, m, t))
            elif allowed[m] != t:
                fails.append("%s: %s now declares `%s`, and the datum baseline has `%s`"
                             % (key, m, t, allowed[m]))
    for key in sorted(base):
        classes = families.get(key) or {}
        if not disagrees(classes):
            fails.append("%s: its writers now agree on one datum and it is still on the datum "
                         "baseline; remove it from tests/arch/datum_baseline.yaml" % key)
            continue
        gone = sorted(set(base[key] or {}) - set(classes))
        if gone:
            fails.append("%s: the datum baseline lists %s, which no longer declares a datum; "
                         "remove it from the entry" % (key, ", ".join(gone)))
    return fails


# ---- concept names ---------------------------------------------------------
TYPE_FACTORIES = {"namedtuple", "NamedTuple", "TypedDict", "make_dataclass"}


def concept_of(name, names):
    """The guarded name `name` falls under: itself if listed, else the longest
    listed name it ends with (CONCEPT1, AER-7294: `StagedPoint` is a Point),
    else None."""
    if name in names:
        return name
    ends = [n for n in names if name.endswith(n)]
    return max(ends, key=len) if ends else None


# CONCEPT2 (AER-8410): a class whose fields hold an ident and both lat and lon
# is a waypoint shape whatever its name (`PathFix`, `XfplEntry` passed the
# name check).
SHAPE_IDENTS = {"id", "ident", "fix_id", "icao"}
EXEMPT = "exempt"


def factory_fields(call):
    """The field names a namedtuple/NamedTuple/TypedDict/make_dataclass call
    declares, as far as they are literal."""
    if len(call.args) < 2:
        return []
    spec = call.args[1]
    if isinstance(spec, ast.Constant) and isinstance(spec.value, str):
        return spec.value.replace(",", " ").split()
    if isinstance(spec, ast.Dict):
        return [k.value for k in spec.keys if isinstance(k, ast.Constant)]
    out = []
    for e in getattr(spec, "elts", []):
        if isinstance(e, ast.Tuple) and e.elts:
            e = e.elts[0]
        if isinstance(e, ast.Constant):
            out.append(e.value)
    return out


def class_fields(cls):
    """The field names a class declares: its annotated names, its literal
    `__slots__`, and the `self.<name>` its `__init__` stores (CONCEPTINIT1,
    AER-8911: most classes here set their fields in `__init__`)."""
    out = []
    for s in cls.body:
        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
            out.append(s.target.id)
        elif isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__slots__"
                                               for t in s.targets):
            if isinstance(s.value, ast.Constant) and isinstance(s.value.value, str):
                out += s.value.value.split()
            out += [e.value for e in getattr(s.value, "elts", []) if isinstance(e, ast.Constant)]
        elif isinstance(s, ast.FunctionDef) and s.name == "__init__":
            for n in ast.walk(s):
                if isinstance(n, ast.Assign):
                    targets = n.targets
                elif isinstance(n, (ast.AnnAssign, ast.AugAssign)):
                    targets = [n.target]
                else:
                    continue
                for t in targets:
                    for e in (t.elts if isinstance(t, ast.Tuple) else [t]):
                        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) \
                                and e.value.id == "self":
                            out.append(e.attr)
    return out


def is_waypoint_shape(fields):
    fields = set(fields)
    return bool(fields & SHAPE_IDENTS) and {"lat", "lon"} <= fields


def scoped(node, scope=()):
    """Every node under `node`, with the classes and functions round it."""
    for child in ast.iter_child_nodes(node):
        yield child, scope
        if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from scoped(child, scope + (child,))
        else:
            yield from scoped(child, scope)


def dict_name(scope, names):
    """What a dict literal is named for: the class round it when that class
    is guarded (`Point.to_dict` builds a Point), else where it is built
    (`Engine._cmd_raim`, `<module>`)."""
    classes = [s.name for s in scope if isinstance(s, ast.ClassDef)]
    if classes and concept_of(classes[-1], names):
        return classes[-1], False
    return ".".join(s.name for s in scope) or "<module>", True


def concept_definitions(root, names):
    """(named, shapes, dicts): name -> sorted files defining a class (or a
    namedtuple/TypedDict) of that name, in src/ and tools/, for each name that
    is listed or ends with a listed name; name -> sorted files defining one
    whose fields make it a waypoint shape; and the names in shapes that are
    a dict literal's, whose keys make it one (CONCEPTINIT1, AER-8911)."""
    out, shapes, dicts = defaultdict(set), defaultdict(set), set()
    specs = set()   # a TypedDict's field dict is the class, judged as one
    for top in ("src", "tools"):
        for path in walk(os.path.join(root, top), {".py"}):
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                tree = ast.parse(read(path))
            except SyntaxError:
                continue
            for n, scope in scoped(tree):
                if isinstance(n, ast.ClassDef):
                    defined = [n.name]
                    fields = class_fields(n)
                elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and \
                        call_name(n.value) in TYPE_FACTORIES:
                    defined = [t.id for t in n.targets if isinstance(t, ast.Name)]
                    fields = factory_fields(n.value)
                    specs.update(id(a) for a in n.value.args)
                elif isinstance(n, ast.Dict) and id(n) not in specs:
                    keys = [k.value for k in n.keys if isinstance(k, ast.Constant)]
                    if is_waypoint_shape(keys):
                        name, literal = dict_name(scope, names)
                        shapes[name].add(rel)
                        if literal:
                            dicts.add(name)
                    continue
                else:
                    continue
                for name in defined:
                    if concept_of(name, names):
                        out[name].add(rel)
                    if is_waypoint_shape(fields):
                        shapes[name].add(rel)
    return ({k: sorted(v) for k, v in out.items()}, {k: sorted(v) for k, v in shapes.items()},
            dicts)


def check_concepts(root, allowed):
    fails = []
    allowed = dict(allowed)
    exempt = allowed.pop(EXEMPT, None) or {}
    found, shapes, dicts = concept_definitions(root, set(allowed))
    for name, files in sorted(shapes.items()):
        for f in files:
            if name in found or f in (exempt.get(name) or []):
                continue  # the name rule judges a guarded name
            if name in dicts:
                fails.append("dict in %s: built in %s; its keys hold an ident and lat/lon, so it "
                             "is a waypoint shape.  Use an existing waypoint shape; listing %s "
                             "under `exempt` in tests/arch/concept_names.yaml is an architecture "
                             "change (ORG-018) for review" % (name, f, name))
                continue
            fails.append("class %s: defined in %s; its fields hold an ident and lat/lon, so it "
                         "is a waypoint shape, and concept_names.yaml does not list %s.  Use an "
                         "existing waypoint shape; listing %s in tests/arch/concept_names.yaml "
                         "(under `exempt` if it is not a waypoint) is an architecture change "
                         "(ORG-018) for review" % (name, f, name, name))
    for name, files in sorted(exempt.items()):
        for f in sorted(set(files or []) - set(shapes.get(name, []))):
            fails.append("class %s: concept_names.yaml exempts it in %s, which no longer defines "
                         "it as a waypoint shape; remove the file from the list" % (name, f))
    for name in sorted(set(allowed) | set(found)):
        have, ok = set(found.get(name, [])), set(allowed.get(name) or [])
        concept = concept_of(name, allowed)
        for f in sorted(have - ok):
            if concept == name:
                fails.append("class %s: defined in %s, and concept_names.yaml allows it only in %s.  "
                             "Use the existing %s, or name the new shape for what it is; adding "
                             "the file to tests/arch/concept_names.yaml is an architecture "
                             "change (ORG-018) for review" % (name, f, ", ".join(sorted(ok)) or "no file", name))
            else:
                fails.append("class %s: defined in %s; the name ends with %s, a route concept, "
                             "and concept_names.yaml does not list %s.  Use the existing %s, or "
                             "name the new shape for what it is; listing %s in "
                             "tests/arch/concept_names.yaml is an architecture change (ORG-018) "
                             "for review" % (name, f, concept, name, concept, name))
        for f in sorted(ok - have):
            fails.append("class %s: concept_names.yaml lists %s, which no longer defines it; "
                         "remove the file from the list" % (name, f))
    return fails


# ---- driver ----------------------------------------------------------------
def run_checks(root=ROOT, catalog=None, notices=None):
    """The failure groups, in order: register, baseline, concepts, columns,
    datum baseline, settings, readers.  `notices`, a list, gets the reads
    the register does not declare."""
    catalog = catalog if catalog is not None else load_catalog(root)
    writes = scan_writes(root, catalog)
    reads = scan_reads(root, catalog)
    selectors = scan_selectors(root)
    register = load_yaml(root, REGISTER)
    baseline = load_yaml(root, BASELINE)
    if notices is not None:
        notices += reader_notices(reads, register)
    return (check_register(catalog, writes, selectors, register),
            check_baseline(register, baseline),
            check_concepts(root, load_yaml(root, CONCEPTS)),
            check_columns(catalog, register),
            check_datum_baseline(register, load_yaml(root, DATUM_BASELINE)),
            check_settings(register),
            check_readers(catalog, reads, register, module_settings(root)))


def generate(root, pyefis_root=None):
    catalog = load_catalog(root)
    writes = scan_writes(root, catalog)
    pw = scan_writes(pyefis_root, catalog, repo="pyEfis") if pyefis_root else None
    reg = build_register(catalog, writes, scan_selectors(root), load_yaml(root, REGISTER), pw)
    base = build_baseline(reg)
    for rel, text in ((REGISTER, dump_register(reg)), (BASELINE, dump_baseline(base)),
                      (DATUM_BASELINE, dump_datum_baseline(build_datum_baseline(reg)))):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            os.remove(path)   # never overwrite in place: the NAS kept stale tail bytes
        with open(path, "w") as f:
            f.write(text)
    print("wrote %s (%d keys), %s (%d multi-writer keys) and %s"
          % (REGISTER, len(reg), BASELINE, len(base), DATUM_BASELINE))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--generate", action="store_true", help="rewrite the register and baseline")
    ap.add_argument("--pyefis", help="pyEfis checkout to take the pyEfis writers from (--generate)")
    a = ap.parse_args()
    if a.generate:
        generate(a.root, a.pyefis)
        return 0
    notices = []
    fails = [f for group in run_checks(a.root, notices=notices) for f in group]
    for n in notices:
        print(n)
    for f in fails:
        print(f)
    print("%d failure(s)" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
