#  SPDX-License-Identifier: GPL-2.0-or-later
"""The guidance computer: fixgw.plugins.guidance (SITLAP1, AER-8434).

The GA modes over a swappable inner loop (doc/flight_guidance.md, BRF33;
how to run it: doc/plugins/guidance.md). The mode logic is
:mod:`fixgw.plugins.guidance.computer`, the laws
:mod:`fixgw.plugins.guidance.laws`, the monitors
:mod:`fixgw.plugins.guidance.monitor`; this module runs them at 10 Hz.

It is an autopilot source: it takes the autopilot keys with the one-source
claim (doc/flight_guidance.md section 8), so it stays off, saying who holds
them, while X-Plane's adapter or the MAVLink plugin's own autopilot source
runs. Its inner loop, on the ``IL*`` keys, is the MAVLink plugin with
``inner_loop: true`` (ArduPlane SITL on the bench).

Config (``connections/guidance.yaml``)::

    guidance:
      load: GUIDANCE
      module: fixgw.plugins.guidance
      capture_lag_s:          # the altitude lag; unset, the inner loop's own (ATTLAW1)
      bank_max_deg: 25        # HDG: the lesser of this and standard rate
      standard_rate_dps: 3
      take_s: 2.0             # a request not taken in this is refused
      lvl_engages: true       # LVL engages the autopilot when it is off
      pilot_disc_s: 5
      nav_lookahead_s: 20     # NAV: the intercept reaches 45 deg this far ahead
      no_airspeed_bank_deg: 15  # the bank limit with no valid TAS
      nav_bank_floor_deg: 0   # NAV: bank up to this past the stall gate (off: HDG's rule)
      stall_vs_kias:          # the clean stall speed, or the profile's IAS Vs; FGCSPD's low side and the floor are off with neither
      stall_k: 1.3            # IAS >= k * Vs * sqrt(n): NAV's gate (below 1.3, off) and FGCSPD's minimum
"""

import time

import fixgw.plugin as plugin
import fixgw.roll_rate as roll_rate
from fixgw.plugins.guidance import tiers
from fixgw.plugins.guidance.computer import Guidance

TICK_S = 0.1        # section 2: the laws run at 10 Hz


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super().__init__(name, config, config_meta)
        self.computer = None

    def worker_setup(self):
        # ROLLIN2: the roll rate is shared with the flightplan engine's turn lead
        config = dict(self.config)
        config["roll_rate_dps"] = roll_rate.resolve(
            self.config, plugin.preferences, self.log, "guidance")
        self.computer = Guidance(self, config)
        if not self.computer.enabled:
            raise plugin.PluginFail("guidance: off (see the line above)")
        self.log.info("guidance: on; simulators and SITL only until the "
                      "bench gate of doc/flight_guidance.md section 9.10")

    def loop_body(self):
        start = time.monotonic()
        self.computer.tick()
        self.stopping.wait(max(0.0, TICK_S - (time.monotonic() - start)))

    def stop(self):
        try:
            super().stop()
        finally:
            if self.computer is not None:
                self.computer.close()

    def get_status(self):
        c = self.computer
        if c is None or not c.enabled:
            return {"State": "off"}
        return {
            "Engaged": c.eng,
            "Lateral": c.lat_shown,
            "Vertical": c.vert_shown,
            "Mistracks": len(c.status["mistracks"]),
            "Miscompares": len(c.status["miscompares"]),
            "Limits": len(c.status["limits"]),
            "Heartbeat": "stopped (AP LIMIT)" if c.limit else c.hbeat,
            "Last LVL": (c.status["lvl"] or ["none"])[-1],
            "Last capture": (c.status["captures"] or ["none"])[-1],
            "Last NAV loss": (c.status["nav"] or ["none"])[-1],
            "Air-data check": c.air_said or "not engaged at attitude level",
            "Last air data lost": (c.status["air"] or ["none"])[-1],
            "Inner loop clips": len(c.status["clips"]),
            "Speed": c.spd_off or (c.status["speed"] or ["none"])[-1],
            "Monitor": ("not independent: a simulator's inner loop" if c._sim_inner()
                        else "independent of the inner loop"),
            "Monitoring tier": c.mon_status or "%s: not engaged since start" % (
                tiers.NAMES[c.tier]),
        }
