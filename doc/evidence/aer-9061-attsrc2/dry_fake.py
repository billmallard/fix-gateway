"""A dry run's stand-ins for drive.py (ATTSRC2, AER-9061), from XPAPOFF1's
(AER-8977): a netfix server holding the bus keys, with an autopilot that
engages on APCMD and flies the bug, and an X-Plane that answers RREF. HEAD is
the true heading plus MAGVAR, as the branch's mavlink writes it. It checks the
driver's own code paths, nothing of the gateway's.

    dry_fake.py <netfix port> <xplane port> <seconds> [dev]

With ``dev``, HEAD is the true heading unchanged, as dev's mavlink wrote it.
"""
import socket
import socketserver
import struct
import sys
import threading
import time

NF_PORT, XP_PORT, DUR = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
DEV = sys.argv[4:] == ["dev"]
BUS = {"APENG": "False", "FDENG": "False", "APLAT": "", "APVERT": "", "APMSG": "",
       "APCAPS": "AP,FD,LVL,HDG,NAV,VS,ALT,DISC", "APDISCSRC": "", "ILENG": "False",
       "ILMSG": "", "ILCAPS": "HDG,TRK,ALT,VS", "HEADBUG": "0", "ALTSEL": "0", "ROLL": "0",
       "PITCH": "0", "HEAD": "100", "MAGVAR": "-11.6", "ALT": "8000", "VS": "0", "IAS": "150", "APCMD": "4 AP"}
SIM = {"servos_on": 0.0, "fd_mode": 0.0, "hdg_mode": 0.0, "hdg_dial": 90.0, "fd_roll": 0.0,
       "override": 0.0, "yoke_roll": 0.0, "yoke_pitch": 0.05, "phi": 0.0, "psi_mag": 100.0, "psi": 111.6, "magvar": 11.6,
       "ias": 150.0, "alt": 8000.0}
NAMES = {"sim/cockpit2/autopilot/servos_on": "servos_on",
         "sim/cockpit2/autopilot/flight_director_mode": "fd_mode",
         "sim/cockpit2/autopilot/heading_mode": "hdg_mode",
         "sim/cockpit2/autopilot/heading_dial_deg_mag_pilot": "hdg_dial",
         "sim/cockpit2/autopilot/flight_director_roll_deg": "fd_roll",
         "sim/operation/override/override_joystick": "override",
         "sim/joystick/yoke_roll_ratio": "yoke_roll",
         "sim/joystick/yoke_pitch_ratio": "yoke_pitch",
         "sim/flightmodel/position/phi": "phi",
         "sim/flightmodel/position/mag_psi": "psi_mag",
         "sim/flightmodel/position/psi": "psi",
         "sim/flightmodel/position/magnetic_variation": "magvar",
         "sim/flightmodel/position/indicated_airspeed": "ias",
         "sim/cockpit2/gauges/indicators/altitude_ft_pilot": "alt"}
SUBS = {}           # index -> name
LOCK = threading.Lock()
CLIENT = [None]


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        for raw in self.rfile:
            line = raw.decode().strip()
            with LOCK:
                if line.startswith("@r"):
                    k = line[2:]
                    reply = "@r%s;%s;00000" % (k, BUS.get(k, ""))
                elif line.startswith("@w"):
                    k, v = line[2:].split(";", 1)
                    BUS[k] = v
                    if k == "APCMD":
                        verb = v.split()[1]
                        if verb == "AP":
                            on = BUS["APENG"] != "True"
                            BUS["APENG"] = BUS["ILENG"] = str(on)
                            BUS["APDISCSRC"] = "" if on else "PILOT"
                        elif verb in ("HDG",):
                            BUS["APLAT"] = verb
                        elif verb in ("ALT",):
                            BUS["APVERT"] = verb
                    reply = "@w%s;%s" % (k, v)
                else:
                    reply = "@?"
            self.wfile.write((reply + "\n").encode())


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def xplane():
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.bind(("127.0.0.1", XP_PORT))
    u.settimeout(0.05)
    last_send, on_since = 0.0, None
    end = time.time() + DUR
    while time.time() < end:
        try:
            data, addr = u.recvfrom(2048)
            head = data[:4]
            if head == b"RREF":
                CLIENT[0] = addr        # replies go to the subscriber
                freq, idx = struct.unpack_from("<ii", data, 5)
                name = NAMES.get(data[13:].split(b"\x00")[0].decode())
                if name and freq:
                    SUBS[idx] = name
            elif head == b"CMND":
                cmd = data[5:].decode()
                with LOCK:
                    if cmd == "sim/autopilot/fdir_on":
                        SIM["fd_mode"] = 1.0
                    elif cmd == "sim/autopilot/servos_on":
                        SIM["servos_on"], SIM["fd_mode"] = 1.0, 2.0
                    elif cmd == "sim/autopilot/servos_fdir_off":
                        SIM["servos_on"] = SIM["fd_mode"] = 0.0
                    elif cmd == "sim/autopilot/heading_up":
                        SIM["hdg_dial"] = (SIM["hdg_dial"] + 1) % 360
                    elif cmd == "sim/autopilot/heading_down":
                        SIM["hdg_dial"] = (SIM["hdg_dial"] - 1) % 360
            elif head == b"DREF":
                value = struct.unpack_from("<f", data, 5)[0]
                name = NAMES.get(data[9:].split(b"\x00")[0].decode())
                if name:
                    SIM[name] = value
        except socket.timeout:
            pass
        now = time.time()
        with LOCK:
            # the branch's adapter: ours engaged, X-Plane's off a moment later
            xp_on = SIM["servos_on"] == 1.0 or SIM["fd_mode"] >= 1.0
            if BUS["APENG"] == "True" and xp_on:
                on_since = on_since or now
                if now - on_since > 0.3:
                    BUS["APMSG"] = "X-Plane's own {} came on: turned off".format(
                        "AP and FD" if SIM["servos_on"] == 1.0 else "FD")
                    SIM["servos_on"] = SIM["fd_mode"] = 0.0
            else:
                on_since = None
            # the heading follows the bug: ours's, or X-Plane's own
            if BUS["APENG"] == "True":
                goal = float(BUS["HEADBUG"])
            elif SIM["servos_on"] == 1.0 and SIM["override"] == 0.0:
                goal = SIM["hdg_dial"]
            else:
                goal = SIM["psi_mag"]
            d = ((goal - SIM["psi_mag"] + 540.0) % 360.0) - 180.0
            SIM["phi"] = max(-20.0, min(20.0, d))
            SIM["psi_mag"] = (SIM["psi_mag"] + max(-0.3, min(0.3, d * 0.05))) % 360.0
            SIM["psi"] = (SIM["psi_mag"] + SIM["magvar"]) % 360.0
            var = 0.0 if DEV else float(BUS["MAGVAR"])
            BUS["HEAD"] = str(round((SIM["psi"] + var) % 360.0, 2))
        if CLIENT[0] and now - last_send > 0.1:
            last_send = now
            payload = b"".join(struct.pack("<if", i, SIM[n]) for i, n in SUBS.items())
            u.sendto(b"RREF\x00" + payload, CLIENT[0])


srv = Server(("127.0.0.1", NF_PORT), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
xplane()
srv.shutdown()
