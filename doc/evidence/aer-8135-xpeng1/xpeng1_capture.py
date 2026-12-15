"""XPENG1 bench capture (AER-8135): read the engine and fuel keys off the
Beelink's fixgw (netfix, 127.0.0.1:3490) and, on its own UDP port, the raw
X-Plane datarefs behind them plus independent twins, for N seconds.

  python3 xpeng1_capture.py <xplane_ip> <seconds> > capture.jsonl
"""
import json, socket, struct, sys, time

XP = (sys.argv[1], 49000)
DUR = float(sys.argv[2])
KEYS = ("TACH1 MAP1 OILP1 OILT1 FUELF1 FUELP1 FUELQ1 FUELQ2 "
        "CHT11 CHT12 CHT13 CHT14 CHT15 CHT16 "
        "EGT11 EGT12 EGT13 EGT14 EGT15 EGT16 IAS").split()
E = "sim/cockpit2/engine/indicators/"
RAW = [
    E + "engine_speed_rpm[0]", E + "MPR_in_hg[0]", E + "oil_pressure_psi[0]",
    E + "oil_temperature_deg_C[0]", E + "fuel_flow_kg_sec[0]",
    E + "fuel_pressure_psi[0]", "sim/cockpit2/fuel/fuel_quantity[0]",
    "sim/cockpit2/fuel/fuel_quantity[1]",
    "sim/flightmodel2/engines/CHT_CYL_cel[0]", "sim/flightmodel2/engines/EGT_CYL_cel[0]",
    # independent twins
    "sim/flightmodel/engine/ENGN_tacrad[0]",          # rad/s
    "sim/cockpit2/engine/indicators/CHT_CYL_deg_cel[0]",  # follows _CHT_is_C
    "sim/cockpit2/engine/indicators/EGT_CYL_deg_cel[0]",  # follows _EGT_is_C
    "sim/flightmodel/engine/ENGN_oil_temp_c[0]",
    "sim/aircraft/weight/acf_m_fuel_tot",             # kg, full
    "sim/aircraft/overflow/acf_tank_rat[0]",
    "sim/aircraft/overflow/acf_tank_rat[1]",
    "sim/flightmodel/weight/m_fuel[0]",               # kg, tank 0
    # the .acf unit flags, if X-Plane publishes them under these names
    "sim/aircraft/engine/acf_oilT_is_C",
    "sim/aircraft/engine/acf_CHT_is_C",
    "sim/aircraft/engine/acf_EGT_is_C",
]
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
u.bind(("0.0.0.0", 0))
u.settimeout(0.2)
def sub(freq):
    for i, d in enumerate(RAW):
        u.sendto(b"RREF\x00" + struct.pack("<ii", freq, 500 + i)
                 + d.encode().ljust(400, b"\x00"), XP)
sub(5)
n = socket.create_connection(("127.0.0.1", 3490), timeout=3)
nf = n.makefile("rwb")
raw = {}
t0 = time.time(); last = 0
try:
    while time.time() - t0 < DUR:
        try:
            data, _ = u.recvfrom(4096)
            if data[:4] == b"RREF":
                p = data[5:]
                for o in range(0, len(p) - 7, 8):
                    i, v = struct.unpack_from("<if", p, o)
                    if 500 <= i < 500 + len(RAW):
                        raw[RAW[i - 500]] = v
        except socket.timeout:
            pass
        if time.time() - last >= 5:
            last = time.time()
            bus = {}
            for k in KEYS:
                n.sendall(("@r" + k + "\n").encode())
                parts = nf.readline().decode().strip().split(";")
                bus[k] = [float(parts[1]), parts[2]] if len(parts) > 2 else parts
            print(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "bus": bus, "raw": dict(raw)}), flush=True)
finally:
    sub(0)
