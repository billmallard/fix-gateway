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

"""X-Plane's autopilot flies our engine's needle (XPSTEER1, AER-8339).

With ``GPSSRC`` 0 our flight plan engine leads the glass, but X-Plane's
autopilot in NAV on GPS flies X-Plane's own navigator.  Through a fly-by turn
the two differ by up to about 0.2 of full scale, and a plan edited on the
glass in flight never reaches the sim at all (the crossfill only loads a plan
on the ground, fix-gateway#526).

So while ``GPSSRC`` is 0 this adapter takes over X-Plane's GPS computer: it
sets ``sim/operation/override/override_gps`` and writes the engine's course
(``FPLCRS``, magnetic) to ``gps_course_degtm``, its deviation (``FPLCDI``,
+/-1 full scale) to ``gps_hdef_dot`` (+/-2.5 dots) and its TO/FROM
(``FPLTF``) to ``gps_fromto``, at the RREF rate.  On the
bench (BRF60, XPB-029) the SR22's autopilot in NAV flies an overridden course
and deviation and stays in NAV, and X-Plane's HSI shows the written needle.
This is the navigator's side of the line: a course and a deviation, as a real
GPS gives a non-GPSS autopilot.  No roll steering, no flight director.
While it steers, the autopilot adapter's NAV press on GPS counts as having a
signal even when X-Plane's own flag reads 0 (XPNAV1): X-Plane's navigator may
hold no plan in flight.

**The TO/FROM is what lets NAV capture (XPNAV1, bench runs 4 and 6,
2026-12-25).**  The flag hands ``gps_fromto`` to the writer too, and unwritten
it reads 0 (OFF): X-Plane's HSI flag (``hsi_display_horizontal_pilot``) went
to 0 the moment the flag was set, and a NAV armed off an intercept flew
straight through the written needle without capturing.  With ``gps_fromto``
written TO, the HSI flag read 1 and the same press captured in under a
minute.  An autopilot already in NAV when the flag is set keeps flying it
(BRF60) either way; only the capture needs it.  ``FPLTF`` old, bad, failed or
absent is written TO: the adapter steers only with an active leg and a good
course and deviation, and OFF would leave an armed NAV unable to capture.

The flag is cleared, and X-Plane's navigator given back the needle, when:

- ``GPSSRC`` goes to 1 (the pilot hands the needle to X-Plane's navigator);
- ``FPLCRS`` or ``FPLCDI`` is old, bad or failed (no guidance to fly);
- ``FPLSTATE`` is 0 (NONE): no leg is active.  This also covers the gateway's
  first seconds, before the engine's first write, when ``FPLCRS`` and
  ``FPLCDI`` still hold their initial 0 and are not yet old (seen on the
  bench rehearsal: course 0 written for 2 s);
- the plugin stops.

A clear is sent for ``CLEAR_REPEAT_S`` at the loop's rate, since one lost UDP
packet would leave X-Plane flying a frozen needle.  It is sent the same way
when the plugin starts, so a gateway restarted with ``GPSSRC`` 1 takes back a
flag an earlier run left set.

**X-Plane goes blind while it is steered (XPB-030).**  The flag hands the whole
GPS computer to the writer: X-Plane's GPS distance and cross-track freeze, and
the course and deviation read back are an echo of what was written.  So while
the flag is set, and for ``CLEAR_REPEAT_S`` after, every key the plugin reads
from one of X-Plane's GPS datarefs (``EXTCRS``, ``EXTCDI``, ``EXTTF`` and the
rest, ``masks()``) is held ``old`` and not written: no comparison reads the
echo as X-Plane's navigator.  The plugin clears the flag with the first write
after.

**A dead gateway (XPSTEER2).**  The flag lives in X-Plane, so if the gateway
died with it set, X-Plane's autopilot would fly the last needle written.  The
in-sim plugin xplane-fpl-bridge (0.2.0 and later) clears it: the crossfill's
heartbeat tells it whether we steer, and it clears the flag when a link that
said so drops or carries no line for its ``watchdog_ms`` (2 s).  **Residual:**
with the crossfill off (``XFILL`` 0) or an older plugin there is no link or no
heartbeat, and the flag stays set until a restarted gateway or X-Plane's own
restart clears it.
"""
import struct
import threading
import time

from fixgw.plugins.xplane.adapter import XplaneAdapter

OVERRIDE_DREF = "sim/operation/override/override_gps"
COURSE_DREF = "sim/cockpit/radios/gps_course_degtm"
HDEF_DREF = "sim/cockpit/radios/gps_hdef_dot"
FROMTO_DREF = "sim/cockpit/radios/gps_fromto"
TO = 1

# FPLCDI is +/-1 at full scale; X-Plane's needle is +/-2.5 dots, the inverse
# of the 0.4 the plugin's EXTCDI row reads it with.  Same sense: positive is
# the needle right, fly right.
DOTS_PER_FULL_SCALE = 2.5

KEYS = ("GPSSRC", "FPLSTATE", "FPLCRS", "FPLCDI")
CLEAR_REPEAT_S = 1.0

# X-Plane's GPS computer: the datarefs ``override_gps`` hands to the writer.
# DataRefs.txt marks the GPS course, deviation, distance and slope "writable
# with override_gps", and on the bench gps_dme_distance_nm and gps_xtk froze
# with it (XPB-030), so every GPS radio dataref is taken as frozen.
GPS_DREF_PREFIXES = (
    "sim/cockpit/radios/gps_",
    "sim/cockpit2/radios/indicators/gps_",
)


def gps_dataref(dref):
    """True for a dataref X-Plane's GPS computer writes."""
    return dref.startswith(GPS_DREF_PREFIXES)


def _dref(path, value):
    return struct.pack("<4sxf500s", b"DREF", float(value), path.encode("ascii"))


class Steer(XplaneAdapter):
    """``parent`` is the plugin (db_read / db_get_item / log), ``send(packet)``
    puts one UDP packet on the wire to X-Plane, ``rate_hz`` is the plugin's
    RREF rate, and ``clock`` is a monotonic clock in seconds, replaceable for
    tests."""

    def __init__(self, parent, send, rate_hz=10, clock=time.monotonic):
        self.parent = parent
        self.log = parent.log
        self.send = send
        self.clock = clock
        self.interval = 1.0 / max(1.0, float(rate_hz))
        self.steering = False
        self.next_send = None
        # A flag an earlier run left set is cleared at start.
        self.clear_until = None
        self.started = False        # the plugin's loop ran start()
        # stop() runs on the caller's thread while the loop may be mid-pass;
        # the lock keeps that pass's set from landing after the clears.
        self.lock = threading.Lock()
        self.stopped = False
        self.enabled = self._keys_present()

    def _keys_present(self):
        missing = []
        for key in KEYS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.info(
                "xplane: GPS steering off: the database has no %s",
                ", ".join(missing))
            return False
        return True

    def _guidance(self):
        """(course, deviation) to fly, or None for X-Plane's own navigator."""
        src = self.parent.db_read("GPSSRC")
        if int(src[0]) != 0:
            return None
        if int(self.parent.db_read("FPLSTATE")[0]) == 0:
            return None
        crs = self.parent.db_read("FPLCRS")
        cdi = self.parent.db_read("FPLCDI")
        for item in (crs, cdi):
            _value, _annunciate, old, bad, fail = item[:5]
            if old or bad or fail:
                return None
        return float(crs[0]), float(cdi[0])

    def _tofrom(self):
        """FPLTF (1 TO, 2 FROM, 0 OFF) when it is good, else TO."""
        try:
            item = self.parent.db_read("FPLTF")
        except KeyError:
            return TO
        value, _annunciate, old, bad, fail = item[:5]
        if old or bad or fail:
            return TO
        return int(value)

    def start(self):
        self.started = True
        self.clear_until = self.clock() + CLEAR_REPEAT_S

    def poll(self):
        with self.lock:
            if not self.stopped:
                self._poll()

    def _poll(self):
        now = self.clock()
        guidance = self._guidance()
        if guidance is not None and not self.steering:
            self.steering = True
            self.next_send = None
            self.log.info("xplane: GPS steering on: X-Plane's autopilot flies "
                          "our engine's needle (override_gps)")
        elif guidance is None and self.steering:
            self.steering = False
            self.next_send = None
            self.clear_until = now + CLEAR_REPEAT_S
            self.log.info("xplane: GPS steering off: the needle is X-Plane's "
                          "navigator's again")
        if self.next_send is not None and now < self.next_send:
            return
        if self.steering:
            crs, cdi = guidance
            self.send(_dref(COURSE_DREF, crs % 360.0))
            self.send(_dref(HDEF_DREF, cdi * DOTS_PER_FULL_SCALE))
            self.send(_dref(FROMTO_DREF, self._tofrom()))
            self.send(_dref(OVERRIDE_DREF, 1))
        elif self.clear_until is not None and now < self.clear_until:
            self.send(_dref(OVERRIDE_DREF, 0))
        else:
            return
        self.next_send = now + self.interval

    def masks(self, dref):
        """True while X-Plane's GPS dataref ``dref`` is an echo, not its
        navigator: the flag is set, or was cleared too recently to trust."""
        if not gps_dataref(dref):
            return False
        return self.steering or (self.clear_until is not None
                                 and self.clock() < self.clear_until)

    def stop(self):
        """Give the needle back.  Three copies: there is no later pass to
        repeat a lost one.  A plugin that never started (refused beside
        ``demo``) sends nothing: it never steered, and its socket is closed."""
        with self.lock:
            if not self.started or self.stopped:
                return
            self.stopped = True
            if self.steering:
                self.log.info("xplane: GPS steering off: the plugin stops")
            self.steering = False
            for _ in range(3):
                self.send(_dref(OVERRIDE_DREF, 0))
