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

#  Reads data from Dynon D10/D100 serial output stream

from collections import OrderedDict

import serial
import fixgw.plugin as plugin


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        self.status = OrderedDict()
        self._buffer = bytearray()
        self._c = None
        self._vario_values = []

    def worker_setup(self):
        self._c = serial.Serial(
            self.config["port"],
            baudrate=115200,
            timeout=0.5,
        )

    def loop_body(self):
        try:
            s = self._c.read(self._c.in_waiting)
        except serial.SerialException:
            self.log.error("Serial port error")
            return

        for c in s:
            if c == 0x0A:  # message end
                message = self._buffer
                self._buffer = bytearray()
                self._parse(message)
            else:
                self._buffer.append(c)

    def _parse(self, message):
        if len(message) != 52:
            self.log.warning("Incorrect data length")
            return

        status = int(message[41:47], 16) & 1

        pitch = int(message[8:12]) / 10.0
        self.db_write("PITCH", pitch)

        roll = int(message[12:17]) / 10.0
        self.db_write("ROLL", roll)

        # The 0-359 heading field. It went into YAW, a -180..180 key, which
        # clamped every heading past 180, and HEAD was never written (BRF43).
        heading = int(message[17:20])
        self.db_write("HEAD", heading)

        # 1/10 m/s to knots
        speed = round(int(message[20:24]) * 0.194384)
        self.db_write("TAS", speed)

        alt = round(int(message[24:29]) * 3.28084)  # meters to feet

        if status == 0:
            # Not TALT: this is the indicated altitude, and TALT is the
            # position receiver's MSL height (TALTSRC1, AER-6458).
            self.db_write("ALT", alt)

            turn_rate = int(message[29:33]) / 10
            self.db_write("ROT", turn_rate)
        else:
            self.db_write("PALT", alt)

            vs = int(message[29:33]) / 10 * 60

            # The average starts again once VS has gone old, so climb rates
            # from before an outage are not mixed into the first values
            # after it (SRCSEED1, AER-9547).
            if self.db_read("VS")[2]:
                self._vario_values.clear()
            self._vario_values.append(vs)
            if len(self._vario_values) > 128:
                self._vario_values.pop(0)
            vs = round(sum(self._vario_values) / len(self._vario_values))

            self.db_write("VS", vs)

        alat = int(message[33:36]) / 100
        self.db_write("ALAT", alat)

    def get_status(self):
        return self.status
