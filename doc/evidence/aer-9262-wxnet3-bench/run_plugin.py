"""Run the wx_online plugin of a fix-gateway tree on its own, with the
shipped settings and the real network, for a fixed time.

The bench gateway is left alone: this process registers its stores only in
itself and writes no FIX key.  Its log is the plugin's warnings, timestamped,
as the gateway journal would show them, plus the radar feed's status line
every 5 minutes.

    PYTHONPATH=<tree>/src python3 run_plugin.py <seconds> <log>
"""

import logging
import sys
import time

import fixgw.plugins.wx_online as wx_online

seconds, path = float(sys.argv[1]), sys.argv[2]
logging.basicConfig(filename=path, level=logging.WARNING,
                    format="%(levelname)s:%(asctime)s:%(name)s - %(message)s")
log = logging.getLogger("wx_online")
log.warning("module %s", wx_online.__file__)
config = {"text": True, "radar": True, "box": "18,-180,72,-60", "metar_s": 300,
          "taf_s": 600, "pirep_s": 300, "advisory_s": 300, "radar_s": 300,
          "timeout_s": 10}
p = wx_online.Plugin("wx_online", config, None)
p.log = log
p.worker_setup()
end = time.monotonic() + seconds
report = 0.0
while time.monotonic() < end:
    p.poll()
    if time.monotonic() >= report:
        report = time.monotonic() + 300
        log.warning("status radar: %s", p.status.get("radar"))
    time.sleep(wx_online.TICK_S)
log.warning("status end: %s", dict(p.status))
