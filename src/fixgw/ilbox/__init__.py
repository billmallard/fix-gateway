#  SPDX-License-Identifier: GPL-2.0-or-later
"""Our own inner loop, as a box beside the gateway (ILOOP2, fix-gateway#721).

The design is ``doc/own_inner_loop.md``, as rescoped by ATTSEAM1: the core
is step 3 only, commanded pitch and bank to elevator and aileron, with its
limits. It is a process of its own that talks to the gateway over netfix, as
the microcontroller it becomes (ILOOP6) will talk over CAN-FIX.

- ``core``: the ctypes binding of the C core in the top-level ``ilcore/``.
- ``netfix_parent``: the gateway's database across netfix, as a plugin's.
- ``host``: ``IlBox``, the inner-loop implementation, and ``XplaneServos``,
  X-Plane's servo entry (XPB-036).
- ``tune``: the tune sequence (ILOOP3, fix-gateway#754), which fits an
  airframe from doublets and sets the core's gains.
- ``python -m fixgw.ilbox``: the box on the bench (the switch's ``core``);
  ``--tune`` flies the sequence, ``--params`` flies the box on its record.

The gateway never imports this package. Simulators only.
"""
