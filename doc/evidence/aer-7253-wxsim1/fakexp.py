# Fake X-Plane for dry runs of wxprobe.py: answers RREF, RADR, records DREF.
import random, socket, struct, sys, time
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 49555)); s.settimeout(0.05)
subs = {}; drefs = []; radr = None; end = time.time() + float(sys.argv[1]); last = 0
while time.time() < end:
    try:
        d, a = s.recvfrom(2048)
        if d[:4] == b"RREF":
            f, i, n = struct.unpack("<4xxii400s", d)
            if f: subs[i] = (n.rstrip(b"\0").decode(), a)
            else: subs.pop(i, None)
        elif d[:4] == b"RADR":
            radr = (a, int(d[5:].split(b"\0")[0]))
        elif d[:4] == b"DREF":
            v, n = struct.unpack("<4xxf500s", d); drefs.append((n.rstrip(b"\0").decode(), v))
    except socket.timeout:
        pass
    if time.time() - last > 0.2:
        last = time.time()
        if subs:
            a = next(iter(subs.values()))[1]
            s.sendto(b"RREF," + b"".join(struct.pack("<if", i, 12.5 if "temp" in n else 0.0) for i, (n, _) in subs.items()), a)
        if radr and radr[1]:
            pts = b"".join(struct.pack("<6f", -119.5 + random.random(), 34 + random.random(), 900, 2500, 0.5, random.choice([0, 0.3])) for _ in range(radr[1]))
            s.sendto(b"RADR5" + pts, radr[0])
print("drefs", drefs); print("subs left", len(subs), "radr", radr and radr[1])
