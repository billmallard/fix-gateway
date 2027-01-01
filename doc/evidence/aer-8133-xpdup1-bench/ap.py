#!/usr/bin/env python3
"""XPDUP1 (AER-8133): start a climbing turn on X-Plane's autopilot over netfix,
the same writes pyEfis and the Tessera page make (write APCMD, then bump
APCMDSEQ; doc/autopilot_keys.md).

    python3 ap.py <turn deg, + right> <climb ft> <vs fpm>

Sets HEADBUG to HEAD + turn and presses HDG, then sets ALTSEL to ALT + climb
and VSSEL, and presses VS. Prints each reply.
"""
import socket
import sys
import time

turn, climb, vs = float(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
s = socket.create_connection(("127.0.0.1", 3490), 5)
s.settimeout(10)
f = s.makefile("rb")


def ask(line):
    s.sendall((line + "\n").encode())
    want = line.split(";")[0]
    while True:
        r = f.readline().decode(errors="replace").strip()
        if r.startswith(want):
            print(time.strftime("%H:%M:%S"), line, "->", r, flush=True)
            return r


def read(key):
    return float(ask("@r" + key).split(";")[1])


def press(mode):
    seq = int(float(ask("@rAPCMDSEQ").split(";")[1]))
    ask("@wAPCMD;" + mode)
    ask("@wAPCMDSEQ;%d" % (seq + 1))


head, alt = read("HEAD"), read("ALT")
ask("@wHEADBUG;%.0f" % ((head + turn) % 360))
press("HDG")
ask("@wALTSEL;%.0f" % (round((alt + climb) / 100.0) * 100))
ask("@wVSSEL;%.0f" % vs)
press("VS")
