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

Legacy ``idxN: KEY1,KEY2,...`` entries at the top level are still
honoured and treated as ``send`` mappings (matching the old plugin's
behaviour).

One key, one writer: this plugin refuses to start when the ``demo`` plugin
is also loaded, because both write attitude, air data and position and
fix-gateway has no arbitration between them. (``fgfs`` refuses to start
beside this plugin, so that pair is already covered from the other side.)
The ``sdr_vor`` plugin refuses to start when this plugin writes any of its
NAV slot's keys (``written_keys``), so that pair is covered from that side.
"""
import threading
import time
import socket
import select
import struct
import sys

import fixgw.plugin as plugin
from fixgw.plugins.xplane.adf import Adf
from fixgw.plugins.xplane.audio import Audio, audio_enabled
from fixgw.plugins.xplane.autopilot import TARGET_KEYS, Autopilot
from fixgw.plugins.xplane.com import Com
from fixgw.plugins.xplane.crossfill import Crossfill
from fixgw.plugins.xplane.nav import Nav

# Plugins that write the same flight keys. Loading one of them alongside this
# plugin gives each key two writers, and the last write silently wins.
CONFLICTING_MODULES = ("fixgw.plugins.demo",)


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
    3=VOR, 4=ILS, 5=LOC onto NAV1TYPE's 1=VOR, 2=LOC)."""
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
            else:
                scale = float(raw_val[1]) if len(raw_val) > 1 else 1.0
        else:
            dref, scale = str(raw_val).strip(), 1.0
        if not dref:
            continue
        out[idx] = (key, dref, scale)
        idx += 1
    return out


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
        self._ensure_talt()
        self.dataref_hz = int(cfg.get("dataref_hz", 10))
        # FIX -> X-Plane named-dataref writes: {fix_key: dataref}. Sent (DREF)
        # when the FIX value changes, so a slow setpoint like the HSI source
        # isn't blasted at the loop rate, and re-asserted with the RREF
        # re-subscribe and on reconnect: anything that moves the sim's copy
        # afterwards (a flight reload, a cockpit click, a lost packet) would
        # otherwise leave the sim and the bus disagreeing until the next
        # change on the bus (XPW1).
        self.dref_writes = dict(cfg.get("dataref_writes", {}))
        self._dref_last = {}
        self._last_rx = None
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

        # X-Plane as the autopilot source (AFC2): requests to sim commands,
        # state and flight director back from its own RREF subscriptions.
        ap_cfg = cfg.get("autopilot") or {}
        self.autopilot = None
        if ap_cfg.get("enabled", False) is True:
            self.autopilot = Autopilot(parent, self._send_packet, ap_cfg)
            if self.autopilot.enabled:
                self._drop_plain_target_rows()

        # X-Plane as the ADF receiver (ADF1): the bearing with its flags, the
        # mode, and the frequency both ways.
        adf_cfg = cfg.get("adf") or {}
        self.adf = None
        if adf_cfg.get("enabled", False) is True:
            self.adf = Adf(parent, self._send_packet, adf_cfg)

        # X-Plane as the COM radios (TESS6): both frequencies to the bus, and
        # the pilot's tune and swap requests to the sim.
        com_cfg = cfg.get("com") or {}
        self.com = None
        if com_cfg.get("enabled", False) is True:
            self.com = Com(parent, self._send_packet, com_cfg)
            if not self.com.enabled:
                self.com = None

        # X-Plane as the NAV radios (NAVR1): both frequencies and the received
        # ident to the bus, and the pilot's tune and swap requests to the sim.
        nav_cfg = cfg.get("nav") or {}
        self.nav = None
        if nav_cfg.get("enabled", False) is True:
            self.nav = Nav(parent, self._send_packet, nav_cfg)
            if not self.nav.enabled:
                self.nav = None

        # X-Plane as the audio panel's mixer (AUD1): the audio plugin's state
        # for stations 1 and 2 to the sim's audio panels, read back for AUDACK.
        # With no enabled: of its own, it follows a top-level audio_mixer:
        # xplane in preferences.yaml.custom, where config-pull writes it.
        audio_cfg = cfg.get("audio") or {}
        self.audio = None
        if audio_enabled(audio_cfg, plugin.preferences):
            self.audio = Audio(parent, self._send_packet, audio_cfg)
            if not self.audio.enabled:
                self.audio = None

        # The loaded flight plan to X-Plane's navigator (FPLX4), over the
        # in-sim plugin's TCP channel, on a thread of its own.
        xf_cfg = cfg.get("crossfill") or {}
        self.crossfill = None
        if xf_cfg.get("enabled", False) is True:
            self.crossfill = Crossfill(parent, xf_cfg, host=self.xplane_ip)
            if not self.crossfill.enabled:
                self.crossfill = None

        self.log.info(
            "xplane: listening udp:%d, dest %s:%d; recv indices=%s, send indices=%s",
            self.udp_in, self.xplane_ip, self.udp_out,
            sorted(self.recv_map.keys()), sorted(self.send_map.keys()))

    def _ensure_talt(self):
        """Subscribe the sim's elevation for TALT when the config maps LAT
        but nothing to TALT, so position and its height arrive together."""
        mapped = {key for key, _dref, _scale in self.dataref_map.values()}
        for slots in self.recv_map.values():
            mapped.update(key for key in slots if key)
        if "LAT" not in mapped or "TALT" in mapped:
            return
        index = max(self.dataref_map, default=RREF_BASE - 1) + 1
        self.dataref_map[index] = ("TALT",) + TALT_DATAREF
        self.log.info(
            "xplane: config maps LAT but not TALT; subscribing %s for TALT",
            TALT_DATAREF[0])

    def written_keys(self):
        """The keys written from the data rows, the datarefs and the NAV
        radios: every path a NAV slot key can arrive by. Not the COM, ADF,
        autopilot or audio adapters' own keys."""
        keys = {key for key, _dref, _scale in self.dataref_map.values()}
        for slots in self.recv_map.values():
            keys.update(key for key in slots if key)
        if self.nav is not None:
            for radio in self.nav.radios:
                keys.update((radio.act_key, radio.std_key, radio.id_key))
        return keys

    def _drop_plain_target_rows(self):
        """The adapter keeps its targets in step both ways. A plain read of
        one would copy a reply in flight over the pilot's change, and a plain
        write would send it back to the sim, so a target has one path."""
        for index, (key, dref, _scale) in list(self.dataref_map.items()):
            if key in TARGET_KEYS:
                del self.dataref_map[index]
                self.log.warning(
                    "xplane: datarefs: %s (%s) ignored: the autopilot adapter "
                    "keeps %s in step with the sim", key, dref, key)
        for key in [k for k in self.dref_writes if k in TARGET_KEYS]:
            del self.dref_writes[key]
            self.log.warning(
                "xplane: dataref_writes: %s ignored: the autopilot adapter "
                "keeps %s in step with the sim", key, key)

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
                self.parent.db_write(key, v)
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

    def subscribe_datarefs(self, freq):
        for index, (_key, dref, _scale) in self.dataref_map.items():
            self._send_rref(freq, index, dref)
        if self.autopilot is not None:
            for index, dref in self.autopilot.subscriptions():
                self._send_rref(freq, index, dref)
        if self.adf is not None:
            for index, dref in self.adf.subscriptions():
                self._send_rref(freq, index, dref)
        if self.com is not None:
            for index, dref in self.com.subscriptions():
                self._send_rref(freq, index, dref)
        if self.nav is not None:
            for index, dref in self.nav.subscriptions():
                self._send_rref(freq, index, dref)
        if self.audio is not None:
            for index, dref in self.audio.subscriptions():
                self._send_rref(freq, index, dref)

    def _send_packet(self, packet):
        """The autopilot, ADF, COM, NAV and audio adapters' CMND and DREF packets,
        to X-Plane."""
        try:
            self.sock.sendto(packet, (self.xplane_ip, self.udp_out))
        except OSError as e:
            self.log.warning("xplane: adapter send failed (%s)", e)

    def _ingest_rref(self, data):
        # "RREF," 5-byte header, then N x (int32 index, float32 value).
        payload = data[5:]
        offset = 0
        autopilot_seen = False
        adf_seen = False
        com_seen = False
        nav_seen = False
        audio_seen = False
        while offset + 8 <= len(payload):
            index, value = struct.unpack_from("<If", payload, offset)
            offset += 8
            if self.autopilot is not None and self.autopilot.feed(index, value):
                autopilot_seen = True
                continue
            if self.adf is not None and self.adf.feed(index, value):
                adf_seen = True
                continue
            if self.com is not None and self.com.feed(index, value):
                com_seen = True
                continue
            if self.nav is not None and self.nav.feed(index, value):
                nav_seen = True
                continue
            if self.audio is not None and self.audio.feed(index, value):
                audio_seen = True
                continue
            entry = self.dataref_map.get(index)
            if entry is None:
                continue
            key, _dref, scale = entry
            if isinstance(scale, dict):
                try:
                    self.parent.db_write(key, scale.get(int(round(value)), 0.0))
                except Exception as e:
                    self.log.warning("xplane: db_write %s failed (%s)", key, e)
                continue
            # Flush before scaling: a subnormal (or -0.0) times a negative
            # scale would otherwise land as -0.0 or a signed ~1e-45.
            if abs(value) < FLT32_MIN_NORMAL:
                value = 0.0
                scale = 1.0
            try:
                self.parent.db_write(key, float(value) * scale)
            except Exception as e:
                self.log.warning("xplane: db_write %s failed (%s)", key, e)
        if autopilot_seen:
            self.autopilot.publish()
        if adf_seen:
            self.adf.publish()
        if com_seen:
            self.com.publish()
        if nav_seen:
            self.nav.publish()
        if audio_seen:
            self.audio.publish()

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
        for key, dref in self.dref_writes.items():
            try:
                v = float(self.parent.db_read(key)[0])
            except (TypeError, IndexError, ValueError):
                try:
                    v = float(self.parent.db_read(key))
                except Exception:
                    continue
            except Exception:
                continue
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
        if self.crossfill is not None:
            self.crossfill.start()
        subscribing = (bool(self.dataref_map) or self.autopilot is not None
                       or self.adf is not None or self.com is not None
                       or self.nav is not None or self.audio is not None)
        if subscribing:
            self.subscribe_datarefs(self.dataref_hz)
        resending = subscribing or bool(self.dref_writes)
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
                now = time.monotonic()
                if (self._last_rx is None
                        or now - self._last_rx > RECONNECT_SILENCE):
                    self.reassert_drefs()       # the sim is (back) up
                self._last_rx = now
                if data[:4] == HEADER:          # "DATA" — indexed rows
                    self._ingest_packet(data)
                elif data[:4] == RREF_HEADER:   # "RREF" — subscribed datarefs
                    self._ingest_rref(data)
            if self.send_map:
                self.senddata()
            if self.dref_writes:
                self.senddref()
            if self.autopilot is not None:
                self.autopilot.poll()
            if self.adf is not None:
                self.adf.poll()
            if self.com is not None:
                self.com.poll()
            if self.nav is not None:
                self.nav.poll()
            if self.audio is not None:
                self.audio.poll()
            if resending and time.monotonic() >= next_resub:
                if subscribing:
                    self.subscribe_datarefs(self.dataref_hz)   # survive X-Plane restart
                self.reassert_drefs()     # sent on the next pass
                next_resub = time.monotonic() + self.rref_resubscribe

    def stop(self):
        self.getout = True
        if self.crossfill is not None:
            self.crossfill.stop()
        if ((self.dataref_map or self.autopilot is not None
                or self.adf is not None or self.com is not None
                or self.nav is not None or self.audio is not None)
                and not self.sock_closed):
            try:
                self.subscribe_datarefs(0)   # freq 0 cancels the subscriptions
            except Exception:
                pass
        try:
            self.sock.close()
        except Exception:
            pass

    def close(self):
        if self.autopilot is not None:
            self.autopilot.close()
        if self.com is not None:
            self.com.close()
        if self.nav is not None:
            self.nav.close()
        if self.crossfill is not None:
            self.crossfill.close()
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
        self.thread.start()

    def stop(self):
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(2.0)
        if self.thread.is_alive():
            raise plugin.PluginFail
        self.thread.close()
