"""A stand-in for the bench, for drive.py's dry run (APTRIM1, AER-8979):
plumbing only, it says nothing about X-Plane or ArduPlane.

- X-Plane on UDP ``--xp-port``: answers RREF subscriptions with the trim
  ratio, pitch, bank and paused; each CMND pitch_trim_up or _down moves the
  trim ratio 0.01 (ignored with ``--no-cmnd``); a DREF of elevator_trim sets
  it, any other DREF is taken and ignored.
- netfix on TCP ``--netfix-port``: ``@r`` and ``@w`` on a dict. AP, LVL, HDG,
  ALT on APCMD act as the guidance computer does, in outline. Engaged, the
  servo's effort ILPEFF is ``-GAIN * (trim - trim_neutral)`` (a trim too nose
  up is held nose down) and APTRIM is the real ``trim.Trim`` verdict, with
  the CAS slot the CAS plugin would write. A disconnect pitches the airplane
  by ``-effort * PITCH_PER_PCT`` deg over a second.

    PYTHONPATH=src python3 fake_bench.py --xp-port 49190 --netfix-port 3590
"""
import argparse
import socket
import socketserver
import struct
import threading
import time

from fixgw.plugins.guidance import trim

ap = argparse.ArgumentParser()
ap.add_argument("--xp-port", type=int, default=49190)
ap.add_argument("--netfix-port", type=int, default=3590)
ap.add_argument("--trim0", type=float, default=0.6, help="the trim ratio at the start")
ap.add_argument("--no-cmnd", action="store_true", help="ignore trim commands (DREF only)")
a = ap.parse_args()

GAIN = 120.0            # % of effort per unit of trim ratio away from neutral
NEUTRAL = 0.1           # the ratio at which the servo holds nothing
PITCH_PER_PCT = 0.5     # deg of pitch-up per % of nose-down effort let go
LOCK = threading.Lock()
S = {"trim": a.trim0, "theta": 0.0, "phi": 0.0, "eng": False, "lat": "", "vert": "",
     "kick": None}
DB = {"APCAPS": "AP,FD,LVL,HDG,NAV,VS,ALT,DISC", "ILCAPS": "HDG,TRK,ALT,VS", "APENG": "False",
      "ILENG": "False", "APLAT": "", "APVERT": "", "APMSG": "", "APCMD": "0 DISC", "APTRIM": "0",
      "ILPEFF": "0.0", "ROLL": "0.0", "PITCH": "0.0", "ALT": "8000.0", "VS": "0.0",
      "IAS": "110.0", "HEAD": "90.0", "APDISCSRC": "", "ILMSG": "", "HEADBUG": "90",
      "ALTSEL": "8000"}
for n in range(1, 13):
    DB["CASMSG%d" % n] = ""
M = trim.Trim()


def effort():
    return max(-100.0, min(100.0, -GAIN * (S["trim"] - NEUTRAL)))


def model():
    t0 = time.time()
    while True:
        now = time.time() - t0
        with LOCK:
            e = effort() if S["eng"] else 0.0
            DB["ILPEFF"] = "%.1f" % e
            v = M.update(e if S["eng"] else None, 0.0, S["eng"], now)
            DB["APTRIM"] = str(v)
            DB["CASMSG1"] = ("2|0|APTRIMDN|AP TRIM|TRIM NOSE DOWN" if v == trim.NOSE_DOWN else
                             "2|0|APTRIMUP|AP TRIM|TRIM NOSE UP" if v == trim.NOSE_UP else "")
            if S["kick"] is not None:
                k_t, k_deg = S["kick"]
                frac = min(1.0, (now - k_t) / 1.0)
                S["theta"] = k_deg * frac
                if now - k_t > 6.0:
                    S["kick"] = None
            elif S["eng"]:
                S["theta"] += (0.0 - S["theta"]) * 0.1
            DB["PITCH"] = "%.2f" % S["theta"]
        time.sleep(0.1)


def act(verb):
    now = time.time()
    if verb in ("AP", "LVL"):
        if S["eng"] and verb == "AP":
            e = effort()
            S["eng"] = False
            S["kick"] = (now - T0, -e * PITCH_PER_PCT)
            DB.update(APENG="False", ILENG="False", APLAT="", APVERT="", APDISCSRC="PILOT")
        else:
            S["eng"] = True
            DB.update(APENG="True", ILENG="True", APLAT="LVL" if verb == "LVL" else "ROL",
                      APVERT="LVL" if verb == "LVL" else "VS", APDISCSRC="")
    elif verb == "HDG" and S["eng"]:
        DB["APLAT"] = "HDG"
    elif verb == "ALT" and S["eng"]:
        DB["APVERT"] = "ALT"


T0 = time.time()


class Netfix(socketserver.StreamRequestHandler):
    def handle(self):
        for raw in self.rfile:
            line = raw.decode().strip()
            with LOCK:
                if line.startswith("@r"):
                    k = line[2:]
                    reply = "@r%s;%s;00000" % (k, DB.get(k, ""))
                elif line.startswith("@w"):
                    k, _, v = line[2:].partition(";")
                    DB[k] = v
                    if k == "APCMD" and len(v.split()) > 1:
                        act(v.split()[1])
                    reply = "@w%s" % k
                else:
                    reply = "@x"
            self.wfile.write((reply + "\n").encode())


def xplane():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", a.xp_port))
    s.settimeout(0.1)
    subs = {}       # (addr, idx) -> name
    last = 0.0
    while True:
        try:
            data, addr = s.recvfrom(2048)
            if data.startswith(b"RREF"):
                freq, idx, name = struct.unpack("<ii400s", data[5:413])
                if freq:
                    subs[(addr, idx)] = name.rstrip(b"\0").decode()
                else:
                    subs.pop((addr, idx), None)
            elif data.startswith(b"DREF"):
                value, name = struct.unpack("<f500s", data[5:509])
                if name.rstrip(b"\0") == b"sim/cockpit2/controls/elevator_trim":
                    with LOCK:
                        S["trim"] = max(-1.0, min(1.0, value))
            elif data.startswith(b"CMND") and not a.no_cmnd:
                name = data[5:].rstrip(b"\0").decode()
                with LOCK:
                    if name.endswith("pitch_trim_up"):
                        S["trim"] = min(1.0, S["trim"] + 0.01)
                    elif name.endswith("pitch_trim_down"):
                        S["trim"] = max(-1.0, S["trim"] - 0.01)
        except socket.timeout:
            pass
        if time.time() - last >= 0.1:
            last = time.time()
            vals = {"sim/cockpit2/controls/elevator_trim": S["trim"],
                    "sim/flightmodel/position/theta": S["theta"],
                    "sim/flightmodel/position/phi": S["phi"], "sim/time/paused": 0.0}
            by_addr = {}
            for (addr, idx), name in subs.items():
                by_addr.setdefault(addr, b"")
                by_addr[addr] += struct.pack("<if", idx, vals.get(name, 0.0))
            for addr, body in by_addr.items():
                s.sendto(b"RREF," + body, addr)


threading.Thread(target=model, daemon=True).start()
threading.Thread(target=xplane, daemon=True).start()
socketserver.ThreadingTCPServer.allow_reuse_address = True
srv = socketserver.ThreadingTCPServer(("127.0.0.1", a.netfix_port), Netfix)
srv.daemon_threads = True
print("fake bench: X-Plane udp %d, netfix tcp %d" % (a.xp_port, a.netfix_port), flush=True)
srv.serve_forever()
