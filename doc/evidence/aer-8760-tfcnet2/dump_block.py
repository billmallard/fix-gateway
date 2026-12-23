#!/usr/bin/env python3
# The TFC block read back over netfix: TFCSRC, TFCCOUNT, TFCDROP, then each
# occupied slot's fields, each "value;aobfs" (annunciate old bad fail secfail).
import socket, sys, time
FIELDS = ["TGT", "ADDR", "ATYP", "CS", "LAT", "LON", "ALT", "GS", "VS", "TRK", "TTYP",
          "EXTR", "AIR", "NIC", "NACP", "CAT", "EMRG", "ALRT"]
s = socket.create_connection(("127.0.0.1", 3490), 5)
f = s.makefile("r")
def read(key):
    s.sendall(("@r%s\n" % key).encode())
    while True:
        line = f.readline().strip()
        if line.startswith("@r%s;" % key) or line.startswith("@r%s!" % key):
            return line[2 + len(key) + 1:]
print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
for k in ("TFCSRC", "TFCCOUNT", "TFCDROP", "LAT", "LONG"):
    print(k, read(k))
for n in range(1, 33):
    tgt = read("TFC%dTGT" % n)
    if tgt.split(";")[0] in ("-1", ""):
        continue
    print("slot %2d " % n + "  ".join("%s=%s" % (fl, read("TFC%d%s" % (n, fl))) for fl in FIELDS))
