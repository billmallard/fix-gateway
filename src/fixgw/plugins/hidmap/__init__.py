#!/usr/bin/env python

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
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

"""FIX-Gateway input plugin for generic USB HID controls.

A simulator knob, button box or switch panel that is a plain HID device is
read through Linux hidraw, with no vendor driver and no extra package. A YAML
profile (profile.py) names the device by vendor and product ID and says how
each input report becomes FIX writes: encoders write signed steps, as the
knobster plugin does and as pyEfis reads its ``encoder`` key; buttons write
True/False; selectors write a value per position.

The plugin opens only the device its profile names, so a keyboard or mouse is
never read. It reconnects by itself, releasing any held button when the
device goes away. Input only: no output reports (lamps, backlight).
"""

import errno
import glob
import os
import select
from collections import OrderedDict

import fixgw.plugin as plugin
from . import profile as hidprofile

SYSFS = "/sys/class/hidraw"
DEV = "/dev"


class TransportError(Exception):
    """The device went away or cannot be used; the session must reconnect."""


def hidraw_devices(sysfs=SYSFS, dev=DEV):
    """Every hidraw node as a dict: path, bus, vendor_id, product_id, name,
    serial, interface (None when the physical path does not say)."""
    found = []
    for node in sorted(glob.glob(os.path.join(sysfs, "hidraw*"))):
        info = {"path": os.path.join(dev, os.path.basename(node))}
        try:
            with open(os.path.join(node, "device", "uevent")) as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        fields = dict(line.split("=", 1) for line in lines if "=" in line)
        try:
            bus, vid, pid = (int(x, 16) for x in fields["HID_ID"].split(":"))
        except (KeyError, ValueError):
            continue
        phys = fields.get("HID_PHYS", "")
        _, _, tail = phys.rpartition("/input")
        info.update(
            bus=bus,
            vendor_id=vid,
            product_id=pid,
            name=fields.get("HID_NAME", "").strip(),
            serial=fields.get("HID_UNIQ", ""),
            phys=phys,
            interface=int(tail) if tail.isdigit() else None,
        )
        found.append(info)
    return found


def matching(prof, sysfs=SYSFS, dev=DEV):
    return [
        d
        for d in hidraw_devices(sysfs, dev)
        if d["vendor_id"] == prof.vendor_id
        and d["product_id"] == prof.product_id
        and (not prof.serial or d["serial"] == str(prof.serial))
        and (prof.interface is None or d["interface"] == prof.interface)
    ]


class HidrawTransport:
    """One open hidraw node. read() returns one report, or None on a
    timeout, and raises TransportError when the device is gone."""

    def __init__(self, path):
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EPERM):
                raise TransportError(
                    "permission denied opening {0}; install a udev rule as in "
                    "extras/udev/70-hidmap.rules.example".format(path)
                ) from e
            raise TransportError("cannot open {0}: {1}".format(path, e)) from e

    def read(self, timeout):
        try:
            ready, _, _ = select.select([self.fd], [], [], timeout)
            if not ready:
                return None
            data = os.read(self.fd, 4097)
        except BlockingIOError:
            return None
        except OSError as e:
            raise TransportError("{0}: {1} (it may have been unplugged)".format(self.path, e)) from e
        if not data:
            raise TransportError("{0} closed (it may have been unplugged)".format(self.path))
        return data

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def open_device(prof, sysfs=SYSFS, dev=DEV):
    """(transport, every matching device) for the profile's device, the
    first match opened, or None if it is not attached."""
    found = matching(prof, sysfs, dev)
    if not found:
        return None
    return HidrawTransport(found[0]["path"]), found


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        if not config.get("profile"):
            raise ValueError("hidmap: profile (the device's YAML profile) is not set")
        path = str(config["profile"]).format(CONFIG=config.get("CONFIGPATH", "."))
        self.profile = hidprofile.load(path, serial=config.get("serial") or None)
        self.profile.check_keys(self._known)
        self.reconnect_interval = float(config.get("reconnect_interval", 2.0))
        self.read_timeout = float(config.get("read_timeout", 0.1))
        # Where to look for hidraw nodes; the tests point these at a fake tree.
        self.sysfs = config.get("sysfs", SYSFS)
        self.dev = config.get("dev", DEV)
        self.opener = lambda: open_device(self.profile, self.sysfs, self.dev)
        self.decoder = hidprofile.Decoder(self.profile, self.db_write)
        self.transport = None
        self.device = ""
        self.sessions = 0
        self.last_error = ""
        self._reported = None
        self.log.info(
            "profile {0}: device {1:04x}:{2:04x}, keys {3}".format(
                path, self.profile.vendor_id, self.profile.product_id,
                ", ".join(self.profile.keys()),
            )
        )

    def _known(self, key):
        try:
            self.db_get_item(key)
        except KeyError:
            return False
        return True

    def _report(self, message, level):
        if message != self._reported:
            level(message)
            self._reported = message

    def loop_body(self):
        if self.transport is None:
            self._connect()
            return
        try:
            report = self.transport.read(self.read_timeout)
        except TransportError as e:
            self.last_error = str(e)
            self.log.warning("HID device lost: {0}".format(e))
            self._disconnect()
            self.stopping.wait(self.reconnect_interval)
            return
        if report is not None and not self.decoder.feed(report):
            self.log.debug("dropped a report: {0}".format(self.decoder.last_drop))

    def _connect(self):
        try:
            opened = self.opener()
        except TransportError as e:
            self.last_error = str(e)
            self._report(str(e), self.log.error)
            opened = None
        if opened is None:
            if self._reported is None:
                self._report(
                    "HID device {0:04x}:{1:04x} not found, waiting for it".format(
                        self.profile.vendor_id, self.profile.product_id
                    ),
                    self.log.info,
                )
            self.stopping.wait(self.reconnect_interval)
            return
        self.transport, found = opened
        if len(found) > 1:
            self.log.warning(
                "{0} devices match the profile, using {1}; set serial or "
                "interface to choose: {2}".format(
                    len(found), self.transport.path, ", ".join(d["path"] for d in found)
                )
            )
        self._reported = None
        self.sessions += 1
        self.device = self.transport.path
        self.log.info("HID device connected on {0}".format(self.device))

    def _disconnect(self):
        if self.transport is not None:
            self.transport.close()
            self.transport = None
        self.device = ""
        self.decoder.disconnected()

    def stop(self):
        super(Plugin, self).stop()
        self._disconnect()

    def get_status(self):
        return OrderedDict(
            {
                "Connected": self.transport is not None,
                "Device": self.device,
                "Connections": self.sessions,
                "Reports": self.decoder.reports,
                "Dropped reports": self.decoder.dropped,
                "Last drop": self.decoder.last_drop,
                "Writes": self.decoder.writes,
                "Last error": self.last_error,
            }
        )
