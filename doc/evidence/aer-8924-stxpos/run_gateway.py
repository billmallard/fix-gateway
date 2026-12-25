"""STXPOS1 end to end: the real gateway on the shipped default configuration,
demo flying in position slot 1, a Stratux on slot 3.

Run from the fix-gateway root (README.md beside this file):

    PYTHONPATH=src python3 doc/evidence/aer-8924-stxpos/run_gateway.py CONFIG_DIR PORT

CONFIG_DIR is a copy of src/fixgw/config with the stratux plugin loaded, on
UDP PORT, with position_slot 3 and traffic off (the demo holds traffic slot
1). A thread in the gateway's own process plays the Stratux: once a second it
sends a Heartbeat, an Ownship Report and an Ownship Geometric Altitude over
UDP to the stratux plugin, framed by gdl90.encode, with the report built by
the demo traffic emitter's encode_report (G§3.4: the 0x0A and 0x14 share a
layout) and NIC 8, as Stratux sends. It turns POSSRC the way the panel would
and stops the demo to take slot 1 away. It never writes a slot key or a
canonical key.
"""

import json
import socket
import sys
import threading
import time

import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.server as server
from fixgw.plugins.demo.traffic import encode_heartbeat, encode_report
from fixgw.plugins.stratux import gdl90

CONFIG = sys.argv[1]
PORT = int(sys.argv[2])
T0 = time.monotonic()
GROUP_SHOWN = ("LAT", "LONG", "TALT", "GS", "TRACK", "GPS_FIX_TYPE", "GPS_ACCURACY_HORIZ",
               "GPS_ELLIPSOID_ALT")
# Where the Stratux is: north of the demo's route, so a key from the wrong
# slot shows.  2500 ft above the ellipsoid, 5 ft a count (G§3.8).
STX = {"lat": 34.6, "lon": -119.7, "gs": 120, "track": 90.0, "hae_raw": 500}
stratux_nacp = [10]
stop_stratux = threading.Event()


def say(step, **fields):
    print("%6.1f %-38s %s" % (time.monotonic() - T0, step, json.dumps(fields)), flush=True)


def flags(t):
    return "".join("1" if f else "0" for f in t[1:5])   # annunciate old bad fail


def value(key):
    t = database.read(key)
    return [round(t[0], 4) if isinstance(t[0], float) else t[0], flags(t)]


def state():
    out = {"POSUSED": database.read("POSUSED")[0], "POSSRC": database.read("POSSRC")[0]}
    for k in GROUP_SHOWN:
        out[k] = value(k)
    out["GPS1LAT"] = value("GPS1LAT")
    out["GPS3LAT"] = value("GPS3LAT")
    out["GPS3FIX_TYPE"] = value("GPS3FIX_TYPE")
    return out


def wait_for(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def ownship(nacp):
    msg = encode_report(0xF00000, STX["lat"], STX["lon"], 2175.0, STX["gs"], 0,
                        STX["track"], "Stratux", nic=8, nacp=nacp)
    return bytes([gdl90.OWNSHIP]) + msg[1:]


def geo_altitude():
    alt = STX["hae_raw"]
    return bytes([gdl90.GEO_ALTITUDE, alt >> 8, alt & 0xFF, 0x00, 0x0A])


def stratux():
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while not stop_stratux.is_set():
        msgs = [encode_heartbeat(time.time()), ownship(stratux_nacp[0])]
        if stratux_nacp[0]:
            msgs.append(geo_altitude())   # Stratux sends no 0x0B without a fix
        tx.sendto(b"".join(gdl90.encode(m) for m in msgs), ("127.0.0.1", PORT))
        time.sleep(1.0)
    tx.close()


def drive():
    try:
        # The demo watches its keys for another writer before it flies, and
        # the Stratux's fix reaches MAGVAR through compute: start the Stratux
        # only once the demo is flying.
        ok = wait_for(lambda: database.get_raw_item("GPS1LAT").written, 240)
        say("demo flying in slot 1", ok=ok)
        time.sleep(3.0)
        threading.Thread(target=stratux, daemon=True).start()
        ok = wait_for(lambda: database.get_raw_item("GPS3LAT").written, 10)
        say("stratux writing slot 3", ok=ok,
            status=server.plugins["stratux"].get_status().get("Position"),
            GPS3LAT_writers=database.get_raw_item("GPS3LAT").writers)
        time.sleep(3.0)
        say("1 automatic, slot 1 and slot 3 healthy", **state())
        database.write("POSSRC", 3)
        time.sleep(1.0)
        say("2 pilot pins slot 3", **state())
        database.write("POSSRC", 0)
        time.sleep(1.0)
        say("3 automatic, slot 1 not settled", **state())
        ok = wait_for(lambda: database.read("POSUSED")[0] == 1, 15)
        say("  back to slot 1, 10 s healthy", ok=ok, **state())
        server.plugins["demo"].stop()
        say("  demo stopped", ok=True)
        ok = wait_for(lambda: database.read("GPS1LAT")[2], 10)
        say("  GPS1LAT old", ok=ok)
        ok = wait_for(lambda: database.read("POSUSED")[0] == 3, 10)
        say("4 slot 1 old, automatic takes slot 3", ok=ok, **state())
        stratux_nacp[0] = 0
        wait_for(lambda: database.read("GPS3FIX_TYPE")[0] == 0, 5)
        time.sleep(0.5)
        say("5 stratux loses its GPS, NACp 0", **state())
        stratux_nacp[0] = 10
        wait_for(lambda: database.read("GPS3FIX_TYPE")[0] == 2, 5)
        time.sleep(0.5)
        say("6 stratux fix back", **state())
    except Exception as e:  # noqa: BLE001 -- the log is the evidence
        say("driver failed", error=repr(e))
    finally:
        stop_stratux.set()
        say("writers of the group", **{k: database.get_raw_item(k).writers
                                       for k in GROUP_SHOWN + ("POSUSED", "GPS1LAT", "GPS3LAT",
                                                               "GPS3FIX_TYPE", "STXLAT")})
        plugin.jobQueue.put("QUIT")


sys.argv = ["fixGw.py", "--config-file", CONFIG + "/default.yaml"]
args = server.main_setup()
database.callback_add("evidence", "POSUSED",
                      lambda k, v, u: say("POSUSED write", value=v[0], flags=flags(v)), None)
threading.Thread(target=drive, daemon=True).start()
server.run(args)
