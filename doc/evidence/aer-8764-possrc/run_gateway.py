"""SRC5a end to end: the real gateway on the shipped default configuration,
demo flying in position slot 1, a second receiver in slot 2.

Run from the fix-gateway root (README.md beside this file):

    PYTHONPATH=src python3 doc/evidence/aer-8764-possrc/run_gateway.py CONFIG_DIR

CONFIG_DIR is a copy of src/fixgw/config (plugins write state files beside
their config). A thread in the gateway's own process plays the second
receiver: it writes the GPS2 slot at 5 Hz, as a gpsd on position_slot 2
would, and turns POSSRC the way the panel would. It reads the canonical keys,
POSUSED and the CAS slots, and prints one line per step. It never writes a
canonical key.
"""

import json
import sys
import threading
import time

import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.server as server

CONFIG = sys.argv[1]
T0 = time.monotonic()
GROUP_SHOWN = ("LAT", "LONG", "TALT", "GS", "TRACK", "GPS_FIX_TYPE")
SLOT2 = {"GPS2LAT": 34.9, "GPS2LONG": -120.4, "GPS2TALT": 3333.0, "GPS2GS": 99.0,
         "GPS2TRACK": 222.0, "GPS2FIX_TYPE": 3}
stop_slot2 = threading.Event()


def say(step, **fields):
    print("%6.1f %-34s %s" % (time.monotonic() - T0, step, json.dumps(fields)), flush=True)


def flags(t):
    return "".join("1" if f else "0" for f in t[1:5])   # annunciate old bad fail


def state():
    out = {"POSUSED": database.read("POSUSED")[0], "POSSRC": database.read("POSSRC")[0]}
    for k in GROUP_SHOWN:
        t = database.read(k)
        out[k] = [round(t[0], 4) if isinstance(t[0], float) else t[0], flags(t)]
    out["LAT writers"] = database.get_raw_item("LAT").writers
    out["GPS1LAT"] = round(database.read("GPS1LAT")[0], 4)
    out["CAS"] = [database.read("CASMSG%d" % n)[0] for n in range(1, 13) if database.read("CASMSG%d" % n)[0]]
    return out


def wait_for(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def slot2():
    while not stop_slot2.is_set():
        for k, v in SLOT2.items():
            database.write(k, v)
        time.sleep(0.2)


def ack():
    database.write("CASACK", database.read("CASSEQ")[0])


def drive():
    try:
        ok = wait_for(lambda: database.get_raw_item("GPS1LAT").written, 60)
        say("demo flying in slot 1", ok=ok)
        time.sleep(3.0)
        s = state()
        say("1 automatic, slot 1 only", **s)
        say("  LAT is GPS1LAT", same=s["LAT"][0] == s["GPS1LAT"])
        ack()   # CAS TEST, as the pilot does at power-up
        threading.Thread(target=slot2, daemon=True).start()
        time.sleep(3.0)
        say("2 slot 2 healthy, automatic", **state())
        database.write("POSSRC", 2)
        time.sleep(1.0)
        say("3 pilot pins slot 2", **state())
        ack()
        time.sleep(0.5)
        say("  acknowledged", CAS=state()["CAS"])
        database.write("POSSRC", 0)
        time.sleep(1.0)
        say("4 automatic, slot 1 not settled", **state())
        wait_for(lambda: database.read("POSUSED")[0] == 1, 15)
        say("5 back to slot 1, 10 s healthy", **state())
        ack()
        database.write("POSSRC", 3)
        time.sleep(1.0)
        say("6 pilot pins slot 3, never written", **state())
        database.write("POSSRC", 0)
        time.sleep(1.0)
        say("7 automatic, back to slot 1", **state())
    except Exception as e:  # noqa: BLE001 -- the log is the evidence
        say("driver failed", error=repr(e))
    finally:
        stop_slot2.set()
        say("writers of the group", **{k: database.get_raw_item(k).writers
                                       for k in GROUP_SHOWN + ("POSUSED", "GPS1LAT", "GPS2LAT")})
        plugin.jobQueue.put("QUIT")


sys.argv = ["fixGw.py", "--config-file", CONFIG + "/default.yaml"]
args = server.main_setup()
# Every POSUSED change, as it happens.
database.callback_add("evidence", "POSUSED",
                      lambda k, v, u: say("POSUSED write", value=v[0], flags=flags(v)), None)
threading.Thread(target=drive, daemon=True).start()
server.run(args)
