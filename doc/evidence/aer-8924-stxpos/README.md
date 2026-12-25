# STXPOS1: a Stratux on position slot 3 in the real gateway (AER-8924)

`run.txt` is one run of `run_gateway.py`: the real gateway process
(`fixgw.server`) on a copy of the shipped `default.yaml`, with the stratux
plugin loaded on `position_slot: 3`. The demo flies its route into slot 1.
A thread in the same process plays the Stratux over UDP to the stratux
plugin. Once a second it sends a Heartbeat, an Ownship Report and an Ownship
Geometric Altitude, framed by `gdl90.encode`. The report is built by the demo
traffic emitter's `encode_report` with the 0x0A ID and NIC 8, as Stratux
sends it, so every frame goes through the plugin's own GDL90 decoder. The
thread turns `POSSRC` as the panel would and stops the demo to take slot 1
away. It never writes a slot key or a canonical key. This is the SRC5a kit
(`doc/evidence/aer-8764-possrc`) with the second receiver made a Stratux.

Regenerate, from the fix-gateway root (the demo needs geographiclib):

```sh
C=$(mktemp -d)/config && cp -r src/fixgw/config "$C"
sed -i 's/^\(\s*\)port: 3490/\1port: 3591/' "$C/connections/netfix.yaml"  # beside a running gateway
sed -i 's/^  STRATUX: false/  STRATUX: true/' "$C/preferences.yaml"
sed -i 's/^  port: 4000/  port: 4923/; s/^  traffic: true/  traffic: false/; s/^  # position_slot: 3/  position_slot: 3/' \
    "$C/connections/stratux.yaml"   # traffic off: the demo holds traffic slot 1
PYTHONPATH=src timeout 420 python3 doc/evidence/aer-8924-stxpos/run_gateway.py "$C" 4923 > run.txt
```

Each line is the seconds since start, the step, and what the bus held. The group keys are
`[value, flags]`, flags being annunciate, old, bad, fail. The Stratux sits
at 34.6 N 119.7 W, 120 kt, track 090, NACp 10, 2500 ft above the ellipsoid. That is
north of the demo's route, so a key copied from the wrong slot shows. This run is from
the second PR, which adds the accuracy; under load, the gateway took from
20 s to a minute to start.

What it shows:

- The plugin takes slot 3 (`status` "slot 3"), and `GPS3LAT`'s only writer
  is `stratux`.
- Step 1: both slots are healthy and automatic stays on slot 1, the better
  one. The Stratux is never taken while the demo's slot is healthy.
- Step 2: the pilot pins slot 3. `LAT`, `LONG`, `GS` 120, `TRACK` 90 and
  `GPS_FIX_TYPE` 2 are all the Stratux's, `GPS_ACCURACY_HORIZ` is 32.8 ft
  (NACp 10, HFOM < 10 m), and `GPS_ELLIPSOID_ALT` is its 2500 ft. `TALT` is failed (`0001`): Stratux sends no MSL height, so slot 1's
  131 ft is not left showing as good.
- Step 3: back to automatic. Slot 3 holds until slot 1 has been healthy for
  the 10 s settle, then automatic returns to slot 1.
- Step 4: the demo stops. `GPS1LAT` goes old after its 2 s tol, and
  automatic moves to slot 3 at once: a Stratux-only panel has a position.
- Step 5: the Stratux loses its GPS and sends NACp 0. `GPS3FIX_TYPE` is 0
  and no slot is healthy, so the slot in use holds and `GPS_FIX_TYPE` 0 says
  why. Its last position goes old by its 2 s tol, after the 1 s this step
  shows.
- Step 6: the fix is back, `GPS_FIX_TYPE` 2.
- The writers line: every group key's only writer is `compute`, and the
  `STX` block is still written beside the slot.

An earlier run found a startup race in the kit, not in the gateway. Under
load the demo started more than 60 s in. The Stratux thread, started at 60 s,
put a position on `LAT` through slot 3, and compute's magnetic model wrote
`MAGVAR`. The demo was still checking its keys for another writer and refused
to fly ("another source writes MAGVAR (compute)"). The kit now starts the
Stratux only once the demo is flying. Any live position source on a panel
that also loads the demo does the same. That predates this change: a gpsd on
slot 2 would do it too.
