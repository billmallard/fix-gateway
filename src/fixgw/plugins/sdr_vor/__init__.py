"""Software VOR and localizer receiver on an RTL-SDR dongle (SDRVOR1, AER-6141).

SUPPLEMENTAL, NOT A CERTIFIED NAV RECEIVER: day VFR situational awareness
only. Never presented as a certified, approach or IFR source; marked
supplemental wherever it is shown (NAV<n>SUPP). No glideslope.

The plugin is one NAV radio slot (``nav_slot``, NAV2 by default so it never
shares keys with a real NAV1 radio). It is that slot's radio in the NAV radio
contract (NAVR1, doc/nav_radio_keys.md): the pilot asks, the radio reports.

    NAV<n>FREQSET     the pilot's active tune, kHz (113900). 0 asks for no
                      frequency, and releases the SDR.
    NAV<n>STDFREQSET  the pilot's standby tune, kHz. 0 clears the standby.
    NAVCMD<n>         "<seq> SWAP" exchanges active and standby.

A request that is not a 50 kHz channel in 108000-117950 kHz, or a verb other
than SWAP, is refused and logged. Each request is taken from the write itself
(a database callback), and acted on at the next pass of the thread. It reports
what it is tuned to, and decodes the station into the slot's existing keys:

    NAV<n>FREQ  the active frequency, MHz; 0 while none is selected.
    NAV<n>STDFREQ  the standby frequency, MHz; 0 while none is set.

    NAV<n>DH    1 when the decoder vouches for the signal, else 0. Compute
                copies it into NAV<n>CDIV, so the HSI hides the needle.
    NAV<n>CDI   VOR: deviation from NAV<n>CRS, 10 deg full scale.
                LOC: DDM / 0.155. Failed while the signal is not valid.
    NAV<n>TF    1 TO, 2 FROM; 0 on a localizer or while not valid.
    NAV<n>TYPE  1 VOR, 2 LOC (from the channel plan); 0 when not tuned.
    NAV<n>GSF   always 1: this receiver has no glideslope.
    NAV<n>SUPP  always 1: the slot's source is supplemental (SDRVOR3). Compute
                selects it into NAVSUPP, and the HSI marks the source.
    VOR<n>BRG   bearing TO the station, magnetic; failed unless a valid VOR.

It reads NAV<n>CRS and does not write it. It does not decode the Morse
ident, so it never writes NAV<n>ID: that key carries only a decoded ident
(AIM 1-1-3.c), and stays old on this slot.

The radio is ``rtl_sdr`` run as a subprocess, writing raw 8-bit IQ to its
stdout; nothing is linked. With no frequency selected (0, or not a VOR or
localizer channel) the subprocess is stopped, which frees the dongle for
another program. ``replay:`` reads an ``rtl_sdr`` capture file instead of the
radio, for tests and for checking recorded signals. Design note:
docs/sdr_vor.md.
"""

import collections
import math
import os
import select
import subprocess
import sys
import threading
import time
from collections import OrderedDict

import fixgw.plugin as plugin
from fixgw.request_channel import RequestChannel
from fixgw.plugins.sdr_vor import dsp

SUPPLEMENTAL = (
    "supplemental, not a certified nav receiver, day VFR situational awareness"
)

# Seconds between decodes. Each decode covers the last DecoderConfig.window_s.
HOP_S = 0.5

# The pilot's requests, one row per key: (key, slot, kind). Spelled out, not
# built, so the writer register's scan sees the plugin take them.
REQUESTS = (
    ("NAV1FREQSET", 1, "act"),
    ("NAV1STDFREQSET", 1, "std"),
    ("NAVCMD1", 1, "cmd"),
    ("NAV2FREQSET", 2, "act"),
    ("NAV2STDFREQSET", 2, "std"),
    ("NAVCMD2", 2, "cmd"),
)


def command_verb(line):
    """The verb of a ``"<seq> VERB [arg]"`` command, or None when the line
    does not parse (no seq, or no verb)."""
    parts = line.split()
    if len(parts) < 2:
        return None
    try:
        int(parts[0])
    except ValueError:
        return None
    return parts[1].upper()


def rtl_sdr_path(configured):
    if configured:
        return configured
    if "SNAP" in os.environ:
        return os.path.join(os.environ["SNAP"], "usr", "bin", "rtl_sdr")
    return "rtl_sdr"


class RtlSdrSource:
    """rtl_sdr tuned ``tune_offset`` below the station, streaming to stdout."""

    def __init__(self, parent, freq_hz):
        cfg = parent.config
        self.parent = parent
        lo = int(round(freq_hz - parent.decoder.cfg.tune_offset))
        self.command = [
            rtl_sdr_path(cfg.get("rtl_sdr")),
            "-d",
            str(cfg.get("rtl_device", 0)),
            "-f",
            str(lo),
            "-s",
            str(int(parent.decoder.cfg.sample_rate)),
        ]
        if cfg.get("gain") is not None:
            self.command += ["-g", str(cfg["gain"])]
        if cfg.get("ppm"):
            self.command += ["-p", str(int(cfg["ppm"]))]
        self.command.append("-")
        self.process = subprocess.Popen(
            self.command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        parent.status["rtl_sdr starts"] += 1
        parent.status["rtl_sdr pid"] = self.process.pid

    def read(self, n, timeout):
        """Up to n bytes; b"" on timeout; None when the process has ended."""
        out = self.process.stdout
        ready, _, _ = select.select([out], [], [], timeout)
        if not ready:
            return b""
        data = os.read(out.fileno(), n)
        return data if data else None

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(2.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdout.close()
        self.parent.status["rtl_sdr pid"] = None


class ReplaySource:
    """An rtl_sdr capture file, read at real time or as fast as possible."""

    def __init__(self, parent, path):
        self.f = open(path, "rb")
        self.loop = parent.config.get("replay_loop", True)
        self.realtime = parent.config.get("replay_realtime", True)
        self.rate = parent.decoder.cfg.sample_rate * 2  # bytes per second
        self.started = time.monotonic()
        self.sent = 0

    def read(self, n, timeout):
        if self.realtime:
            due = self.started + self.sent / self.rate - time.monotonic()
            if due > 0:
                time.sleep(min(due, timeout))
                if due > timeout:
                    return b""
        data = self.f.read(n)
        if len(data) < n and self.loop:
            self.f.seek(0)
            data += self.f.read(n - len(data))
        if not data:
            return None
        self.sent += len(data)
        return data

    def close(self):
        self.f.close()


class MainThread(threading.Thread):
    def __init__(self, parent):
        super().__init__(name="sdr_vor", daemon=True)
        self.parent = parent
        self.getout = False

    def run(self):
        p = self.parent
        try:
            while not self.getout:
                p.step()
        finally:
            p.release()
            p.publish_none()

    def stop(self):
        self.getout = True


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta=None):
        super().__init__(name, config, config_meta)
        slot = config.get("nav_slot", 2)
        if slot not in (1, 2):
            raise ValueError(f"nav_slot must be 1 or 2, not {slot!r}")
        self.slot = slot
        rate = config.get("sample_rate", 240000)
        # The sample rates rtl_sdr accepts.
        if not (225000 < rate <= 300000 or 900000 < rate <= 3200000):
            raise ValueError(f"sample_rate {rate} is outside rtl_sdr's ranges")
        n = str(slot)
        self.keys = {
            "freq": f"NAV{n}FREQ",
            "std": f"NAV{n}STDFREQ",
            "crs": f"NAV{n}CRS",
            "dh": f"NAV{n}DH",
            "cdi": f"NAV{n}CDI",
            "tf": f"NAV{n}TF",
            "type": f"NAV{n}TYPE",
            "gsf": f"NAV{n}GSF",
            "supp": f"NAV{n}SUPP",
            "brg": f"VOR{n}BRG",
        }
        self.decoder = dsp.Decoder(
            dsp.DecoderConfig(
                sample_rate=float(config.get("sample_rate", 240000)),
                tune_offset=float(config.get("tune_offset", 60000)),
            )
        )
        self.thresholds = dsp.Thresholds()
        self.validator = dsp.Validator(self.thresholds)
        self.block_bytes = self.decoder.block_len * 2
        self.hop_bytes = int(round(HOP_S * self.decoder.cfg.sample_rate)) * 2
        self.source = None
        self.tuned_mhz = None
        self.kind = None
        self.buffer = bytearray()
        self.last_publish = 0.0
        self.status = OrderedDict()
        self.status["Notice"] = SUPPLEMENTAL
        self.status["Slot"] = f"NAV{n}"
        self.status["Tuned MHz"] = None
        self.status["Valid"] = False
        self.status["C/N dB"] = None
        self.status["Failed checks"] = []
        self.status["rtl_sdr pid"] = None
        self.status["rtl_sdr starts"] = 0
        self.status["Decodes"] = 0
        self.thread = MainThread(self)
        # The radio's own state: what it is tuned to, and its standby, MHz.
        self.active_mhz = None
        self.standby_mhz = None
        # (kind, value) requests from the bus, in the order written. The
        # callbacks run on the writer's thread; the deque is the handoff.
        self.requests = collections.deque()
        self.channel = RequestChannel(self)
        for key, request_slot, kind in REQUESTS:
            if request_slot == slot:
                self.channel.listen(key, self._on_request(kind))

    # -- requests ------------------------------------------------------------

    def _on_request(self, kind):
        def queue(value):
            if kind == "cmd":
                if value:
                    self.requests.append((kind, str(value)))
            else:
                self.requests.append((kind, int(value)))

        return queue

    def take_requests(self):
        """Act on the pilot's requests, oldest first."""
        while self.requests:
            kind, value = self.requests.popleft()
            side = "active" if kind == "act" else "standby"
            if kind == "cmd":
                if command_verb(value) != "SWAP":
                    self.log.warning(
                        f"NAV{self.slot} command {value!r} refused: SWAP is the only command"
                    )
                    continue
                self.active_mhz, self.standby_mhz = self.standby_mhz, self.active_mhz
                self.log.info(f"NAV{self.slot} swap")
                continue
            if value == 0:
                mhz = None
            elif dsp.navaid_kind(value / 1000.0):
                mhz = value / 1000.0
            else:
                self.log.warning(
                    f"NAV{self.slot} {side} request {value} kHz refused: not a "
                    "50 kHz channel in 108000-117950 kHz"
                )
                continue
            if kind == "act":
                self.active_mhz = mhz
            else:
                self.standby_mhz = mhz

    # -- tuning --------------------------------------------------------------

    def selected_mhz(self):
        return self.active_mhz

    def retune(self, mhz):
        self.release()
        self.validator.reset()
        self.buffer = bytearray()
        self.tuned_mhz = mhz
        self.kind = dsp.navaid_kind(mhz) if mhz else None
        self.status["Tuned MHz"] = mhz
        if mhz is None:
            self.log.info(f"NAV{self.slot}: no frequency, SDR released")
            return
        replay = self.config.get("replay")
        try:
            if replay:
                self.source = ReplaySource(self, replay)
            else:
                self.source = RtlSdrSource(self, mhz * 1e6)
        except OSError as e:
            self.log.warning(f"cannot open the SDR source: {e}")
            self.source = None
            return
        kind = "VOR" if self.kind == dsp.VOR else "LOC"
        self.log.info(f"NAV{self.slot} tuned {mhz:.2f} MHz ({kind}); {SUPPLEMENTAL}")

    def release(self):
        if self.source is not None:
            self.source.close()
            self.source = None

    # -- one pass of the thread ----------------------------------------------

    def step(self):
        self.take_requests()
        mhz = self.selected_mhz()
        if mhz != self.tuned_mhz:
            self.retune(mhz)
            self.publish_invalid()
        if self.source is None:
            # Nothing tuned (or the source would not open): keep the slot
            # flagged and fresh, and look for a frequency again shortly.
            if time.monotonic() - self.last_publish >= HOP_S:
                self.publish_invalid()
            time.sleep(0.1)
            return
        # Read no further than one block, so a decode always sees exactly one
        # block and the buffer stays aligned to I/Q byte pairs.
        data = self.source.read(self.block_bytes - len(self.buffer), HOP_S)
        if data is None:
            self.log.warning("SDR source ended; reopening")
            self.retune(self.tuned_mhz)
            self.publish_invalid()
            time.sleep(1.0)
            return
        self.buffer += data
        if len(self.buffer) < self.block_bytes:
            # Filling, or the radio has stalled: no needle on old samples.
            if time.monotonic() - self.last_publish >= HOP_S * 2:
                self.publish_invalid()
            return
        block = dsp.cu8_to_complex(bytes(self.buffer))
        del self.buffer[: self.hop_bytes]
        self.process(block)

    def process(self, iq):
        m = self.decoder.decode(iq, self.kind, self.thresholds)
        valid = self.validator.accept(m)
        self.status["Decodes"] += 1
        self.status["Valid"] = valid
        self.status["C/N dB"] = None if math.isinf(m.cn_db) else round(m.cn_db, 1)
        self.status["Failed checks"] = m.failed()
        self.publish(m, valid)
        return m, valid

    # -- writing the slot ----------------------------------------------------

    def _set(self, key, value, fail=False):
        self.db_get_item(self.keys[key]).set(value, fail=fail)

    def publish(self, m, valid):
        k = self.kind
        if valid and k == dsp.VOR:
            crs = self.db_read(self.keys["crs"])
            bearing_to = dsp.wrap360(m.radial + 180.0)
            cdi, tf = dsp.vor_needle(bearing_to, crs[0])
            crs_bad = bool(crs[3] or crs[4])
            self._set("brg", bearing_to)
            self._set("cdi", cdi, fail=crs_bad)
            self._set("tf", 0 if crs_bad else tf)
            self._set("type", dsp.VOR)
            self._set("gsf", 1.0)
            self._set("supp", 1.0)
            self._set("dh", 0.0 if crs_bad else 1.0)
        elif valid and k == dsp.LOC:
            self._set("brg", 0.0, fail=True)
            self._set("cdi", dsp.loc_needle(m.ddm))
            self._set("tf", 0)
            self._set("type", dsp.LOC)
            self._set("gsf", 1.0)
            self._set("supp", 1.0)
            self._set("dh", 1.0)
        else:
            self.publish_invalid()
            return
        self.publish_tuning()
        self.last_publish = time.monotonic()

    def publish_tuning(self):
        """The radio's report: its active and standby frequency, 0 for none."""
        # writes: NAV1FREQ, NAV2FREQ
        self.db_get_item(self.keys["freq"]).set(
            self.active_mhz or 0.0, old=False, bad=False, fail=False
        )
        # writes: NAV1STDFREQ, NAV2STDFREQ
        self.db_get_item(self.keys["std"]).set(
            self.standby_mhz or 0.0, old=False, bad=False, fail=False
        )

    def publish_invalid(self):
        """Tuned but not vouched for, or not tuned: no needle, no bearing."""
        self._set("dh", 0.0)
        self._set("brg", 0.0, fail=True)
        self._set("cdi", 0.0, fail=True)
        self._set("tf", 0)
        self._set("type", self.kind or 0)
        self._set("gsf", 1.0)
        self._set("supp", 1.0)
        self.publish_tuning()
        self.last_publish = time.monotonic()

    def publish_none(self):
        self.kind = None
        self.publish_invalid()

    # -- plugin interface ----------------------------------------------------

    def written_keys(self):
        """The slot's keys this plugin writes (it only reads NAV<n>CRS)."""
        return {key for name, key in self.keys.items() if name != "crs"}

    def shared_writers(self):
        """{plugin name: [keys]} for each other loaded plugin that writes one
        of this slot's keys. A plugin says what it writes by written_keys()."""
        server = sys.modules.get("fixgw.server")
        loaded = getattr(server, "plugins", None) or {}
        mine = self.written_keys()
        shared = {}
        for name, p in loaded.items():
            written = getattr(p, "written_keys", None)
            if p is self or written is None:
                continue
            keys = sorted(mine & set(written()))
            if keys:
                shared[name] = keys
        return shared

    def run(self):
        # One key, one writer. The supplemental receiver is the side that
        # yields: refusing X-Plane instead would take attitude, air data and
        # position off the bus for a day VFR aid.
        shared = self.shared_writers()
        if shared:
            writers = "; ".join(
                f"{name} ({', '.join(keys)})" for name, keys in sorted(shared.items())
            )
            msg = (
                f"sdr_vor: not starting: NAV{self.slot} is also written by "
                f"{writers}. Give the slot one writer: move nav_slot, or drop "
                "the slot from the other source."
            )
            self.log.critical(msg)
            self.channel.close()
            raise plugin.PluginFail(msg)
        self.log.info(f"sdr_vor on NAV{self.slot}: {SUPPLEMENTAL}")
        self.thread.start()

    def stop(self):
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(3.0)
        self.channel.close()
        if self.thread.is_alive():
            raise plugin.PluginFail

    def get_status(self):
        return self.status
