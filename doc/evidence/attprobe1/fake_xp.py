"""A stand-in X-Plane for rehearsing attprobe.py: RREF, DREF, CMND on one UDP port."""
import math, socket, struct, sys, time
port = int(sys.argv[1]); speed = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", port)); s.settimeout(0.01)
subs = {}   # index -> name
d = {"sim/flightmodel/position/theta": 2.0, "sim/flightmodel/position/phi": 0.0, "sim/flightmodel/position/mag_psi": 120.0,
     "sim/flightmodel/position/indicated_airspeed": 110.0, "sim/flightmodel/position/true_airspeed": 62.0,
     "sim/flightmodel/misc/h_ind": 8000.0, "sim/time/paused": 0.0, "sim/cockpit2/autopilot/electric_trim_on": 1.0,
     "sim/cockpit2/engine/actuators/throttle_ratio_all": 0.6, "sim/operation/override/override_joystick": 1.0}
client = None; last = time.time(); t_send = 0
OV = "sim/operation/override/"
def g(k): return d.get(k, 0.0)
while True:
    try:
        data, addr = s.recvfrom(2048)
        client = addr
        if data[:4] == b"RREF":
            hz, i = struct.unpack("<ii", data[5:13]); subs[i] = data[13:].split(b"\0")[0].decode()
        elif data[:4] == b"DREF":
            val, = struct.unpack("<f", data[5:9]); d[data[9:].split(b"\0")[0].decode()] = val
        elif data[:4] == b"CMND":
            c = data[5:].split(b"\0")[0].decode()
            if c.endswith("servos_on"): d["sim/cockpit2/autopilot/servos_on"] = 1; d["sim/cockpit/autopilot/autopilot_mode"] = 2
            if c.endswith("servos_fdir_off"): d["sim/cockpit2/autopilot/servos_on"] = 0; d["sim/cockpit/autopilot/autopilot_mode"] = 0
            if c.endswith("fdir_on"): d["sim/cockpit/autopilot/autopilot_mode"] = 1
            if c.endswith("/heading"): d["sim/cockpit2/autopilot/heading_mode"] = 1
            if c.endswith("altitude_hold"): d["sim/cockpit2/autopilot/altitude_mode"] = 6
            if c.endswith("vertical_speed"): d["sim/cockpit2/autopilot/altitude_mode"] = 4
            if c.endswith("pitch_sync"): d["sim/cockpit2/autopilot/altitude_mode"] = 3
    except socket.timeout:
        pass
    now = time.time(); dt = (now - last) * speed; last = now
    servos = g("sim/cockpit2/autopilot/servos_on") > 0.5
    fdp = g(OV + "override_flightdir") > 0.5 or g(OV + "override_flightdir_ptch") > 0.5
    fdr = g(OV + "override_flightdir") > 0.5 or g(OV + "override_flightdir_roll") > 0.5
    if not fdp: d["sim/cockpit/autopilot/flight_director_pitch"] = 2.0 - 0.002 * (g("sim/flightmodel/misc/h_ind") - g("sim/cockpit2/autopilot/altitude_dial_ft"))
    if not fdr: d["sim/cockpit/autopilot/flight_director_roll"] = 0.0
    th = g("sim/flightmodel/position/theta"); ph = g("sim/flightmodel/position/phi")
    if g(OV + "override_autopilot") > 0.5:
        th += 40.0 * (g("sim/joystick/servo_pitch_ratio") + g("sim/joystick/yoke_pitch_ratio")) * dt
        ph += 100.0 * g("sim/joystick/servo_roll_ratio") * dt
        d["sim/cockpit2/controls/total_pitch_ratio"] = g("sim/joystick/servo_pitch_ratio") + g("sim/joystick/yoke_pitch_ratio")
    elif servos:
        th += (g("sim/cockpit/autopilot/flight_director_pitch") - th) * min(1.0, dt / 1.2)
        ph += (g("sim/cockpit/autopilot/flight_director_roll") - ph) * min(1.0, dt / 1.0)
    d["sim/flightmodel/position/theta"] = th; d["sim/flightmodel/position/phi"] = ph
    vy = g("sim/flightmodel/position/true_airspeed") * math.sin(math.radians(th - 2.0))
    d["sim/flightmodel/position/local_vy"] = vy; d["sim/flightmodel/position/vh_ind_fpm"] = vy * 196.85
    d["sim/flightmodel/misc/h_ind"] = g("sim/flightmodel/misc/h_ind") + vy * 3.28084 * dt
    d["sim/time/total_flight_time_sec"] = g("sim/time/total_flight_time_sec") + dt
    if client and now - t_send >= 0.05:
        t_send = now
        body = b"".join(struct.pack("<if", i, float(g(n))) for i, n in sorted(subs.items()))
        s.sendto(b"RREF," + body, client)
