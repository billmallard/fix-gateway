# AER-6954 (MAPNM1) on the Pi 5 hardware bench, which has no screenshot.
# As wpballard, both aer-6954/mapnm1 branches staged, the live map bound to
# MAPRANGE (ladder 2,200,500,1500):
#   flock -w 900 /tmp/pyefis-bench.lock python3 -u pi5_probe.py
# Restarts fixgw and pyEfis (user units), then pulses pyEfis's RANGE + and -
# keys on the bus (TSBTN138, TSBTN137) as the Tessera plugin does for keys
# 12 and 11, and reads MAPRANGE, which the bound map publishes, after each.
import socket, subprocess, time

subprocess.run(["systemctl", "--user", "restart", "fixgw.service"], check=True)
time.sleep(8)
subprocess.run(["systemctl", "--user", "restart", "pyefis.service"], check=True)
time.sleep(40)
s = socket.create_connection(("127.0.0.1", 3490), 5)
f = s.makefile("rb")


def read(key):
    s.sendall(("@r%s\n" % key).encode())
    while True:
        line = f.readline().decode().strip()
        if line.startswith("@r%s;" % key):
            return line.split(";")[1]


def pulse(key):
    for v in ("1", "0"):
        s.sendall(("%s;%s;0\n" % (key, v)).encode())
        time.sleep(0.3)
    time.sleep(1.0)


print("boot MAPRANGE", read("MAPRANGE"), flush=True)
for key in ("TSBTN138", "TSBTN138", "TSBTN138", "TSBTN138",
            "TSBTN137", "TSBTN137", "TSBTN137", "TSBTN137"):
    pulse(key)
    print(key, "MAPRANGE", read("MAPRANGE"), flush=True)
s.close()
