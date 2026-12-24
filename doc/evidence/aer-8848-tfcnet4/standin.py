#!/usr/bin/env python3
# Parked-ownship stand-in for the sim bench outside its flying window, as in
# TFCNET2's capture, but through position slot 1 (SRC5a): GPS1LAT, GPS1LONG,
# GPS1TALT and ALT once a second over netfix, so compute's position select
# gives LAT/LONG a value, the map a position and tfcnet a query centre.
import socket, sys, time
lat, lon, alt, seconds = (float(a) for a in sys.argv[1:5])
s = socket.create_connection(("127.0.0.1", 3490), 5)
end = time.monotonic() + seconds
while time.monotonic() < end:
    s.sendall(("GPS1LAT;%.6f;0000\nGPS1LONG;%.6f;0000\nGPS1TALT;%.0f;0000\nALT;%.0f;0000\n"
               % (lat, lon, alt, alt)).encode())
    time.sleep(1.0)
