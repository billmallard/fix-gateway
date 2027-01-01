"""BOX3 bench read-back (AER-8974). Run from an unpacked branch tree:
    PYTHONPATH=src python3 tools/host_health_readback.py
Loads the branch's shipped database, runs the host_health plugin's passes
against this computer's real sysfs, prints the five keys and their flags,
then repeats with a simulated stopped fan (files under /tmp) and the shipped
CAS catalogue, and prints the CAS lines. Touches no running gateway."""
import os
import tempfile
import time

import yaml

import fixgw.database as database
from fixgw.plugins import cas, host_health

KEYS = ("DSPTEMP1", "DSPFAN1", "DSPSLOW1", "DSPFANF1", "DSPHOT1")


def show(label):
    print("--", label)
    for k in KEYS:
        v, _a, old, bad, fail, _s = database.read(k)
        print("   {:9} {!r:8} {}".format(k, v, "FAIL" if fail else "valid"))


def cas_lines():
    return [database.read(k)[0] for k in cas.SLOT_KEYS if database.read(k)[0]]


database.init("src/fixgw/config/database.yaml")
while True:
    try:
        database.get_raw_item("ZZLOADER")
        break
    except KeyError:
        time.sleep(0.1)
with open("src/fixgw/config/connections/host_health.yaml") as f:
    hh = yaml.safe_load(f)["host_health"]

p = host_health.Plugin("host_health", dict(hh), None)
for i in range(3):
    p.publish(p.monitor.step(float(i * 2)))
    time.sleep(2)
show("real sensors, 3 passes 2 s apart")
for k, v in p.status.items():
    print("   status {}: {}".format(k, v))

d = tempfile.mkdtemp()
open(os.path.join(d, "rpm"), "w").write("0\n")
open(os.path.join(d, "pwm"), "w").write("120\n")
sim = dict(hh, fan_rpm_file=os.path.join(d, "rpm"),
           fan_pwm_file=os.path.join(d, "pwm"))
p = host_health.Plugin("host_health", sim, None)
with open("src/fixgw/config/connections/cas.yaml") as f:
    c = cas.Plugin("cas", yaml.safe_load(f)["cas"], None)
c.setup()
now = 0.0
c.step(now=now)
database.write("CASACK", database.read("CASSEQ")[0])
for t in (0.0, 10.0, 20.0, 30.0):
    p.publish(p.monitor.step(t))
    now += 10.0
    c.step(now=now)
    print("-- simulated fan drive 120, 0 RPM, t={:.0f} s: DSPFANF1={} CAS={}"
          .format(t, database.read("DSPFANF1")[0], cas_lines()))
open(os.path.join(d, "rpm"), "w").write("2800\n")
p.publish(p.monitor.step(32.0))
c.step(now=now + 2)
print("-- simulated fan turning 2800 RPM: DSPFANF1={} CAS={}"
      .format(database.read("DSPFANF1")[0], cas_lines()))
