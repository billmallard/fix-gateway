#!/usr/bin/env python

#  Copyright (c) 2014 Phil Birkelbach
#  Copyright (c) 2026 Bill Mallard — data-driven rewrite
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

"""X-Plane fix-gateway plugin.

Speaks X-Plane's UDP "DATA" packet protocol used by
``Settings → Network → Data Output → Send network data output via UDP``.
Each packet carries a 5-byte header (``"DATA\\0"``) followed by 36-byte
rows: an int32 index plus eight float32 slots. The slot layout per
index is defined by X-Plane; this plugin maps row index -> list of
eight FIX keys via YAML, so adding a new index means a single config
edit, not a code patch.

Config schema (``connections/xplane.yaml``):

    xplane:
        load: XPLANE
        module: fixgw.plugins.xplane
        ipaddress: 127.0.0.1     # X-Plane host (for outgoing DATA/RREF/DREF)
        udp_in:  49001           # local UDP port we receive on
        udp_out: 49000           # X-Plane's "port we receive on" (commands)
        send_interval: 0.1       # seconds between FIX -> X-Plane bursts
        rref_resubscribe: 5.0    # seconds between RREF subscription and
                                 # dataref_writes re-sends

        # X-Plane -> FIX. Eight slots per index. ``_`` / ``x`` / blank skip.
        recv:
            3:  [IAS,   _,   TAS, GS,   _, _, _, _]      # speeds
            4:  [_,     _,   VS,  _,    _, _, _, _]      # mach/VVI/g
            17: [PITCH, ROLL, _,  HEAD, _, _, _, _]      # pitch/roll/headings
            18: [AOA,   _,   TRACK, _,  _, _, _, _]      # AOA/sideslip/paths
            20: [LAT,   LONG, _,   AGL, _, _, _, _]      # position; slot 3 is MSL

        # X-Plane -> FIX by dataref name (RREF). ALT is the indicated
        # altitude, so it comes from the altimeter, not row 20 (PROV2).
        datarefs:
            ALT: sim/cockpit2/gauges/indicators/altitude_ft_pilot

        # Position from X-Plane's RPOS message, in double precision (XPPOS1).
        # Writes GPS1LAT, GPS1LONG and GPS1TALT; a row slot or dataref that
        # names one of them is not also written. 0 or absent: off. X-Plane
        # keeps one RPOS stream, so set it in one gateway per X-Plane.
        rpos_hz: 20

        # FIX -> X-Plane. Same format. (Optional; omit for read-only.)
        send:
            25: [THR1, _, _, _, _, _, _, _]              # throttle command

        # Optional: X-Plane as the autopilot source (AFC2). See
        # fixgw.plugins.xplane.autopilot and doc/autopilot_keys.md.
        autopilot:
            enabled: true

        # Optional: X-Plane as the audio panel's mixer (AUD1), with the audio
        # plugin's mixer: xplane. See fixgw.plugins.xplane.audio.
        audio:
            enabled: true

        # Optional: send the loaded flight plan to X-Plane's navigator through
        # the in-sim xplane-fpl-bridge plugin (FPLX4). See
        # fixgw.plugins.xplane.crossfill.
        crossfill:
            enabled: true
            host: 127.0.0.1      # default: ipaddress

        # The sim's trim positions to TRIMP, TRIMR and TRIMY (TRIMSRC1), on
        # without this block. See fixgw.plugins.xplane.trim.
        trim:
            enabled: false

        # The fix quality reported with the position (VNAV4), on without
        # this block: a 3-D fix, 15 m and 20 m protection levels, and the
        # height above the ellipsoid. Set a field to start degraded; X-Plane's
        # GPS failure degrades it in flight. See fixgw.plugins.xplane.fixq.
        fix_quality:
            vpl_ft: 200

Not a setting: while ``GPSSRC`` is 0 the plugin sets X-Plane's
``override_gps`` and writes the flight plan engine's ``FPLCRS`` and ``FPLCDI``
into X-Plane's GPS, so X-Plane's autopilot in NAV flies the glass's needle
(XPSTEER1). See fixgw.plugins.xplane.steer.

Legacy ``idxN: KEY1,KEY2,...`` entries at the top level are still
honoured and treated as ``send`` mappings (matching the old plugin's
behaviour).

One key, one writer: this plugin refuses to start when the ``demo`` plugin
is also loaded, because both write attitude, air data and position and
fix-gateway has no arbitration between them. (``fgfs`` refuses to start
beside this plugin, so that pair is already covered from the other side.)
The ``sdr_vor`` plugin refuses to start when this plugin writes any of its
NAV slot's keys (``written_keys``), so that pair is covered from that side.
Inside the plugin, a key mapped both by a ``recv`` slot and under
``datarefs`` keeps the dataref; the slot is ignored, with a warning.
"""
import threading
import time
import socket
import select
import struct
import sys

import fixgw.plugin as plugin
from fixgw import position
from fixgw.fuel_tanks import UsableFuel
from fixgw.plugins.xplane.adapter import Entry, OwnThread, udp
from fixgw.plugins.xplane.adf import Adf
from fixgw.plugins.xplane.apoff import ApOff
from fixgw.plugins.xplane.audio import Audio, audio_enabled
from fixgw.plugins.xplane.autopilot import Autopilot
from fixgw.plugins.xplane.com import Com
from fixgw.plugins.xplane.crossfill import Crossfill
from fixgw.plugins.xplane.fixq import FixQuality
from fixgw.plugins.xplane.nav import Nav
from fixgw.plugins.xplane.steer import Steer
from fixgw.plugins.xplane.trim import Trim
from fixgw.plugins.xplane.xpdr import Xpdr

# Plugins that write the same flight keys. Loading one of them alongside this
# plugin gives each key two writers, and the last write silently wins.
CONFLICTING_MODULES = ("fixgw.plugins.demo",)

# The adapters, in the order the loop feeds, publishes, polls and closes them
# (fixgw.plugins.xplane.adapter). Each is off unless its config block asks.
ADAPTERS = [
    # X-Plane as the autopilot source (AFC2): requests to sim commands, state
    # and flight director back from its own RREF subscriptions.
    Entry("autopilot", udp(Autopilot)),
    # X-Plane's own autopilot and flight director kept off while ours is
    # engaged (XPAPOFF1). Baseline, no setting; never built with X-Plane as
    # the autopilot source, so after that entry. A targets-only autopilot
    # adapter (commands: false, XPSYNC1) is not the source.
    Entry("ap_off", lambda thread, block: ApOff(
        thread.parent, thread._send_packet,
        source=thread.autopilot is not None and thread.autopilot.commands),
        wanted=lambda block: True),
    # X-Plane as the ADF receiver (ADF1): the bearing with its flags, the
    # mode, and the frequency both ways.
    Entry("adf", udp(Adf)),
    # X-Plane as the COM radios (TESS6): both frequencies to the bus, and the
    # pilot's tune and swap requests to the sim.
    Entry("com", udp(Com)),
    # X-Plane as the NAV radios (NAVR1): both frequencies and the received
    # ident to the bus, and the pilot's tune and swap requests to the sim.
    Entry("nav", udp(Nav)),
    # X-Plane as the transponder (XPDR1): code, mode, reply, IDENT and
    # flight ID to the bus, and the pilot's XPDRCMD requests to the sim.
    Entry("xpdr", udp(Xpdr)),
    # X-Plane as the audio panel's mixer (AUD1): the audio plugin's state for
    # stations 1 and 2 to the sim's audio panels, read back for AUDACK. With
    # no enabled: of its own, it follows a top-level audio_mixer: xplane in
    # preferences.yaml.custom, where config-pull writes it.
    Entry("audio", udp(Audio),
          wanted=lambda block: audio_enabled(block, plugin.preferences)),
    # The loaded flight plan to X-Plane's navigator (FPLX4), over the in-sim
    # plugin's TCP channel, on a thread of its own.
    Entry("crossfill", lambda thread, block: OwnThread(
        Crossfill(thread.parent, block, host=thread.xplane_ip))),
    # X-Plane's autopilot flies our engine's needle while GPSSRC is 0
    # (XPSTEER1): override_gps, with FPLCRS and FPLCDI written at the RREF
    # rate. Baseline, no setting: GPSSRC is the pilot's switch.
    Entry("steer", lambda thread, block: Steer(
        thread.parent, thread._send_packet, rate_hz=thread.dataref_hz),
        wanted=lambda block: True),
    # The sim's elevator, aileron and rudder trim positions to TRIMP, TRIMR
    # and TRIMY (TRIMSRC1). On unless its block says enabled: false.
    Entry("trim", udp(Trim),
          wanted=lambda block: block.get("enabled", True) is not False),
    # The fix type, ellipsoid height and protection levels a WAAS receiver
    # would send with the position (VNAV4), so approaches get their vertical
    # levels. On unless its block says enabled: false.
    Entry("fix_quality", udp(FixQuality),
          wanted=lambda block: block.get("enabled", True) is not False),
]


# X-Plane packet framing.
HEADER = b"DATA"
HEADER_LEN = 5                 # "DATA" + one reserved byte
ROW_SIZE = 36                  # i32 index + 8 * f32
SLOTS_PER_ROW = 8

# Named-dataref (RREF) subscription support. Some values pyEfis needs are not
# in the indexed "Data Output" rows (notably nav-radio OBS course / deflection
# for the HSI). RREF lets us request specific datarefs by name; X-Plane streams
# them back as (int index, float value) pairs under a "RREF" header. We assign
# each configured dataref a request index from RREF_BASE and map the echoed
# index back to a FIX key. Protocol mirrors the proven MAOS-FCS xplane_bridge.
RREF_HEADER = b"RREF"
RREF_BASE = 1000               # first request index (X-Plane echoes it back)
# Smallest normal float32. X-Plane can send a not-received nav deflection as a
# subnormal (seen: bits 0x80000004, fix-gateway#20); no real dataref value lives
# below this, so the ingest flushes it to a clean 0.0. Cosmetic only -- it keeps
# the value from looking like data, it does not say the signal is invalid.
FLT32_MIN_NORMAL = 1.1754943508222875e-38

# TALT, the SVS camera height, is written by every position source
# (TALTSRC1, AER-6458). Installs keep the xplane.yaml they copied, and one
# from before that change maps LAT but not TALT, so the plugin subscribes the
# sim's elevation for it rather than leave the SVS unavailable.
TALT_DATAREF = ("sim/flightmodel/position/elevation", 3.28084)

# DREF: write a named dataref back to X-Plane. Packet is "DREF" + null + a
# 4-byte float value + the 500-byte null-padded dataref path (509 bytes total).
# Lets a FIX key drive a sim control (e.g. the EFIS nav-source selector setting
# X-Plane's HSI source so the native autopilot follows). Same UDP socket / dest
# as RREF, so it needs no extra reachability beyond the proven read path.
DREF_HEADER = b"DREF"

# RPOS: the sim's own position message (XPPOS1, fix-gateway#793). A request is
# "RPOS" + null + the rate in Hz as a null-padded string ("0" stops it); the
# reply goes to the sender's address and port, as RREF's does. The reply is a
# 5-byte header (X-Plane 12 sends "RPOS4") and then longitude, latitude and
# elevation (m MSL) as doubles, followed by height above ground, pitch, true
# heading, roll, the velocity east, up and south, and the three body rates as
# floats. A DATA row or a dataref carries latitude and longitude as float32,
# on a grid of 0.42 m north-south and about 0.7 m east-west in the contiguous
# US; RPOS carries them in double precision.
RPOS_HEADER = b"RPOS"
RPOS_REPLY = struct.Struct("<ddd10f")
FEET_PER_METRE = 1.0 / 0.3048
# X-Plane keeps one RPOS stream: the latest request takes it from whoever had
# it, and a rate-0 request from anyone stops it (measured on X-Plane 12,
# 2026-12-28, AER-9189). With the sim still talking, RPOS silent this long
# means another program on the same X-Plane took or stopped it.
RPOS_SILENCE = 2.0
# The position slot keys RPOS writes, by the field they come from.
RPOS_FIELDS = (("LAT", 1), ("LONG", 0), ("TALT", 2))

# A gap this long in the sim's stream means it went away and came back (a
# flight reload, a restart, a pause); the writes go out again at once rather
# than waiting for the next re-assert.
RECONNECT_SILENCE = 1.0

# X-Plane's "no value" sentinel float (negative NaN-ish). Lifted from
# the original plugin so existing X-Plane UI / aircraft code that
# checks for "this slot intentionally not sent" still works.
NO_VALUE = b"\x00\xc0\x79\xc4"

# X-Plane fills disabled slots in a data row with -999.0. Writing that
# value into the FIX database would publish a bogus reading downstream
# (e.g. MAGVAR=-999 silently turning HEAD into HEAD+999 wherever it's
# used as a true-heading correction). Anything magnitude-comparable
# to the sentinel is treated as "no data" and skipped.
NO_VALUE_SENTINEL = -999.0
NO_VALUE_TOL = 0.5


def _normalise_slot(value):
    """Return the FIX key for a slot, or None when it should be skipped."""
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("_", "x"):
        return None
    return s.upper()


def _parse_slot_list(value):
    """Accept either a YAML list or the legacy comma-separated string."""
    if isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = [s for s in str(value).split(",")]
    items = (items + [None] * SLOTS_PER_ROW)[:SLOTS_PER_ROW]
    return [_normalise_slot(s) for s in items]


def _build_index_map(spec):
    """Turn a {idx: slot_list} dict (with int or str keys) into
    {int: [8 keys or None]}."""
    out = {}
    if not isinstance(spec, dict):
        return out
    for raw_key, raw_val in spec.items():
        try:
            idx = int(raw_key)
        except (TypeError, ValueError):
            continue
        out[idx] = _parse_slot_list(raw_val)
    return out


def _build_dataref_map(spec):
    """Turn a ``{FIX_KEY: dataref}`` (or ``{FIX_KEY: [dataref, scale]}``) dict
    into ``{rref_index: (key, dataref, scale)}`` with sequential request
    indices. ``scale`` multiplies the raw dataref value before it's written to
    FIX (e.g. nav deflection dots +/-2.5 -> HSI +/-1 needs scale 0.4).

    ``scale`` may instead be a ``{code: value}`` dict, for an enumerated
    dataref whose X-Plane codes are not the FIX key's: the rounded raw value
    is looked up and an unlisted code writes 0 (e.g. X-Plane's nav_type
    3=VOR, 4=ILS, 5=LOC onto NAV1TYPE's 1=VOR, 2=LOC).

    ``[dataref, scale, offset]`` writes ``value * scale + offset``, for a unit
    with a different zero (degF to degC is ``[dref, 0.555556, -17.7778]``).
    The scale slot then holds the pair ``(scale, offset)``; the one- and
    two-element forms keep a bare float."""
    out = {}
    if not isinstance(spec, dict):
        return out
    idx = RREF_BASE
    for raw_key, raw_val in spec.items():
        key = _normalise_slot(raw_key)
        if key is None:
            continue
        if isinstance(raw_val, (list, tuple)):
            dref = str(raw_val[0]).strip()
            if len(raw_val) > 1 and isinstance(raw_val[1], dict):
                scale = {int(k): float(v) for k, v in raw_val[1].items()}
            elif len(raw_val) > 2:
                scale = (float(raw_val[1]), float(raw_val[2]))
            else:
                scale = float(raw_val[1]) if len(raw_val) > 1 else 1.0
        else:
            dref, scale = str(raw_val).strip(), 1.0
        if not dref:
            continue
        out[idx] = (key, dref, scale)
        idx += 1
    return out


def _build_dref_writes(spec):
    """Turn ``dataref_writes`` (``{FIX_KEY: dataref}`` or ``{FIX_KEY:
    [dataref, {code: value}]}``) into ``{key: (dataref, table)}``. The table
    is the integration's encoding of an index key, as in ``datarefs``: the
    rounded FIX value is looked up and the table's value is sent; a code it
    does not list sends nothing. ``table`` is None for a plain value."""
    out = {}
    if not isinstance(spec, dict):
        return out
    for key, raw_val in spec.items():
        table = None
        if isinstance(raw_val, (list, tuple)):
            dref = str(raw_val[0]).strip()
            if len(raw_val) > 1 and isinstance(raw_val[1], dict):
                table = {int(k): float(v) for k, v in raw_val[1].items()}
        else:
            dref = str(raw_val).strip()
        if dref:
            out[key] = (dref, table)
    return out


# Edited xplane.yaml files from before PROV3 (fix-gateway#320) send the
# retired XPHSISRC, compute's remap of NAVSRC; this is the table that replaced
# it (0=NAV1, 1=NAV2, 2=GPS, and GPS2 onto X-Plane's one GPS).
HSI_SOURCE_TABLE = {0: 0.0, 1: 1.0, 2: 2.0, 3: 2.0}


def _legacy_send_map(config):
    """Top-level ``idxN`` entries in the legacy schema meant "send to
    X-Plane at index N". Promote them into the new send_map shape."""
    legacy = {}
    for k, v in config.items():
        ks = str(k)
        if ks.lower().startswith("idx") and ks[3:].isdigit():
            legacy[int(ks[3:])] = v
    return _build_index_map(legacy)


class MainThread(threading.Thread):
    def __init__(self, parent):
        super().__init__()
        self.getout = False
        self.parent = parent
        self.log = parent.log
        cfg = parent.config

        self.xplane_ip = cfg.get("ipaddress", "127.0.0.1")
        self.udp_in = int(cfg.get("udp_in", 49001))
        # X-Plane's "port we receive on" -- where DATA writes and RREF/DREF
        # requests must be sent. Default 49000 is X-Plane's legacy receiver;
        # the modern port (default 49010) does NOT accept the RREF protocol.
        self.udp_out = int(cfg.get("udp_out", 49000))
        self.send_interval = float(cfg.get("send_interval", 0.1))

        self.recv_map = _build_index_map(cfg.get("recv", {}))
        self.send_map = _build_index_map(cfg.get("send", {}))
        if not self.send_map:
            self.send_map = _legacy_send_map(cfg)

        # Named-dataref (RREF) subscriptions: {rref_index: (key, dataref, scale)}.
        self.dataref_map = _build_dataref_map(cfg.get("datarefs", {}))
        self._redirect_position()
        self._drop_doubled_slots()
        # RPOS rate (Hz); 0, the default, leaves position to the rows and
        # datarefs. On, it writes position slot 1's LAT, LONG and TALT.
        self.rpos_hz = float(cfg.get("rpos_hz", 0) or 0)
        self.rpos_slot = 1 if self.rpos_hz > 0 else None
        self._drop_rpos_paths()
        self._ensure_talt()
        self.dataref_hz = int(cfg.get("dataref_hz", 10))
        # X-Plane's fuel_quantity[n] is the tank's contents; FUELQn reads
        # usable fuel, so the profile's unusable fuel comes off (FUELT2).
        self.usable_fuel = UsableFuel.from_config(cfg.get("tank_unusable"), self.log)
        # FIX -> X-Plane named-dataref writes: {fix_key: (dataref, table)}.
        # Sent (DREF) when the FIX value changes, so a slow setpoint like the
        # HSI source isn't blasted at the loop rate, and re-asserted with the
        # RREF re-subscribe and on reconnect: anything that moves the sim's
        # copy afterwards (a flight reload, a cockpit click, a lost packet)
        # would otherwise leave the sim and the bus disagreeing until the next
        # change on the bus (XPW1).
        self.dref_writes = _build_dref_writes(cfg.get("dataref_writes", {}))
        self._redirect_hsi_source()
        self._dref_last = {}
        self._dref_unlisted = set()
        self._last_rx = None
        self._rpos_rx = None          # monotonic time of the last RPOS reply
        self._rpos_since = None       # when RPOS was first requested
        self._rpos_quiet = False      # said once per silence
        # Re-send subscriptions every rref_resubscribe seconds so they survive
        # an X-Plane (re)start or a lost subscribe packet. X-Plane treats a
        # repeat subscription to the same index as a no-op. Kept unconditional
        # rather than gated on silence: one lost subscribe packet leaves one
        # dataref dark while the rest stream, which silence never detects.
        self.rref_resubscribe = float(cfg.get("rref_resubscribe", 5.0))

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", self.udp_in))
        self.sock.setblocking(False)
        # close() idempotency guard. Mirrors upstream's plugin lifecycle:
        # Plugin.stop() calls thread.close() after the join.
        self.sock_closed = False
        # datarefs keys held old while an adapter masks their dataref (the GPS
        # steering's echo); each is written again, old cleared, once unmasked.
        self._masked = set()

        # The enabled adapters, by config block name, in ADAPTERS order. Each
        # is also the attribute of that name (self.nav), None while off.
        self.adapters = {}
        for entry in ADAPTERS:
            if hasattr(self, entry.name):
                raise ValueError(
                    "xplane: adapter name {!r} is taken".format(entry.name))
            adapter = entry.build(self, cfg)
            setattr(self, entry.name, adapter)
            if adapter is not None:
                self.adapters[entry.name] = adapter
                self._drop_claimed_rows(entry.name, adapter.claimed_keys())
        # NAV on GPS has a signal while X-Plane's autopilot flies our needle,
        # whatever X-Plane's own navigator holds (XPNAV1).
        autopilot = self.adapters.get("autopilot")
        steering = self.adapters.get("steer")
        if autopilot is not None and steering is not None:
            autopilot.gps_steered = lambda: steering.steering
        # The in-sim plugin clears override_gps if a link that said we steer
        # goes silent (XPSTEER2).
        link = self.adapters.get("crossfill")
        if link is not None and steering is not None:
            link.inner.steering = lambda: steering.steering

        self.log.info(
            "xplane: listening udp:%d, dest %s:%d; recv indices=%s, send indices=%s",
            self.udp_in, self.xplane_ip, self.udp_out,
            sorted(self.recv_map.keys()), sorted(self.send_map.keys()))

    def _drop_doubled_slots(self):
        """A key mapped by a data row slot and by a dataref has one path: the
        dataref (XPDUP1, fix-gateway#553). Both streams arrive at about 20 Hz
        and take turns writing the key, and a slot need not carry the
        dataref's quantity: row 17's pitch is true_theta, against the local
        vertical, where theta is in the sim's flat frame, up to a few tenths
        of a degree away. Alternating the two made the ADI flicker."""
        drefs = {key: dref for key, dref, _scale in self.dataref_map.values()}
        dropped = []
        for index, slots in self.recv_map.items():
            for slot_i, key in enumerate(slots):
                if key in drefs:
                    slots[slot_i] = None
                    dropped.append("{} (row {} slot {}; datarefs: {})".format(
                        key, index, slot_i, drefs[key]))
        if dropped:
            # One line: the log's repeat filter folds a burst of warnings
            # into "suppressed N repeats" of the last, losing the names.
            self.log.warning(
                "xplane: recv: slots ignored, their keys are read by dataref: "
                "%s", ", ".join(dropped))

    def rpos_keys(self):
        """The keys RPOS writes, by the field they come from: ``{key:
        field}``, empty while RPOS is off."""
        if self.rpos_slot is None:
            return {}
        return {position.slot_key(self.rpos_slot, name): field
                for name, field in RPOS_FIELDS}

    def _drop_rpos_paths(self):
        """A key RPOS writes has one path, RPOS (XPDUP1 again): a row slot or
        dataref that also names it would put the float32 grid back between
        the double-precision fixes. Said in one warning, as for a slot a
        dataref reads; the shipped config keeps row 20 and the elevation
        dataref for an install that turns RPOS off, so it says it too."""
        keys = self.rpos_keys()
        if not keys:
            return
        dropped = []
        for index, slots in self.recv_map.items():
            for slot_i, key in enumerate(slots):
                if key in keys:
                    slots[slot_i] = None
                    dropped.append("{} (row {} slot {})".format(key, index, slot_i))
        for index, (key, dref, _scale) in list(self.dataref_map.items()):
            if key in keys:
                del self.dataref_map[index]
                dropped.append("{} (datarefs: {})".format(key, dref))
        if dropped:
            self.log.warning(
                "xplane: position from RPOS at %g Hz; not also written from "
                "%s", self.rpos_hz, ", ".join(dropped))

    def _redirect_position(self):
        """The sim writes position into a slot, GPS1LAT and the rest, which
        compute's position select copies into LAT and LONG (SRC5a). A map
        edited before the slots existed still names LAT: it is written to
        slot 1, said once, so the install keeps its position."""
        moved = []
        for slots in self.recv_map.values():
            for slot_i, key in enumerate(slots):
                if key in position.GROUP:
                    slots[slot_i] = position.slot_key(1, key)
                    moved.append(key)
        for index, (key, dref, scale) in list(self.dataref_map.items()):
            if key in position.GROUP:
                self.dataref_map[index] = (position.slot_key(1, key), dref, scale)
                moved.append(key)
        if moved:
            self.log.warning(
                "xplane: recv/datarefs name %s, which only compute's position "
                "select writes; written to position slot 1 instead (GPS1LAT and "
                "the rest). Rename them in xplane.yaml (doc/position_source.md)",
                ", ".join(sorted(set(moved))))

    def _redirect_hsi_source(self):
        """XPHSISRC left the database (PROV3): X-Plane's HSI source numbering
        is this provider's encoding of NAVSRC, not a bus key. A map edited
        before then still sends XPHSISRC: it sends NAVSRC through the table
        instead, said once, so the sim's HSI keeps following the EFIS."""
        if "XPHSISRC" not in self.dref_writes:
            return
        dref, _table = self.dref_writes.pop("XPHSISRC")
        if "NAVSRC" in self.dref_writes:
            return
        self.dref_writes["NAVSRC"] = (dref, dict(HSI_SOURCE_TABLE))
        self.log.warning(
            "xplane: dataref_writes names XPHSISRC, which is retired; NAVSRC "
            "is sent to %s through the HSI source table instead. Rename it in "
            "xplane.yaml (doc/plugins/xplane.rst)", dref)

    def position_slots(self):
        """The position slots the maps and RPOS write, by the slot keys they
        name."""
        keys = {key for key, _dref, _scale in self.dataref_map.values()}
        keys.update(self.rpos_keys())
        for slots in self.recv_map.values():
            keys.update(key for key in slots if key)
        return sorted({n for n in range(1, position.SLOTS + 1)
                       if keys & set(position.slot_keys(n).values())})

    def drop_slot(self, n):
        """Write nothing to slot ``n``: another source holds it."""
        keys = set(position.slot_keys(n).values())
        if self.rpos_slot == n:
            self.rpos_slot = None
        for slots in self.recv_map.values():
            for slot_i, key in enumerate(slots):
                if key in keys:
                    slots[slot_i] = None
        for index, (key, _dref, _scale) in list(self.dataref_map.items()):
            if key in keys:
                del self.dataref_map[index]

    def _ensure_talt(self):
        """Subscribe the sim's elevation for a slot's TALT when the config
        maps the slot's LAT but nothing to its TALT, so position and its
        height arrive together."""
        mapped = {key for key, _dref, _scale in self.dataref_map.values()}
        mapped.update(self.rpos_keys())
        for slots in self.recv_map.values():
            mapped.update(key for key in slots if key)
        for n in range(1, position.SLOTS + 1):
            lat, talt = position.slot_key(n, "LAT"), position.slot_key(n, "TALT")
            if lat not in mapped or talt in mapped:
                continue
            index = max(self.dataref_map, default=RREF_BASE - 1) + 1
            self.dataref_map[index] = (talt,) + TALT_DATAREF
            self.log.info(
                "xplane: config maps %s but not %s; subscribing %s for it",
                lat, talt, TALT_DATAREF[0])

    def written_keys(self):
        """The keys written from the data rows, the datarefs and the adapters
        that write keys another source may share (the NAV radios): every path
        a NAV slot key can arrive by."""
        keys = {key for key, _dref, _scale in self.dataref_map.values()}
        keys.update(self.rpos_keys())
        for slots in self.recv_map.values():
            keys.update(key for key in slots if key)
        for adapter in self.adapters.values():
            keys.update(adapter.written_keys())
        return keys

    def _drop_claimed_rows(self, name, claimed):
        """The adapter keeps these keys in step both ways (the autopilot's
        targets). A plain read of one would copy a reply in flight over the
        pilot's change, and a plain write would send it back to the sim, so
        a claimed key has one path."""
        for index, (key, dref, _scale) in list(self.dataref_map.items()):
            if key in claimed:
                del self.dataref_map[index]
                self.log.warning(
                    "xplane: datarefs: %s (%s) ignored: the %s adapter "
                    "keeps %s in step with the sim", key, dref, name, key)
        for key in [k for k in self.dref_writes if k in claimed]:
            del self.dref_writes[key]
            self.log.warning(
                "xplane: dataref_writes: %s ignored: the %s adapter "
                "keeps %s in step with the sim", key, name, key)

    # ------------------------------------------------------------------
    # X-Plane -> FIX
    # ------------------------------------------------------------------
    def writedata(self, index, values):
        slots = self.recv_map.get(index)
        if not slots:
            self.log.debug("xplane: unmapped index %d", index)
            return
        for slot_i, key in enumerate(slots):
            if key is None or slot_i >= len(values):
                continue
            v = float(values[slot_i])
            # Skip X-Plane's "this slot is disabled" sentinel — don't
            # let -999 reach the FIX database where it would corrupt
            # any downstream consumer that takes the value at face
            # value (e.g. ``HEAD - MAGVAR`` for true-heading correction).
            if abs(v - NO_VALUE_SENTINEL) < NO_VALUE_TOL:
                continue
            try:
                self.parent.db_write(key, self.usable_fuel.convert(key, v))
            except Exception as e:
                self.log.warning(
                    "xplane: db_write %s=%r failed (%s)", key, v, e)

    def _ingest_packet(self, data):
        if len(data) < HEADER_LEN or data[:4] != HEADER:
            self.log.error("xplane: bad header on packet length %d", len(data))
            return
        body = data[HEADER_LEN:]
        if len(body) % ROW_SIZE != 0:
            self.log.error(
                "xplane: bad packet length %d (body %d, row %d)",
                len(data), len(body), ROW_SIZE)
            return
        for r in range(len(body) // ROW_SIZE):
            base = r * ROW_SIZE
            idx = struct.unpack_from("<i", body, base)[0]
            slots = struct.unpack_from("<8f", body, base + 4)
            self.writedata(idx, list(slots))

    # ------------------------------------------------------------------
    # X-Plane named-dataref (RREF) subscriptions
    # ------------------------------------------------------------------
    def _send_rref(self, freq, index, dref):
        """Subscribe (freq>0, Hz) or cancel (freq=0) one dataref.

        The dataref string MUST be packed into a fixed 400-byte field
        (``<4sxii400s`` = "RREF" + pad byte + int freq + int index + 400-byte
        dref). X-Plane silently ignores requests where the dref field is the
        wrong length -- it answers with index 0 / value 0 instead of echoing
        the request index, so a short ``dref + b"\\x00"`` looks like it works
        (a reply arrives) but never carries the value. Verified against
        X-Plane 12's legacy UDP receiver."""
        packet = struct.pack(
            "<4sxii400s", RREF_HEADER, int(freq), int(index), dref.encode("ascii"))
        try:
            self.sock.sendto(packet, (self.xplane_ip, self.udp_out))
        except OSError as e:
            self.log.warning("xplane: RREF subscribe send failed (%s)", e)

    def subscriptions(self):
        """Every (index, dataref) pair to subscribe: the datarefs, then each
        adapter's."""
        subs = [(index, dref)
                for index, (_key, dref, _scale) in self.dataref_map.items()]
        for adapter in self.adapters.values():
            subs.extend(adapter.subscriptions())
        return subs

    def subscribe_datarefs(self, freq):
        for index, dref in self.subscriptions():
            self._send_rref(freq, index, dref)

    # ------------------------------------------------------------------
    # X-Plane position (RPOS)
    # ------------------------------------------------------------------
    def send_rpos(self, freq):
        """Request RPOS at ``freq`` Hz, or stop it with 0."""
        packet = struct.pack(
            "<4sx10s", RPOS_HEADER, "{:g}".format(freq).encode("ascii"))
        try:
            self.sock.sendto(packet, (self.xplane_ip, self.udp_out))
        except OSError as e:
            self.log.warning("xplane: RPOS request send failed (%s)", e)

    def _ingest_rpos(self, data):
        if self.rpos_slot is None:
            return
        if len(data) < HEADER_LEN + RPOS_REPLY.size:
            self.log.error("xplane: short RPOS packet, length %d", len(data))
            return
        self._rpos_rx = time.monotonic()
        if self._rpos_quiet:
            self._rpos_quiet = False
            self.log.warning("xplane: RPOS position is back")
        fields = RPOS_REPLY.unpack_from(data, HEADER_LEN)
        for key, field in self.rpos_keys().items():
            value = fields[field]
            if field == 2:
                value *= FEET_PER_METRE
            try:
                self.parent.db_write(key, value)
            except Exception as e:
                self.log.warning("xplane: db_write %s=%r failed (%s)", key, value, e)

    def heard(self, now):
        """A packet from the sim. After a silence the sim is (back) up: the
        dataref writes go out again, and RPOS is asked for at once and timed
        from now. X-Plane forgets the request when it restarts, and the
        silence before the sim came up is not RPOS's (2026-12-28 on the bench:
        "no RPOS position for 50 s" on the sim's first packet, then "back")."""
        if self._last_rx is None or now - self._last_rx > RECONNECT_SILENCE:
            self.reassert_drefs()
            if self.rpos_slot is not None and self._rpos_since is not None:
                self.send_rpos(self.rpos_hz)
                self._rpos_since = now
        self._last_rx = now

    def check_rpos(self, now):
        """Say once when RPOS has gone silent while the sim still sends the
        rest: another program on this X-Plane took the stream or stopped it.
        GPS1LAT and the rest go old until this plugin's next re-request."""
        if self.rpos_slot is None or self._rpos_since is None or self._rpos_quiet:
            return
        if self._last_rx is None or now - self._last_rx > RPOS_SILENCE:
            return                   # the sim is silent too: not RPOS's doing
        heard = max(t for t in (self._rpos_rx, self._rpos_since) if t is not None)
        if now - heard > RPOS_SILENCE:
            self._rpos_quiet = True
            self.log.warning(
                "xplane: no RPOS position for %.0f s while X-Plane still sends "
                "its other data. X-Plane keeps one RPOS stream: another program "
                "on it (a second fixgw with rpos_hz set) has taken it or "
                "stopped it. Set rpos_hz in one gateway per X-Plane",
                now - heard)

    def _send_packet(self, packet):
        """The UDP adapters' CMND and DREF packets, to X-Plane."""
        try:
            self.sock.sendto(packet, (self.xplane_ip, self.udp_out))
        except OSError as e:
            self.log.warning("xplane: adapter send failed (%s)", e)

    def _mask(self, key, dref):
        """True when an adapter masks ``dref`` (the GPS steering's echo): the
        key is held old and not written."""
        if not any(adapter.masks(dref) for adapter in self.adapters.values()):
            return False
        if key not in self._masked:
            self._masked.add(key)
            try:
                self.parent.db_get_item(key).old = True
            except KeyError:
                pass                # db_write would have failed on it too
        return True

    def _unmask(self, key):
        """After the first write once the mask lifts, clear the old flag: a
        write ends only the expiry, not the writer's own flag."""
        if key in self._masked:
            self._masked.discard(key)
            try:
                self.parent.db_get_item(key).old = False
            except KeyError:
                pass

    def _ingest_rref(self, data):
        # "RREF," 5-byte header, then N x (int32 index, float32 value).
        payload = data[5:]
        offset = 0
        adapters = list(self.adapters.values())
        seen = [False] * len(adapters)
        while offset + 8 <= len(payload):
            index, value = struct.unpack_from("<If", payload, offset)
            offset += 8
            taken = next((i for i, adapter in enumerate(adapters)
                          if adapter.feed(index, value)), None)
            if taken is not None:
                seen[taken] = True
                continue
            entry = self.dataref_map.get(index)
            if entry is None:
                continue
            key, dref, scale = entry
            if self._mask(key, dref):
                continue
            if isinstance(scale, dict):
                try:
                    self.parent.db_write(key, scale.get(int(round(value)), 0.0))
                except Exception as e:
                    self.log.warning("xplane: db_write %s failed (%s)", key, e)
                self._unmask(key)
                continue
            add = 0.0
            if isinstance(scale, tuple):
                scale, add = scale
            # Flush before scaling: a subnormal (or -0.0) times a negative
            # scale would otherwise land as -0.0 or a signed ~1e-45.
            if abs(value) < FLT32_MIN_NORMAL:
                value = 0.0
                scale = 1.0
            try:
                self.parent.db_write(
                    key, self.usable_fuel.convert(key, float(value) * scale + add))
            except Exception as e:
                self.log.warning("xplane: db_write %s failed (%s)", key, e)
            self._unmask(key)
        # Guarded like the writes above (XPPUBGUARD1): one bad value in an
        # adapter's datarefs (a NaN the adapter rounds) must not end this
        # thread, nor stop the adapters after it.  One call site, so the
        # gateway's log rate limit (BRF54) holds a flood of these to a few
        # lines a second.
        for name, adapter, took in zip(self.adapters, adapters, seen):
            if took:
                try:
                    adapter.publish()
                except Exception as e:
                    self.log.warning("xplane: %s publish failed (%r)", name, e)

    # ------------------------------------------------------------------
    # FIX -> X-Plane
    # ------------------------------------------------------------------
    def senddata(self):
        for index, slots in self.send_map.items():
            buf = HEADER + b"\x00" + struct.pack("<i", int(index))
            for slot_i in range(SLOTS_PER_ROW):
                key = slots[slot_i] if slot_i < len(slots) else None
                if key is None:
                    buf += NO_VALUE
                else:
                    try:
                        v = float(self.parent.db_read(key)[0])
                    except (TypeError, IndexError, ValueError):
                        # db_read can return a scalar in some plugin builds —
                        # accept that too.
                        try:
                            v = float(self.parent.db_read(key))
                        except Exception:
                            v = 0.0
                    except Exception:
                        v = 0.0
                    buf += struct.pack("<f", v)
            try:
                self.sock.sendto(buf, (self.xplane_ip, self.udp_out))
            except OSError as e:
                self.log.warning("xplane: sendto failed (%s)", e)

    def reassert_drefs(self):
        """Send every dataref_writes value again on the next senddref()."""
        self._dref_last.clear()

    def senddref(self):
        for key, (dref, table) in self.dref_writes.items():
            try:
                v = float(self.parent.db_read(key)[0])
            except (TypeError, IndexError, ValueError):
                try:
                    v = float(self.parent.db_read(key))
                except Exception:
                    continue
            except Exception:
                continue
            if table is not None:
                code = int(round(v))
                if code not in table:
                    if (key, code) not in self._dref_unlisted:
                        self._dref_unlisted.add((key, code))
                        self.log.warning(
                            "xplane: dataref_writes: %s = %d is not in its "
                            "table; %s not sent", key, code, dref)
                    continue
                v = table[code]
            if self._dref_last.get(key) == v:
                continue          # only transmit on change
            self._dref_last[key] = v
            packet = struct.pack(
                "<4sxf500s", DREF_HEADER, v, dref.encode("ascii"))
            try:
                self.sock.sendto(packet, (self.xplane_ip, self.udp_out))
            except OSError as e:
                self.log.warning("xplane: DREF %s failed (%s)", dref, e)

    # ------------------------------------------------------------------
    # Loop
    # ------------------------------------------------------------------
    def run(self):
        for adapter in self.adapters.values():
            adapter.start()
        subscribing = bool(self.subscriptions())
        if subscribing:
            self.subscribe_datarefs(self.dataref_hz)
        # X-Plane forgets the RPOS request when it restarts, as it does RREF.
        positioning = self.rpos_slot is not None
        if positioning:
            self.send_rpos(self.rpos_hz)
            self._rpos_since = time.monotonic()
        resending = subscribing or positioning or bool(self.dref_writes)
        # Wall clock, not loop passes: every received packet is a pass, so a
        # pass count shrinks the interval as the link gets busier.
        next_resub = time.monotonic() + self.rref_resubscribe
        while not self.getout:
            ready, _, _ = select.select(
                [self.sock], [], [], self.send_interval)
            if ready:
                try:
                    data, _addr = self.sock.recvfrom(4096)
                except OSError as e:
                    self.log.warning("xplane: recv error (%s)", e)
                    continue
                self.heard(time.monotonic())
                if data[:4] == HEADER:          # "DATA" — indexed rows
                    self._ingest_packet(data)
                elif data[:4] == RREF_HEADER:   # "RREF" — subscribed datarefs
                    self._ingest_rref(data)
                elif data[:4] == RPOS_HEADER:   # "RPOS" — position, doubles
                    self._ingest_rpos(data)
            if positioning:
                self.check_rpos(time.monotonic())
            if self.send_map:
                self.senddata()
            if self.dref_writes:
                self.senddref()
            for adapter in self.adapters.values():
                adapter.poll()
            if resending and time.monotonic() >= next_resub:
                if subscribing:
                    self.subscribe_datarefs(self.dataref_hz)   # survive X-Plane restart
                if positioning:
                    self.send_rpos(self.rpos_hz)
                self.reassert_drefs()     # sent on the next pass
                next_resub = time.monotonic() + self.rref_resubscribe

    def stop(self):
        self.getout = True
        for adapter in self.adapters.values():
            adapter.stop()
        if self.subscriptions() and not self.sock_closed:
            try:
                self.subscribe_datarefs(0)   # freq 0 cancels the subscriptions
            except Exception:
                pass
        if self.rpos_slot is not None and not self.sock_closed:
            self.send_rpos(0)
        try:
            self.sock.close()
        except Exception:
            pass

    def close(self):
        for adapter in self.adapters.values():
            adapter.close()
        if not self.sock_closed:
            self.sock.close()
            self.sock_closed = True


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super().__init__(name, config, config_meta)
        self.thread = MainThread(self)

    def conflicting_plugins(self):
        """Names of other loaded plugins that write the same flight keys."""
        server = sys.modules.get("fixgw.server")
        loaded = getattr(server, "plugins", None) or {}
        return sorted(
            name for name, p in loaded.items()
            if p is not self and type(p).__module__ in CONFLICTING_MODULES)

    def written_keys(self):
        """Keys this plugin writes that another source may share; the
        sdr_vor plugin checks its NAV slot against them at start."""
        return self.thread.written_keys()

    def run(self):
        conflicts = self.conflicting_plugins()
        if conflicts:
            msg = ("xplane: not starting: {} also loaded and writes the same "
                   "keys. Enable one simulator source at a time.".format(
                       ", ".join(conflicts)))
            self.log.critical(msg)
            self.thread.close()             # release udp_in
            raise plugin.PluginFail(msg)
        # Each position slot the maps write is taken for the process; one
        # another source holds is not written (SRC5a).
        self.slots = []
        for n in self.thread.position_slots():
            refused = position.open_slot(self, self.name, n)
            if refused:
                self.log.error(refused)
                self.thread.drop_slot(n)
            else:
                self.slots.append(n)
        self.thread.start()

    def stop(self):
        for n in getattr(self, "slots", []):
            position.release_slot(n, self)
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(2.0)
        if self.thread.is_alive():
            raise plugin.PluginFail
        self.thread.close()
