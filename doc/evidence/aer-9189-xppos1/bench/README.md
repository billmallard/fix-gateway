# XPPOS1 on the Beelink's own gateway (2026-12-28)

After #809 merged: a bench deploy of dev (fix-gateway 052a5435 -> 3d0da282,
`--owner AVIONICS --issue AER-9189`; pyEfis stayed frozen on a staged review
branch). Then `rpos_hz: 20` went into the bench overlay
`~/makerplane/fixgw/config/connections/xplane.yaml.custom` (backup
`xplane.yaml.custom.bak-aer9189-20261228T063221Z`), and fixgw restarted under
the bench lock. The shipped `xplane.yaml` there is unedited and stays at
`rpos_hz: 0`.

A hold-only external session (`3dfbea1224e7`, sim paused) and netfix reads
on 127.0.0.1:3490, 20 reads 0.5 s apart:

```
@rGPS1LAT;34.43387691476824;00000
@rLAT;34.43387691476824;00000
distinct GPS1LAT 1 on float32 grid 0 of 20
```

The paused sim gives one position, a double, and fresh (flags `00000`).

fixgw journal from the same minutes:

```
06:33:22 xplane: position from RPOS at 20 Hz; not also written from GPS1TALT (datarefs: sim/flightmodel/position/elevation), GPS1LAT (datarefs: sim/flightmodel/position/latitude), GPS1LONG (datarefs: sim/flightmodel/position/longitude)
06:34:11 xplane: no RPOS position for 50 s while X-Plane still sends its other data. X-Plane keeps one RPOS stream: ...
06:34:11 xplane: RPOS position is back
```

The second line was a false alarm. The gateway asked for RPOS at start, 50 s
before X-Plane came up. The silence check counted from that request, so it
warned on the sim's first packet, and RPOS arrived in the same second. The
follow-up PR times the silence from the moment the sim (re)appears and asks
for RPOS again at that moment.
