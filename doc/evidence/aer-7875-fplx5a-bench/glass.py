#!/usr/bin/env python3
"""glass.py -- FPLX5a (AER-7875): the crossfill hold on the bench glass.

Runs ON the Beelink, with fix-gateway staged on the FPLX5a branch
(bench-deploy --ref).  X-Plane is not running; a stand-in for the in-sim plugin
(fake_bridge.py from the FPLX7 kit: hello, an empty plan, acks, read-backs)
listens on 127.0.0.1:49824, and IAS is written over netfix.

  setup    under the bench lock: back up connections/xplane.yaml and the
           engine's flightplan_state.json and persist_state.json, turn crossfill
           on aimed at the stand-in (raw_log here), start the stand-in, restart
           fixgw; then commit KSBA RZS GVO KSMX with pyEfis's own
           FixBridge.publish (the bench's saved route has no destination
           airport, which crossfill refuses before any hold).
  step 0   IAS never written (X-Plane off): XP HELD NO IAS.
  step 1   IAS 110 kt, refreshed at 2 Hz: XP HELD IN FLIGHT.
  step 2   IAS 20 kt, below IAS.Vgnd (40): the plan goes, XP SENT n.
  each     the Flight Plan tab tapped, XFSTAT/XFMSG/IAS read, a SIGUSR1 frame.
  restore  always, under the lock: fixgw stopped, the three files back (cp -p,
           cmp), the stand-in stopped, fixgw and pyEfis restarted.

    ~/pyefis-venv/bin/python glass.py --dir ~/bench-scratch/aer7875/glass
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.expanduser("~/bench-scratch"))
from nfx import NFX  # noqa: E402

CONF = os.path.expanduser("~/makerplane/fixgw/config")
CFG = os.path.join(CONF, "connections/xplane.yaml")
STATES = [os.path.join(CONF, n) for n in ("flightplan_state.json", "persist_state.json")]
NFXDB = os.path.expanduser("~/bench-scratch/aer7315")   # nfxdb.py: FixBridge over netfix
LOCK = "/tmp/pyefis-bench.lock"
PORT = 49824
TAB_FPL = (1350, 13)
CONTINUE = (400, 972)
KIT = os.path.dirname(os.path.abspath(__file__))


def sh(cmd, check=True):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError("%s: rc %d %s" % (cmd, r.returncode, r.stderr[-300:]))
    return r.stdout


class Glass:
    def __init__(self, d):
        self.dir = os.path.abspath(d)
        os.makedirs(self.dir, exist_ok=True)
        self.bak = os.path.join(self.dir, "xplane.yaml.bak-aer7875")
        self.c = NFX()
        self.ias = None
        self.stop_ias = threading.Event()
        self.fake = None

    def log(self, *x):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + " ".join(str(v) for v in x)
        with open(os.path.join(self.dir, "events.log"), "a") as f:
            f.write(line + "\n")
        print(line, flush=True)

    def setup(self):
        text = open(CFG).read()
        old = "    crossfill:\n        enabled: false\n"
        assert text.count(old) == 1, "crossfill block not as expected"
        new = ("    crossfill:   # AER-7875 GLASS RUN ONLY, restored by glass.py\n"
               "        enabled: true\n        host: 127.0.0.1\n        port: %d\n"
               "        raw_log: %s\n" % (PORT, os.path.join(self.dir, "raw.jsonl")))
        sh("cp -p %s %s" % (CFG, self.bak))
        for p in STATES:
            sh("cp -p %s %s" % (p, os.path.join(self.dir, os.path.basename(p) + ".bak")))
        with open(CFG, "w") as f:
            f.write(text.replace(old, new))
        self.fake = subprocess.Popen([sys.executable, os.path.join(KIT, "fake_bridge.py"), str(PORT)],
                                     stdout=open(os.path.join(self.dir, "fake.out"), "w"),
                                     stderr=subprocess.STDOUT, start_new_session=True)
        sh("sudo systemctl restart fixgw.service && sleep 6 && "
           "systemctl --user restart pyefis.service && sleep 20")
        # the navigation data status page, if pyEfis boots onto it
        sh("DISPLAY=:0 xdotool mousemove %d %d click 1" % CONTINUE, check=False)
        time.sleep(3)
        self.log("setup: crossfill on at 127.0.0.1:%d, stand-in pid %d, fixgw and pyEfis restarted"
                 % (PORT, self.fake.pid))

    def publish(self):
        from pyefis.flightplan import fixbridge, model
        sys.path.insert(0, NFXDB)
        from nfxdb import NfxDb  # noqa: E402
        specs = {k: t for k, t, _ in fixbridge.route_key_specs()}
        mod = type("fixmod", (), {})()
        mod.db = NfxDb(self.c, specs)
        br = fixbridge.FixBridge(mod)
        if not br.available:
            raise RuntimeError("FixBridge probe failed: route keys missing")
        W = model.Waypoint
        plan = model.FlightPlan(name="FPLX5A GLASS", waypoints=[
            W(id="KSBA", type="airport", lat=34.42621, lon=-119.84037),
            W(id="RZS", type="vor", lat=34.509533, lon=-119.770989),
            W(id="GVO", type="vor", lat=34.53131944, lon=-120.09108889),
            W(id="KSMX", type="airport", lat=34.89892, lon=-120.45758)])
        before = self.c.read("FPLLDSEQ")
        br.publish(plan)
        time.sleep(3)
        self.log("published KSBA RZS GVO KSMX, FPLLDSEQ", before, "->", self.c.read("FPLLDSEQ"))

    def restore(self):
        self.stop_ias.set()
        if self.fake is not None:
            self.fake.terminate()
        if os.path.exists(self.bak):
            sh("sudo systemctl stop fixgw.service")
            pairs = [(self.bak, CFG)] + [(os.path.join(self.dir, os.path.basename(p) + ".bak"), p)
                                         for p in STATES]
            for b, p in pairs:
                sh("rm -f %s && cp -p %s %s" % (p, b, p))
            same = [subprocess.run(["cmp", "-s", b, p]).returncode == 0 for b, p in pairs]
            sh("sudo systemctl start fixgw.service && sleep 6 && "
               "systemctl --user restart pyefis.service && sleep 15")
            self.log("restore: xplane.yaml, flightplan_state.json, persist_state.json back (cmp %s),"
                     " stand-in stopped, fixgw and pyEfis restarted" % same)

    def ias_loop(self):
        while not self.stop_ias.is_set():
            if self.ias is not None:
                try:
                    self.c.write("IAS", self.ias)
                except Exception as e:
                    self.log("IAS write failed", e)
            time.sleep(0.5)

    def bus(self):
        return {k: self.c.read(k) for k in ("XFSTAT", "XFMSG", "XFILL", "IAS", "FPLCOUNT", "FPLLDSEQ")}

    def step(self, n, ias, want, wait=8):
        self.ias = ias
        t0 = time.time()
        while time.time() - t0 < 30:
            time.sleep(1)
            b = self.bus()
            if time.time() - t0 >= wait and want in str(b["XFMSG"]):
                break
        sh("DISPLAY=:0 xdotool mousemove %d %d click 1" % TAB_FPL, check=False)
        time.sleep(2)
        b = self.bus()
        out = os.path.join(self.dir, "step%d.png" % n)
        sh("sh %s %s" % (os.path.join(os.path.dirname(KIT), "grab.sh"), out))
        # x11grab too: either capture can go stale alone (bench notes)
        sh("DISPLAY=:0 ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0 -frames:v 1 %s"
           % out.replace(".png", "_x11.png"), check=False)
        ok = want in str(b["XFMSG"])
        self.log("STEP %d IAS %s: %s %s" % (n, ias, "PASS" if ok else "FAIL", json.dumps(b)))
        return ok

    def run(self):
        with open(LOCK, "a") as lk:
            subprocess.run(["flock", "-w", "300", str(lk.fileno())], pass_fds=(lk.fileno(),))
            self.setup()
        try:
            threading.Thread(target=self.ias_loop, daemon=True).start()
            self.publish()
            self.step(0, None, "XP HELD NO IAS")
            self.step(1, 110.0, "XP HELD IN FLIGHT")
            self.step(2, 20.0, "XP SENT")
        finally:
            with open(LOCK, "a") as lk:
                subprocess.run(["flock", "-w", "300", str(lk.fileno())], pass_fds=(lk.fileno(),))
                self.restore()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="glass")
    Glass(ap.parse_args().dir).run()
