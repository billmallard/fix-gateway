"""SITLAP1, Bill's question (AER-8434, 2026-12-20): ALT hold with the pilot's
throttle pulled back. SITL's own plane model, ArduPlane holding an altitude in
GUIDED on pitch alone (SERVO3 a pass-through of the pilot's lever,
TECS_SPDWEIGHT 0), as the bench run configures it. Logs airspeed, pitch,
altitude and throttle each second. Usage: lowpower.py <dir> <throttle %> [spdweight]"""
import csv, math, os, subprocess, sys, time
from pymavlink import mavutil
A = mavutil.mavlink
KIT = os.path.join(os.environ["AGENT_HOME"], "AER-8093", "sitl")
D = os.path.abspath(sys.argv[1]); os.makedirs(D, exist_ok=True)
THR = float(sys.argv[2]); SPDW = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
sitl = subprocess.Popen([os.path.join(KIT, "arduplane.official"), "-w", "-M", "plane", "-O",
                         "34.4258,-119.8403,3,250", "--defaults", os.path.join(KIT, "plane.parm"), "-I", "13"],
                        cwd=D, stdout=open(D + "/sitl.log", "w"), stderr=subprocess.STDOUT)
time.sleep(1.5)
m = mavutil.mavlink_connection("tcp:127.0.0.1:5890", source_system=255)
st = {}; t0 = time.time(); rows = []
def ev(*a): print("%6.1f" % (time.time() - t0), *a, flush=True)
def pump(sec, rc=None):
    end = time.time() + sec; last = 0
    while time.time() < end:
        if rc and time.time() - last > 0.3:
            m.mav.rc_channels_override_send(m.target_system, m.target_component, 0, 0, rc, 0, 0, 0, 0, 0); last = time.time()
        msg = m.recv_match(blocking=True, timeout=0.2)
        if msg is None: continue
        t = msg.get_type()
        if t == "HEARTBEAT" and msg.type == A.MAV_TYPE_FIXED_WING:
            st["mode"] = mavutil.mode_mapping_apm.get(msg.custom_mode); st["armed"] = bool(msg.base_mode & 128)
        elif t == "GPS_RAW_INT": st["fix"] = msg.fix_type
        elif t == "GLOBAL_POSITION_INT": st["amsl"] = msg.alt / 1000.0; st["rel"] = msg.relative_alt / 1000.0
        elif t == "ATTITUDE": st["pitch"] = math.degrees(msg.pitch); st["roll"] = math.degrees(msg.roll)
        elif t == "VFR_HUD": st["as"] = msg.airspeed; st["thr"] = msg.throttle
        elif t == "SERVO_OUTPUT_RAW": st["s3"] = msg.servo3_raw
        elif t == "NAV_CONTROLLER_OUTPUT": st["alt_err"] = msg.alt_error; st["nav_pitch"] = msg.nav_pitch
        elif t == "STATUSTEXT": ev("TEXT", msg.text)
def setp(n, v):
    m.mav.param_set_send(m.target_system, m.target_component, n.encode(), float(v), A.MAV_PARAM_TYPE_REAL32); pump(0.5)
def mode(n):
    m.set_mode(m.mode_mapping()[n]); pump(2)
try:
    m.wait_heartbeat(timeout=60)
    m.mav.request_data_stream_send(m.target_system, m.target_component, A.MAV_DATA_STREAM_ALL, 4, 1)
    while st.get("fix", 0) < 3: pump(1)
    setp("TKOFF_ALT", 300); setp("TECS_SPDWEIGHT", SPDW)
    for _ in range(40):
        m.arducopter_arm(); pump(2)
        if st.get("armed"): break
    mode("TAKEOFF"); pump(60)
    ev("airborne", st.get("rel"), "as", st.get("as"))
    mode("FBWA"); pump(1, rc=1750); setp("SERVO3_FUNCTION", 1); pump(10, rc=1750)
    mode("GUIDED"); hold = st["amsl"]
    m.mav.command_int_send(m.target_system, m.target_component, A.MAV_FRAME_GLOBAL, A.MAV_CMD_GUIDED_CHANGE_ALTITUDE, 0, 0, 0, 0, 0, 0, 0, 0, hold)
    ev("GUIDED, holding", round(hold, 1), "m AMSL at 75%; settle 20 s"); pump(20, rc=1750)
    rc = 1000 + 10 * THR
    ev("pilot pulls the throttle to", THR, "%")
    for i in range(90):
        pump(1, rc=int(rc))
        r = dict(t=i, mode=st.get("mode"), airspeed=round(st.get("as", 0), 1), pitch=round(st.get("pitch", 0), 1),
                 nav_pitch=round(st.get("nav_pitch", 0), 1), alt_below_target_m=round(hold - st.get("amsl", 0), 1),
                 thr_demand=st.get("thr"), servo3=st.get("s3"))
        rows.append(r)
        if i % 5 == 0: ev(r)
        if st.get("rel", 999) < 30: ev("near the ground: stop"); break
finally:
    if rows:
        with open(D + "/lowpower.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    sitl.terminate()
