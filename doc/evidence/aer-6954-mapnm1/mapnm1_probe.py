# AER-6954 (MAPNM1): MAPRANGE is the map's range in NM.
#
# As pyefis on the Beelink, both aer-6954/mapnm1 branches staged, the live
# screen's map bound to MAPRANGE on ladder 2,10,50,200,500,2000, and the
# bench's `MAPRANGE = 1` gone from init_data/custom.ini:
#   flock -w 900 /tmp/pyefis-bench.lock python3 -u mapnm1_probe.py <outdir>
# It restarts fixgw and pyEfis first, so frame 0 is the boot. Presses go to
# the panel as the firmware's AD_PRESS (key 10 MAP RANGE, 11 RANGE -, 12
# RANGE +); knob writes go to the bus as the Knobster plugin writes them
# (ENC3 inner). After each step it prints MAPRANGE, the MAP RANGE key's text
# as the Tessera plugin renders it from the bus, and grabs the screen.
import os, socket, subprocess, sys, time

out = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(out, exist_ok=True)
env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
PAGE = os.path.expanduser("~/makerplane/fixgw/config/tessera/page.yaml")
PY = os.path.expanduser("~/pyefis-venv/bin/python")

subprocess.run(["sudo", "systemctl", "restart", "fixgw.service"], check=True)
time.sleep(8)
subprocess.run(["systemctl", "--user", "restart", "pyefis.service"], check=True)
time.sleep(30)

s = socket.create_connection(("127.0.0.1", 3490), 5)
f = s.makefile("rb")


def read(key):
    s.sendall(("@r%s\n" % key).encode())
    while True:
        line = f.readline().decode().strip()
        if line.startswith("@r%s;" % key):
            return line.split(";")[1]


def key_text(value):
    code = ("import json,sys;from fixgw.plugins.tessera import protocol;"
            "from fixgw.plugins.tessera.page import Page;"
            "v=float(sys.argv[2]);"
            "p=json.loads(protocol.layout_payload(Page.load(sys.argv[1]).buttons("
            "lambda k:(v,False,False,False,False,False))));"
                        "print([k for k in p['buttons'] if k['id']==10][0]['gauge']['t'])")
    r = subprocess.run([PY, "-c", code, PAGE, value], capture_output=True, text=True)
    return (r.stdout.strip() or r.stderr.strip().splitlines()[-1])


def grab(name):
    time.sleep(1.5)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab",
                    "-draw_mouse", "0", "-video_size", "1920x1080", "-i",
                    env["DISPLAY"], "-frames:v", "1",
                    os.path.join(out, "frame-%s.png" % name)], env=env, check=True)
    v = read("MAPRANGE")
    print("frame", name, "MAPRANGE", v, "key10", repr(key_text(v)), flush=True)


def press(k):
    port = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
    os.write(port, b"AD_PRESS %d\n" % k)
    os.close(port)


def write(key, value):
    s.sendall(("%s;%s;0\n" % (key, value)).encode())
    time.sleep(0.3)


grab("00-boot")
n = 1
for k in (12, 12, 11, 11, 11, 11, 12):
    press(k)
    grab("%02d-key%d" % (n, k))
    n += 1
press(10)                       # the knob to the map
grab("%02d-key10-focus" % n); n += 1
for _ in range(3):
    write("ENC3", 1)            # inner knob, 1.25x a detent, wider
grab("%02d-inner-x3" % n); n += 1
press(12)
grab("%02d-key12-from-free" % n); n += 1
press(11)
grab("%02d-key11" % n); n += 1
s.close()
