#  Copyright (c) 2023 Eric Blevins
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
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307,
#  USA.import plugin

# This plugin will connect to a hobby flight controler such as Ardupilot/pixhawk.
# It uses the mavlink protocol to communicate
# The primary use for this is a source of accurate GPS, AHRS and airspeed data
# Connected to servo controlled trim tabs some of the auto pilot features
# might be usable.
#
# This code has not seen any real-world testing
# Use at your own risk!!!
# If you do not understand what the code does and trust it then you should not use it!

import threading
import time
from collections import OrderedDict
import fixgw.plugin as plugin
from fixgw import position
from fixgw.plugins.mavlink.Mav import Mav
from fixgw.plugins.mavlink.autopilot import Autopilot
from fixgw.plugins.mavlink.inner_loop import InnerLoop


class MainThread(threading.Thread):
    def __init__(self, parent):
        super(MainThread, self).__init__()
        # print("running mavlink plugin")
        self.getout = False  # indicator for when to stop
        self.parent = parent  # parent plugin object
        self.log = parent.log  # simplifies logging
        self.config = parent.config

        # Trims -1000 to 1000
        self.pitch = 0
        self.yaw = 0
        self.roll = 0

    def run(self):
        self._type = self.config["type"]
        self.baud = int(self.config["baud"]) if ("baud" in self.config) else 57600
        self.port = self.config["port"] if ("port" in self.config) else "/dev/ttyACM0"
        self.options = self.config["options"] if ("options" in self.config) else {}
        # The autopilot state keys (AFC7). On unless the connection turns it
        # off; it stays off by itself if the database has no autopilot.yaml.
        self.autopilot = None
        # The inner loop for the guidance computer (FGC1): then the plugin
        # is not an autopilot source and writes no AP* key
        # (doc/flight_guidance.md section 8).
        self.inner_loop = None
        if self.options.get("inner_loop", False):
            self.inner_loop = InnerLoop(self.parent, self.options)
            if self.options.get("autopilot", True):
                self.log.info("mavlink: autopilot source off: inner_loop is "
                              "set, so the guidance computer writes the "
                              "autopilot keys")
        elif self.options.get("autopilot", True):
            self.autopilot = Autopilot(self.parent, self.options)
        # The position slot (SRC5a). Held for the whole run, across
        # reconnects; refused, the plugin writes no position key and the
        # rest of its keys as before.
        slot = self.options.get("position_slot", 1)
        positions = any(self.options.get(o, False) for o in ("gps", "groundspeed", "ahrs"))
        refused = position.open_slot(self.parent, "mavlink", slot) if positions else None
        if refused:
            self.log.error(refused)
            self.options = dict(self.options, position_slot=None)

        while not self.getout:
            time.sleep(0.1)
            try:
                print("Mav init")
                self.conn = Mav(
                    self.parent,
                    port=self.port,
                    baud=self.baud,
                    options=self.options,
                    autopilot=self.autopilot,
                    inner_loop=self.inner_loop,
                )
            except Exception as e:
                try:
                    print(e)
                    self.conn.close()
                except Exception:
                    self.log.debug("Mavlink failed to connect")

                self.log.debug(
                    f"Mavlink failed to connect, trying again in 1 second type: {self._type} port: {self.port} baud: {self.baud}"
                )
                self.log.debug(e)
                time.sleep(1)
                continue
            self.log.debug("Wait for heartbeat")
            try:
                self.conn.wait_heartbeat()
            except Exception as e:
                self.conn.close()
                self.log.debug("Mavlink failed wait_heartbeat")
                self.log.debug(e)
                time.sleep(1)
                continue

            self.log.debug("processing messages")
            loopc = 1
            while not self.getout:
                # Anything slower resulted in stuttering AHRS data
                time.sleep(0.001)
                try:
                    self.conn.process()
                    self.conn.sendTrims()
                    # Processing AHRS and Trim is more important than
                    # changing auto pilot modes
                    # So we only deal with the AP once every 200 cycles
                    # Close to once every 0.2 seconds, fast enough
                    # for users asking for a mode change
                    # A head request (APCMD) is a pilot waiting on a press,
                    # so it does not wait for the next turn.
                    # The inner loop runs every turn: it paces itself, and its
                    # VS ramp moves at 2 Hz.
                    if loopc > 40 or self.inner_loop or (
                        self.autopilot and self.autopilot.pending()
                    ):
                        self.conn.checkMode()
                        loopc = 0
                    loopc += 1
                except Exception as e:
                    self.conn.close()
                    self.log.debug("Mavlink failed while processing messages")
                    self.log.debug(e)
                    time.sleep(1)
                    break
            self.running = False
        if self.autopilot:
            self.autopilot.close()
        if self.inner_loop:
            self.inner_loop.close()
        position.release_slot(slot, self.parent)

    def stop(self):
        self.getout = True


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        # A bad position_slot is a config error at load (SRC5a).
        position.parse_slot(config.get("options") or {})
        if config["type"] == "serial":
            self.thread = MainThread(self)
            self.status = OrderedDict()
        else:
            raise ValueError("Only serial type is implemented")

    def run(self):

        self.thread.start()

    def stop(self):
        self.thread.stop()
        if self.thread.is_alive():
            try:
                self.thread.join(1.0)
            except:
                pass
        if self.thread.is_alive():
            raise plugin.PluginFail

    def get_status(self):
        return self.status
