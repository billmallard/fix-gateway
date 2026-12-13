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

#  Plugin for Shadin protocol. Currently only fuel related items are supported
#  Fdatasystems FC-10 fuel computer was used for testing
#
#  Fuel flow (ZO, ZM) is four digits in tenths of a gallon per hour: the
#  Shadin "Z" format as Garmin's GNS 480 Installation Manual (560-0982-01
#  Rev L, Table B-4, p. B-6) tables it.

from collections import OrderedDict

import serial
import fixgw.plugin as plugin


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        self.status = OrderedDict()
        self._c = None

    def worker_setup(self):
        try:
            self._c = serial.Serial(
                self.config["port"],
                self.config["baud"],
                timeout=0.5,
            )
        except serial.serialutil.SerialException:
            raise plugin.PluginFail(f"Could not open port: {self.config['port']}")

    def loop_body(self):
        try:
            self._parse(self._c.read_until())
        except serial.SerialException:
            self.log.error("Serial port error")

    def _parse(self, message):
        if not len(message):
            return

        message = message.decode("ASCII")

        if not message.endswith("\n"):
            self.log.debug("Incomplete message received")
            return

        index = message.find("Z")

        if index != -1:
            message = message[index:]
        else:
            self.log.debug("Beginning of message was not found")

        if message.startswith("ZM"):  # Fuel flow right
            if "FUELF2" not in self.db_list():
                # Second engine not in config
                return

            try:
                fuel_flow = int(message[2:])
            except ValueError:
                self.log.error(f"Bad data received: {message}")
                return
            self.db_write("FUELF2", fuel_flow / 10)
        elif message.startswith("ZO"):  # Fuel flow left
            try:
                fuel_flow = int(message[2:])
            except ValueError:
                self.log.error(f"Bad data received: {message}")
                return
            self.db_write("FUELF1", fuel_flow / 10)
        elif message.startswith("ZR"):  # Fuel remaining
            try:
                fuel_remaining = float(message[2:])
            except ValueError:
                self.log.error(f"Bad data received: {message}")
                return
            self.db_write("FUELQT", fuel_remaining)

    def get_status(self):
        return self.status
