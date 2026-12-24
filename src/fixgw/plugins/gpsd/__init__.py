#!/usr/bin/env python

#  Copyright (c) 2024 Janne Mäntyharju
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

#  This plugin pulls the location information from GPSD

import json
import math
from collections import OrderedDict

import gpsd2
import time
import fixgw.plugin as plugin
from fixgw import position

# Poll period. gpsd answers a ?POLL at once, so without a pause the thread
# spins on the socket (AER-6406).
POLL_INTERVAL = 0.2

M_TO_FT = 3.28084
MS_TO_KT = 1.94384


def poll():
    """Poll gpsd; return the parsed response and the raw TPV it came from.

    This is gpsd2.get_current() keeping the TPV. py-gpsd2 0.1.0 fills every
    absent TPV field with 0, so the parsed response cannot tell a missing epx
    from a perfect fix; only the raw TPV can (AER-6406).
    """
    gpsd2.gpsd_stream.write("?POLL;\n")
    gpsd2.gpsd_stream.flush()
    response = json.loads(gpsd2.gpsd_stream.readline())
    if response["class"] != "POLL":
        raise Exception(
            "Unexpected message received from gps: {}".format(response["class"])
        )
    return gpsd2.GpsResponse.from_json(response), response["tpv"][-1]


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        self.status = OrderedDict()
        # The position slot this receiver writes (SRC5a): GPS<n>LAT and the
        # rest, which compute's position select copies into LAT and LONG.
        self.slot = position.parse_slot(config)

    def worker_setup(self):
        refused = position.open_slot(self, self.name, self.slot)
        if refused:
            raise plugin.PluginFail(refused)
        try:
            gpsd2.connect()
        except:
            raise plugin.PluginFail("Can't connect to gpsd")

    def loop_body(self):
        try:
            p, tpv = poll()
        except UserWarning as e:
            self.log.warning(f"gpsd warning: {e}")
            time.sleep(5)
            return

        self.db_write("GPS%dSATS_VISIBLE" % self.slot, p.sats)
        self.db_write("GPS%dFIX_TYPE" % self.slot, p.mode)

        # A field gpsd left out writes nothing, so its key goes old by
        # its tol instead of publishing the library's 0 as a value.
        if p.mode >= 2:
            self._write(tpv, "lat", "GPS%dLAT" % self.slot)
            self._write(tpv, "lon", "GPS%dLONG" % self.slot)
            self._write(tpv, "track", "GPS%dTRACK" % self.slot)
            self._write(tpv, "speed", "GPS%dGS" % self.slot, MS_TO_KT)
            self._write_horizontal_accuracy(tpv)
            # Height above MSL is TALT's slot (GALT1/TALTSRC1, AER-6458).
            # gpsd 3.20+ sends altMSL and calls alt deprecated; older
            # gpsd sends only alt, which was MSL there. In a 2-D fix the
            # height is held or invented, so TALT is bad.
            field = "altMSL" if "altMSL" in tpv else "alt"
            if field in tpv:
                talt = self.db_get_item("GPS%dTALT" % self.slot)
                talt.set(tpv[field] * M_TO_FT, bad=p.mode < 3)
        if p.mode >= 3:
            self._write(tpv, "epv", "GPS%dACCURACY_VERTICAL" % self.slot, M_TO_FT)
            self._write(tpv, "eps", "GPS%dACCURACY_SPEED" % self.slot, MS_TO_KT)
        time.sleep(POLL_INTERVAL)

    def _write(self, tpv, field, key, scale=1):
        if field in tpv:
            self.db_write(key, tpv[field] * scale)

    def _write_horizontal_accuracy(self, tpv):
        """The slot's ACCURACY_HORIZ is a horizontal radius (AER-6461, ACC1).

        epx alone is the longitude error, so it understated the radius
        whenever epy was the larger. gpsd's eph is its 2-D estimate; without
        it, the radius of the two axis errors, the way gpsd 3.25 builds hdop
        from xdop and ydop. One axis is not a radius, so it writes nothing.
        gpsd calls the certainty of all three unknown, guessed to be 95 %.
        """
        if "eph" in tpv:
            accuracy = tpv["eph"]
        elif "epx" in tpv and "epy" in tpv:
            accuracy = math.hypot(tpv["epx"], tpv["epy"])
        else:
            return
        self.db_write("GPS%dACCURACY_HORIZ" % self.slot, accuracy * M_TO_FT)

    def stop(self):
        try:
            super().stop()
        finally:
            position.release_slot(self.slot, self)

    def get_status(self):
        return self.status
