#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  THR0a (fix-gateway#654): ArduPlane's own TECS record from a SITL run's
#  dataflash log, every 10 s: the height demand it was given (hin), the one it
#  flies (hdem), its throttle demand (th) and its throttle integrator (TEC3.I).
#
"""usage: python3 tecs_extract.py <run>/sitl/sitl/logs/00000001.BIN"""
import sys

from pymavlink import DFReader

r = DFReader.DFReader_binary(sys.argv[1])
last, integ = -99.0, None
print("   t_s  hin_m  hdem_m    h_m    th  TEC3.I")
while True:
    m = r.recv_match(type=["TECS", "TEC3"])
    if m is None:
        break
    if m.get_type() == "TEC3":
        integ = m.I
        continue
    t = m.TimeUS / 1e6
    if t - last >= 10:
        last = t
        print("%6.0f %6.1f %7.1f %6.1f %5.2f %7s" % (
            t, m.hin, m.hdem, m.h, m.th, "-" if integ is None else "%.3f" % integ))
