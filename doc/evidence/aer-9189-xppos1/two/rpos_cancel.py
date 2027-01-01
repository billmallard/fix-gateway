#!/usr/bin/env python3
"""Does one program's RPOS rate-0 stop another's stream? B requests 20 Hz and
is counted 8 s; then A (which never requested) sends rate 0 and B is counted
8 s more with no re-request; then A requests 20 Hz, sends 0 again 3 s later,
and B is counted 8 s more."""
import json, socket, struct, sys, time
XP = ("10.110.10.167", 49000)
def sock():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", 0)); s.setblocking(False); return s
def req(s, hz): s.sendto(struct.pack("<4sx10s", b"RPOS", str(hz).encode()), XP)
a, b = sock(), sock()
def count(secs):
    n = {"A": 0, "B": 0}; end = time.time() + secs
    while time.time() < end:
        for name, s in (("A", a), ("B", b)):
            try:
                while True:
                    d, _ = s.recvfrom(256)
                    if d[:4] == b"RPOS": n[name] += 1
            except BlockingIOError: pass
        time.sleep(0.005)
    return {k: round(v / secs, 1) for k, v in n.items()}
out = {}
req(b, 20); out["B_requested"] = count(8)
req(a, 0); out["after_A_rate0_unrequested"] = count(8)
req(a, 20); out["A_requested"] = count(3)
req(a, 0); out["after_A_rate0_after_own_request"] = count(8)
req(b, 0)
print(json.dumps(out))
