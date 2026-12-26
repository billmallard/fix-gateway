#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

"""The display computer's own health (BOX3, fix-gateway#707; CAP-119).

A display box in a hot panel needs a fan, and a fan that stops gives no sign
until the computer slows down or shuts off. This plugin reads the computer
it runs on, every ``interval`` seconds, and writes one set of keys for it,
``box`` naming which display computer it is (database/host_health.yaml):

  DSPTEMPx   processor temperature, C
  DSPFANx    fan speed, RPM
  DSPSLOWx   the processor is slowing itself for heat now
  DSPFANFx   the fan should be turning and has not been for ``fan_delay``
  DSPHOTx    within ``hot_margin`` of the temperature where it slows itself,
             or already slowing

A key the computer cannot report is written with its fail flag, never as a
good value, so CAS (``value:`` conditions hold only on a valid key) stays
silent on a computer without the sensor. CAS raises DISPLAY FAN and DISPLAY
HOT from DSPFANFx and DSPHOTx (connections/cas.yaml); the display computes
nothing.

"Should be turning" is, in order: the drive the kernel commands on the fan
(``pwm1`` above 0), else ``fan_on_temp`` reached, else the processor zone's
first active trip point reached. Without any of them, or without a fan
speed, DSPFANFx is failed. A fan off because the box is cool is not
commanded and is below its trip point, so it never alarms; ``fan_delay``
covers the spin-up and the kernel's own hysteresis.
"""

import time
from collections import OrderedDict

import fixgw.plugin as plugin
from fixgw.plugins.host_health import sensors

DEFAULTS = {
    "box": 1,
    "interval": 2.0,
    "fan_delay": 30.0,
    "fan_min_rpm": 100,
    "fan_on_temp": None,
    "hot_margin": 5.0,
    "hot_hysteresis": 3.0,
    "slow_limit": None,
    "zone": None,
    "fan_hwmon": None,
    "fan_rpm_file": None,
    "fan_pwm_file": None,
    "root": "/",
}


class Reading(object):
    """One pass over the sensors; None is "this computer does not say"."""

    def __init__(self):
        self.temp = None
        self.limit = None
        self.rpm = None
        self.pwm = None
        self.should_run = None
        self.slowing = None
        self.fan_fail = None
        self.hot = None


class Monitor(object):
    """The sensor reads and the two verdicts, apart from the bus and the
    clock so a test can step it."""

    def __init__(self, config, run=None):
        self.c = dict(DEFAULTS)
        self.c.update({k: v for k, v in config.items() if k in DEFAULTS})
        self.root = self.c["root"]
        self.run = run
        self.last_count = None
        self.stopped_since = None
        self.hot_by_temp = False
        self.slow_source = None

    def _slowing(self):
        count = sensors.throttle_count(self.root)
        if count is not None:
            self.slow_source = "thermal_throttle counters"
            last, self.last_count = self.last_count, count
            # The first pass has nothing to compare with.
            return None if last is None else count > last
        if sensors.is_raspberry_pi(self.root):
            self.slow_source = "vcgencmd get_throttled"
            if self.run is None:
                return sensors.pi_slowing(sensors.vcgencmd_throttled())
            return sensors.pi_slowing(sensors.vcgencmd_throttled(self.run))
        self.slow_source = None
        return None

    def _fan(self, r):
        c = self.c
        d = sensors.fan_dir(self.root, c["fan_hwmon"])
        r.rpm = sensors.fan_rpm(c["fan_rpm_file"] or d)
        r.pwm = sensors.fan_pwm(c["fan_pwm_file"] or d)
        if r.pwm is not None:
            r.should_run = r.pwm > 0
        elif r.temp is not None:
            on = c["fan_on_temp"]
            if on is None:
                on = sensors.first_active_trip(self.root, c["zone"])
            if on is not None:
                r.should_run = r.temp >= on

    def _hot(self, r):
        c = self.c
        if r.temp is not None and r.limit is not None:
            raise_at = r.limit - c["hot_margin"]
            if r.temp >= raise_at:
                self.hot_by_temp = True
            elif r.temp < raise_at - c["hot_hysteresis"]:
                self.hot_by_temp = False
            by_temp = self.hot_by_temp
        else:
            self.hot_by_temp = False
            by_temp = None
        if r.slowing:
            return True
        if by_temp is None:
            return None if r.slowing is None else False
        return by_temp

    def step(self, now):
        c = self.c
        r = Reading()
        r.temp = sensors.cpu_temp(self.root, c["zone"])
        r.limit = c["slow_limit"]
        if r.limit is None:
            r.limit = sensors.slow_limit(self.root)
        r.slowing = self._slowing()
        self._fan(r)
        if r.rpm is None or r.should_run is None:
            self.stopped_since = None
        elif r.should_run and r.rpm < c["fan_min_rpm"]:
            if self.stopped_since is None:
                self.stopped_since = now
            r.fan_fail = now - self.stopped_since >= c["fan_delay"]
        else:
            self.stopped_since = None
            r.fan_fail = False
        r.hot = self._hot(r)
        return r


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta=None):
        super().__init__(name, config, config_meta)
        box = int(config.get("box", 1))
        if box < 1:
            raise ValueError("box must be 1 or more, not {!r}".format(box))
        n = str(box)
        self.keys = {
            "temp": f"DSPTEMP{n}",
            "rpm": f"DSPFAN{n}",
            "slow": f"DSPSLOW{n}",
            "fanf": f"DSPFANF{n}",
            "hot": f"DSPHOT{n}",
        }
        for key in self.keys.values():
            # A box past the database's x (variables.yaml) has no keys.
            self.db_get_item(key)
        self.monitor = Monitor(config)
        self.status = OrderedDict()
        self.status["Display computer"] = box

    def _set(self, word, value, blank):
        if value is None:
            self.db_get_item(self.keys[word]).set(blank, fail=True)
        else:
            self.db_get_item(self.keys[word]).set(value, fail=False)

    def publish(self, r):
        self._set("temp", None if r.temp is None else round(r.temp, 1), 0.0)
        self._set("rpm", r.rpm, 0)
        self._set("slow", r.slowing, False)
        self._set("fanf", r.fan_fail, False)
        self._set("hot", r.hot, False)
        s = self.status
        s["Temperature C"] = r.temp
        s["Slows itself at C"] = r.limit
        s["Slowing from"] = self.monitor.slow_source or "not reported"
        s["Slowing"] = r.slowing
        s["Fan RPM"] = r.rpm
        s["Fan drive"] = r.pwm
        s["Fan should turn"] = r.should_run
        s["DISPLAY FAN"] = r.fan_fail
        s["DISPLAY HOT"] = r.hot

    def loop_body(self):
        try:
            self.publish(self.monitor.step(time.monotonic()))
        except Exception:
            self.log.exception("host health pass failed")
        self.stopping.wait(self.monitor.c["interval"])

    def get_status(self):
        return self.status
