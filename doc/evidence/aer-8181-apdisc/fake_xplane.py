"""A stand-in X-Plane for dry runs of this harness only: not evidence of
X-Plane's behaviour.

Answers RREF subscriptions at 10 Hz with a GFC-700 in HDG/ALT cruise. The
servos come on 3 s after the first subscription. CMND servos_off_any and
servos_on move them; DREF rel_otto 6 drops them and refuses servos_on until
rel_otto 0. xpbench/guard/watch_servos starts at 0 and goes to 1 1.5 s
after the servos come on, as the driver arms it once it sees the autopilot
couple (session 52a33377c3d2). While it is 1, servos dropping "pauses" the
sim and it answers nothing more, as the real session ends. Every other dataref reads 0. Stdlib only.

Usage: fake_xplane.py [--port 49100]
"""
import argparse
import socket
import struct
import time

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=49100)
a = ap.parse_args()

VALUES = {
    "fd_mode": 2, "heading_status": 2, "altitude_hold_status": 2,
    "alt_hold": 7000, "altitude_dial_ft": 7000, "airspeed_dial_kts": 110,
    "heading_dial_deg_mag_pilot": 140, "barometer_setting_in_hg_pilot": 29.92,
    "HSI_source_select_pilot": 2, "hsi_display_horizontal_pilot": 1,
    "preconfigured_ap_type": 2, "indicated_airspeed": 110, "h_ind": 7000,
}
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", a.port))
sock.settimeout(0.1)
subs = {}           # (addr) -> {index: dref}
servos, failed, first = 0, False, None
guard, tripped, engaged_at = 0, False, None
last = 0.0
while True:
    try:
        data, addr = sock.recvfrom(2048)
    except socket.timeout:
        data = None
    if data and data[:4] == b"RREF":
        _h, freq, index, path = struct.unpack("<4sxii400s", data[:413])
        dref = path.rstrip(b"\x00").decode()
        if freq == 0:
            subs.get(addr, {}).pop(index, None)
        else:
            subs.setdefault(addr, {})[index] = dref
        first = first or time.time()
    elif data and data[:4] == b"CMND":
        cmd = data[5:].rstrip(b"\x00").decode()
        if cmd.endswith("servos_off_any"):
            servos = 0
        elif cmd.endswith("/servos_on") and not failed:
            servos = 1
        print("CMND", cmd, "servos", servos, flush=True)
    elif data and data[:4] == b"DREF":
        _h, value, path = struct.unpack("<4sxf500s", data[:509])
        dref = path.rstrip(b"\x00").decode()
        if dref == "xpbench/guard/watch_servos":
            guard = int(value)
        if dref.endswith("rel_otto"):
            failed = value == 6
            if failed:
                servos = 0
        print("DREF", dref, value, "servos", servos, flush=True)
    if first and servos == 0 and not failed and time.time() - first > 3 \
            and last and first > 0:
        servos, first = 1, -1.0         # once: the driver's engage
        engaged_at = time.time()
    if engaged_at and time.time() - engaged_at > 1.5:
        guard, engaged_at = 1, None     # the driver arms the guard
    if guard and servos == 0 and first == -1.0 and not tripped:
        tripped = True
        print("GUARD autopilot servos dropped -- paused", flush=True)
    if time.time() - last >= 0.1 and not tripped:
        last = time.time()
        for addr, refs in subs.items():
            body = b""
            for index, dref in refs.items():
                name = dref.rsplit("/", 1)[-1]
                v = (servos if name == "servos_on" else guard if dref == "xpbench/guard/watch_servos"
                     else VALUES.get(name, 0))
                body += struct.pack("<If", index, float(v))
            for i in range(0, len(body), 8 * 100):
                sock.sendto(b"RREF," + body[i:i + 800], addr)
