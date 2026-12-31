# AER-9544 (HIDMAP1): a virtual uhid panel drives the live bench gateway's
# hidmap plugin, and through it pyEfis's knob.
#
# On the Beelink, with fix-gateway on the hidmap branch, HIDMAP on and
# KNOBSTER off (run.sh sets both and puts them back):
#   1. the plugin waits for a device that is not there, then connects when
#      the virtual panel (tools/hidmap_virtual_panel.py) is created;
#   2. the BARO focus binding (TSBTN136) gives pyEfis's knob to the baro
#      setting, and five dial steps raise BARO 0.01 inHg each;
#   3. the selector writes ANLG1 0.0 / 0.5 / 1.0 by position;
#   4. button 2 (BTN4) is held, and the panel is unplugged while it is held:
#      BTN4 must go False and the plugin must show disconnected;
#   5. the panel is created again: the plugin reconnects with no restart,
#      and after the focus press five steps down put BARO back;
#   6. button 1 (BTN3, pyEfis's encoder push) goes True and False;
#   7. a 3-byte report (one byte too long) is dropped and counted in the
#      plugin's status. A short one never reaches hidraw: kernel 7.0 drops
#      it itself ("Event data for report 0 was too short").
# Frames are taken by run.sh at the marks this script prints.
import json
import os
import subprocess
import sys
import time

import socket

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = sys.argv[1]
PANEL_LOG = sys.argv[2]

s = socket.create_connection(("127.0.0.1", 3490), 5)
f = s.makefile("rb")
ok = True


def ask(cmd, prefix):
    s.sendall(cmd.encode() + b"\n")
    while True:
        line = f.readline().decode().strip()
        if line.startswith(prefix):
            return line


def read(key):
    return ask("@r" + key, "@r" + key + ";").split(";")[1]


def status():
    text = ask("@xstatus", "@xstatus;")[len("@xstatus;"):]

    # status.get_dict() names each plugin "Connection: <name>"
    return json.loads(text).get("Connection: hidmap", {})


def wait(what, cond, timeout=8.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = cond()
        if v:
            return True
        time.sleep(0.1)
    print("TIMEOUT waiting for", what, flush=True)
    return False


def check(label, good):
    global ok
    ok &= bool(good)
    print("CHECK", "ok  " if good else "FAIL", label, flush=True)


def mark(name):
    print("MARK", name, time.strftime("%H:%M:%S"), flush=True)
    time.sleep(1.2)  # run.sh grabs a frame here


def show(label):
    st = status()
    print("STATUS", label, json.dumps(st), flush=True)
    return st


def pulse(key):
    s.sendall("{};1;0\n".format(key).encode())
    time.sleep(0.2)
    s.sendall("{};0;0\n".format(key).encode())
    time.sleep(0.6)


def baro():
    return round(float(read("BARO")), 2)


st = show("before the panel exists")
check("plugin waits with no device: Connected false", st.get("Connected") is False)

log = open(PANEL_LOG, "w")
panel = subprocess.Popen(
    ["sudo", "-n", "python3", "-u", TOOL], stdin=subprocess.PIPE, stdout=log,
    stderr=subprocess.STDOUT, text=True,
)


def say(line):
    print("PANEL", line, flush=True)
    panel.stdin.write(line + "\n")
    panel.stdin.flush()


check("plugin connects to the new device", wait("Connected", lambda: status().get("Connected")))
show("connected")
start = baro()
print("BARO at start", start, flush=True)
mark("before")

pulse("TSBTN136")
mark("focused")
say("turn 5")
check("five dial steps raise BARO 0.05", wait("BARO +0.05", lambda: baro() == round(start + 0.05, 2), 6))
print("BARO after turn 5:", baro(), flush=True)
mark("turned")

for pos, want in (("2", 0.5), ("3", 1.0), ("1", 0.0)):
    say("select " + pos)
    check("selector position %s writes ANLG1 %s" % (pos, want),
          wait("ANLG1", lambda: abs(float(read("ANLG1")) - want) < 1e-6, 3))

say("press 2")
check("button 2 held: BTN4 True", wait("BTN4 True", lambda: read("BTN4") in ("True", "1"), 3))
say("unplug")
check("unplug while held: BTN4 False", wait("BTN4 False", lambda: read("BTN4") in ("False", "0"), 4))
check("unplug: plugin shows disconnected", wait("disconnected", lambda: status().get("Connected") is False, 4))
st = show("unplugged")
mark("unplugged")
say("release 2")
say("sleep 3")
say("plug")
check("replug: reconnected with no restart",
      wait("reconnected", lambda: status().get("Connected") and status().get("Connections", 0) >= 2, 10))
show("replugged")
check("after replug, BTN4 still False", read("BTN4") in ("False", "0"))

pulse("TSBTN136")
say("turn -5")
check("after replug, five steps down put BARO back",
      wait("BARO back", lambda: baro() == start, 6))
print("BARO after turn -5:", baro(), flush=True)
mark("after_replug")

say("press 1")
check("button 1: BTN3 True", wait("BTN3 True", lambda: read("BTN3") in ("True", "1"), 3))
say("release 1")
check("button 1: BTN3 False", wait("BTN3 False", lambda: read("BTN3") in ("False", "0"), 3))

before = status().get("Dropped reports", 0)
say("raw 01 04 00")
check("a 3-byte report is dropped and counted",
      wait("dropped", lambda: status().get("Dropped reports", 0) == before + 1, 3))
st = show("end")
check("no other report dropped", st.get("Dropped reports") == before + 1)

say("quit")
panel.stdin.close()
panel.wait(10)
log.close()
print("BARO at end", baro(), "start", start, flush=True)
print("RESULT", "PASS" if ok else "FAIL", flush=True)
s.close()
sys.exit(0 if ok else 1)
