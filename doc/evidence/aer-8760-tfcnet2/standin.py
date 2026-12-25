#!/usr/bin/env python3
# Parked-ownship stand-in for the sim bench outside its flying window
# (TFCNET2, AER-8760; the TFCNET1 spike did the same): LAT/LONG at the
# bench position and ALT once a second over netfix, so the map has a
# position to draw traffic round and tfcnet has a query centre.
import socket, sys, time
lat, lon, alt, seconds = float(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
s = socket.create_connection(("127.0.0.1", 3490), 5)
end = time.monotonic() + seconds
while time.monotonic() < end:
    s.sendall(("LAT;%.6f;0000\nLONG;%.6f;0000\nALT;%.0f;0000\n" % (lat, lon, alt)).encode())
    time.sleep(1.0)
