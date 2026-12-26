"""ILCAPS2 (AER-8907): the inner loop's heartbeat at an X-Plane pause and
release on the Beelink, beside an orchestrate.sh session. Read-only.

  SITL's side     the standing SITL's SERIAL2 (instance 40, TCP 6163): each
                  fixed-wing HEARTBEAT, and ATTITUDE's time_boot_ms (SITL's
                  clock) at most every 0.1 s
  the gateway's   APCAPS, ILCAPS and ILENG with their flags, over the bench
                  gateway's netfix (127.0.0.1:3490), at 10 Hz

All times are wall time (time.time()). It stops when <out>/STOP exists.

    ~/pyefis-venv/bin/python hbtap.py <out>
"""
import json
import os
import socket
import sys
import threading
import time

OUT = os.path.abspath(sys.argv[1])
os.makedirs(OUT, exist_ok=True)
STOP = os.path.join(OUT, "STOP")
SERIAL2 = 5763 + 10 * 40
NETFIX = ("127.0.0.1", 3490)
KEYS = ("APCAPS", "ILCAPS", "ILENG")


def stopped():
    return os.path.exists(STOP)


def sitl_side():
    from pymavlink import mavutil
    out = open(os.path.join(OUT, "sitl.jsonl"), "a", buffering=1)
    while not stopped():
        try:
            c = mavutil.mavlink_connection("tcp:127.0.0.1:%d" % SERIAL2, source_system=253,
                                           retries=1)
            c.wait_heartbeat(timeout=30)
            c.mav.request_data_stream_send(c.target_system, c.target_component,
                                           mavutil.mavlink.MAV_DATA_STREAM_EXTRA1, 10, 1)
            last = 0.0
            while not stopped():
                m = c.recv_match(type=["HEARTBEAT", "ATTITUDE"], blocking=True, timeout=2)
                if m is None:
                    continue
                if m.get_type() == "HEARTBEAT":
                    if m.type == mavutil.mavlink.MAV_TYPE_FIXED_WING:
                        out.write(json.dumps({"t": round(time.time(), 3), "msg": "HEARTBEAT",
                                              "mode": m.custom_mode}) + "\n")
                elif time.time() - last >= 0.1:
                    last = time.time()
                    out.write(json.dumps({"t": round(last, 3), "msg": "ATTITUDE",
                                          "boot_ms": m.time_boot_ms}) + "\n")
        except Exception as e:
            out.write(json.dumps({"t": round(time.time(), 3), "msg": "tap: %s" % e}) + "\n")
            time.sleep(1)


def gateway_side():
    out = open(os.path.join(OUT, "gwkeys.jsonl"), "a", buffering=1)
    while not stopped():
        try:
            with socket.create_connection(NETFIX, timeout=2) as s:
                f = s.makefile("rwb", buffering=0)
                while not stopped():
                    s.sendall("".join("@r%s\n" % k for k in KEYS).encode())
                    row = {"t": round(time.time(), 3)}
                    for k in KEYS:
                        parts = f.readline().decode("ascii", "replace").strip().split(";")
                        row[k] = parts[1:] if len(parts) == 3 else parts
                    out.write(json.dumps(row) + "\n")
                    time.sleep(0.1)
        except OSError as e:
            out.write(json.dumps({"t": round(time.time(), 3), "msg": "netfix: %s" % e}) + "\n")
            time.sleep(1)


threading.Thread(target=sitl_side, daemon=True).start()
threading.Thread(target=gateway_side, daemon=True).start()
while not stopped():
    time.sleep(0.5)
