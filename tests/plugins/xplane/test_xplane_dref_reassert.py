"""dataref_writes are re-asserted, not only sent on change (XPW1, #364).

The plugin used to send a dataref_writes value only when the bus value
changed. Anything that moved the sim's copy afterwards (a flight reload, the
sim driver's setup, a cockpit click, one lost UDP packet) left the sim and the
bus disagreeing until the pilot changed the value by hand. On the Beelink that
left X-Plane's HSI source on NAV1 with NAVSRC on GPS, and the autopilot
adapter refused NAV for no signal on NAV1.

These tests run the real MainThread over real loopback UDP against a fake
X-Plane that applies DREF writes to its own datarefs and, while it is up,
streams back what it has been subscribed to.
"""

import socket
import struct
import threading
import time
from unittest.mock import MagicMock

import pytest

from fixgw.plugins.xplane import MainThread
from tests.waiting import wait_until

HSI = "sim/cockpit2/radios/actuators/HSI_source_select_pilot"
HEADING = "sim/cockpit/autopilot/heading_mag"
GPS = 2.0
NAV1 = 0.0


def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeXPlane:
    """Applies DREF writes to its datarefs, logs them, and streams every
    subscribed RREF index (value 0) until paused."""

    def __init__(self, port):
        self.datarefs = {}
        self.drefs = []                      # (monotonic time, dref, value)
        self.subs = {}                       # (addr, index) -> dref
        self.paused = False
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.02)
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop:
            try:
                data, addr = self.sock.recvfrom(1024)
            except socket.timeout:
                data = None
            except OSError:
                return
            if data and data[:4] == b"DREF" and len(data) == 509:
                value, dref = struct.unpack("<xxxxxf500s", data)
                dref = dref.rstrip(b"\x00").decode()
                with self.lock:
                    self.datarefs[dref] = value
                    self.drefs.append((time.monotonic(), dref, value))
            elif data and data[:4] == b"RREF" and len(data) == 413:
                freq, index, dref = struct.unpack("<xxxxxii400s", data)
                if freq > 0:
                    self.subs[(addr, index)] = dref
                else:
                    self.subs.pop((addr, index), None)
            if not self.paused:
                for (addr, index) in list(self.subs):
                    self.sock.sendto(
                        b"RREF," + struct.pack("<If", index, 0.0), addr)

    def set(self, dref, value):
        """Move a dataref inside the sim, as a cockpit click would."""
        with self.lock:
            self.datarefs[dref] = value

    def get(self, dref):
        with self.lock:
            return self.datarefs.get(dref)

    def writes_since(self, t):
        with self.lock:
            return [d for d in self.drefs if d[0] >= t and d[1] == HSI]

    def stop(self):
        self._stop = True
        self._thread.join(1.0)
        self.sock.close()


def _gateway(xp_port, **cfg):
    parent = MagicMock()
    parent.config = {
        "ipaddress": "127.0.0.1",
        "udp_in": _free_udp_port(),
        "udp_out": xp_port,
        "send_interval": 0.05,
        "dataref_writes": {"XPHSISRC": HSI},
    }
    parent.config.update(cfg)
    parent.db_read.return_value = (GPS, False, False, False, False, False)
    t = MainThread(parent)
    t.daemon = True
    t.start()
    return t, parent


def _stop(t):
    t.getout = True
    t.join(2.0)
    t.close()


@pytest.fixture
def xplane():
    xp = FakeXPlane(_free_udp_port())
    yield xp
    xp.stop()


def test_sim_side_change_is_undone_within_one_interval(xplane):
    """The pilot's HSI source moved in the sim, nothing changed on the bus:
    the bus value goes back out within one re-subscribe interval."""
    t, _parent = _gateway(xplane.sock.getsockname()[1], rref_resubscribe=0.3)
    try:
        wait_until(lambda: xplane.get(HSI) == GPS)
        xplane.set(HSI, NAV1)
        wait_until(lambda: xplane.get(HSI) == GPS, timeout=0.3 + 0.3,
                   message="the sim's HSI source back on GPS from NAV1 within one interval")
    finally:
        _stop(t)


def test_unchanged_value_is_resent_every_interval(xplane):
    t, _parent = _gateway(xplane.sock.getsockname()[1], rref_resubscribe=0.3)
    try:
        wait_until(lambda: xplane.get(HSI) == GPS)
        start = time.monotonic()
        time.sleep(1.5)  # Behaviour under test: the re-send cadence over 1.5 s.
        sent = xplane.writes_since(start)
    finally:
        _stop(t)
    # 0.3 s interval over 1.5 s -> 5 re-sends; allow scheduling slack, and
    # far fewer than the 30 a send at the 0.05 s loop rate would make.
    assert 3 <= len(sent) <= 7, "%d re-sends in 1.5 s" % len(sent)
    assert all(v == GPS for _t, _d, v in sent)


def test_value_is_resent_when_the_sim_comes_back(xplane):
    """A flight reload pauses the sim's stream and resets its datarefs. The
    write goes out as soon as the stream resumes, well before the next
    re-assert (here a minute away)."""
    t, _parent = _gateway(
        xplane.sock.getsockname()[1], rref_resubscribe=60.0,
        datarefs={"HEADBUG": HEADING})
    try:
        wait_until(lambda: xplane.get(HSI) == GPS)
        wait_until(lambda: xplane.subs)
        wait_until(lambda: t._last_rx is not None,
                   message="the gateway receiving the RREF stream")
        xplane.paused = True
        # Behaviour under test: silent for longer than RECONNECT_SILENCE.
        time.sleep(1.5)
        xplane.set(HSI, NAV1)            # the reloaded flight's default
        assert xplane.get(HSI) == NAV1
        xplane.paused = False
        # 1 s, well before the next re-assert a minute away.
        wait_until(lambda: xplane.get(HSI) == GPS, timeout=1.0,
                   message="the HSI source re-sent when the sim came back")
    finally:
        _stop(t)
