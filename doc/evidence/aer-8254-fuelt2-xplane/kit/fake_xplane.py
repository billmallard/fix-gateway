"""A stand-in X-Plane for rehearsing session.sh --dry off the flying window.

Answers RREF subscriptions at their rate and applies DREF writes to the
tank datarefs drive.py uses (m_fuel[n] sets fuel_quantity[n], both kg).  It
proves the harness runs end to end; the real sim is the evidence.

Usage: fake_xplane.py [--port 49047]
"""
import argparse
import socket
import struct
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49047)
a = ap.parse_args()
state = {"sim/cockpit2/fuel/fuel_quantity[0]": 80.0, "sim/cockpit2/fuel/fuel_quantity[1]": 78.0}
subs = {}                      # (addr, index) -> (path, hz)
lock = threading.Lock()
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))


def sender():
    while True:
        with lock:
            by_addr = {}
            for (addr, idx), (path, hz) in subs.items():
                if hz > 0:
                    by_addr.setdefault(addr, []).append((idx, float(state.get(path, 0.0))))
        for addr, items in by_addr.items():
            for k in range(0, len(items), 100):
                body = b"".join(struct.pack("<if", i, v) for i, v in items[k:k + 100])
                sock.sendto(b"RREF," + body, addr)
        time.sleep(0.1)


threading.Thread(target=sender, daemon=True).start()
print("fake X-Plane on 127.0.0.1:%d" % a.port, flush=True)
while True:
    d, addr = sock.recvfrom(1024)
    if d[:4] == b"RREF":
        hz, idx = struct.unpack("<ii", d[5:13])
        path = d[13:413].split(b"\0", 1)[0].decode()
        with lock:
            subs[(addr, idx)] = (path, hz)
    elif d[:4] == b"DREF":
        v = struct.unpack("<f", d[5:9])[0]
        path = d[9:509].split(b"\0", 1)[0].decode()
        with lock:
            state[path.replace("flightmodel/weight/m_fuel", "cockpit2/fuel/fuel_quantity")] = v
        print("DREF", path, v, flush=True)
