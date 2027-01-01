#!/usr/bin/env python3
"""Does X-Plane serve RPOS to two requesters at once? (XPPOS1 follow-up)

Two UDP sockets on this host each request RPOS at 20 Hz from X-Plane. Phases:
A alone 10 s; A and B 15 s (both re-requesting every 5 s, as fixgw does);
B alone 10 s after A sends 0. Prints the reply rate each socket saw per phase.
"""
import json, socket, struct, sys, time
XP = (sys.argv[1] if len(sys.argv) > 1 else "10.110.10.167", 49000)

def sock():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 0)); s.setblocking(False); return s

def req(s, hz):
    s.sendto(struct.pack("<4sx10s", b"RPOS", str(hz).encode()), XP)

a, b = sock(), sock()
counts = {}
def run(phase, secs, active):
    n = {"A": 0, "B": 0}; lat = {}
    end = time.time() + secs; nxt = 0
    while time.time() < end:
        if time.time() >= nxt:
            for name, s in active: req(s, 20)
            nxt = time.time() + 5
        for name, s in (("A", a), ("B", b)):
            try:
                while True:
                    d, _ = s.recvfrom(256)
                    if d[:4] == b"RPOS":
                        n[name] += 1
                        lat[name] = struct.unpack_from("<ddd", d, 5)[1]
            except BlockingIOError:
                pass
        time.sleep(0.005)
    counts[phase] = {k: round(v / secs, 1) for k, v in n.items()}
    counts[phase + "_lat"] = lat
    print(phase, json.dumps(counts[phase]), json.dumps(lat), flush=True)

run("A_alone", 10, [("A", a)])
run("A_and_B", 15, [("A", a), ("B", b)])
req(a, 0)
run("B_after_A_stops", 10, [("B", b)])
req(b, 0)
run("both_stopped", 5, [])
print(json.dumps(counts))
