#!/usr/bin/env python3
"""APMON1's bench kit: the gateway with a planted wrong law (gateway.sh).

While the file named by ``APMON1_WRONG`` holds a number, the guidance
computer's pitch law asks that pitch, whatever its targets, as
``doc/evidence/attbound1/residual.py`` plants it on the stand-in. The
targets it sends stay right. Otherwise the law is the branch's own. Used
only by this kit; the gateway is a private one beside the bench's.
"""
import logging
import os

import fixgw.server as server
from fixgw.plugins.guidance import computer

WRONG = os.environ["APMON1_WRONG"]
law = computer.Guidance._pitch
said = {}


def planted(self, inp, want):
    try:
        with open(WRONG) as f:
            pitch = float(f.read())
    except (OSError, ValueError):
        if said.get("on"):
            said["on"] = False
            logging.getLogger("fixgw").warning("apmon1: planted law off")
        return law(self, inp, want)
    if not said.get("on"):
        said["on"] = True
        logging.getLogger("fixgw").warning("apmon1: planted law on, %+.1f deg", pitch)
    return pitch


computer.Guidance._pitch = planted
server.main()
