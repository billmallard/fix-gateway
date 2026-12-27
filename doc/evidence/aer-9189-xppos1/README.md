# XPPOS1 bench kit (fix-gateway#793)

The xplane plugin now reads position from X-Plane's `RPOS` message, in double
precision, instead of row 20 or the latitude/longitude datarefs (float32:
0.42 m of latitude, about 0.7 m of longitude in the contiguous US). This kit
shows it on the bus with X-Plane flying, beside the float32 path, in one
flight.

## What the flight does

One xplane-bench external-controller session (SR22, ATTX1's air start 6 nm
before RZS at 8,000 ft), in the night window. The gateway is this tree as a
private gateway on the Beelink (`gateway.sh`: xplane with `rpos_hz: 20`,
guidance, xplane_inner and compute; netfix 3491, udp_in 49032). The bench's
own fixgw is not touched, and the bench lock is held for the flight.

`xppos1_flight.py` keeps two position records for the whole flight:

- `posbus.jsonl`: every `GPS1LAT`, `GPS1LONG`, `LAT` and `LONG` the gateway
  publishes, as netfix strings, from a subscription.
- `f32.jsonl`: the script's own RREF subscription at 20 Hz to the sim's
  `latitude` and `longitude` (float32, the old path) and `local_x`/`local_z`.

The guidance computer flies: LVL, ALT, HDG to east or west (whichever is
nearer the nose, so latitude is the cross-track axis), 60 s straight and
level, then 60 s straight at -700 fpm, which stands in for a final approach's
descent. Then DISC.

`analyze.py` reports, per segment and per series: the share of fixes a
float32 holds exactly, the smallest and median non-zero latitude step, and
the cross-track from a line fitted to the bus track (largest fix-to-fix jump,
jumps over 0.3 m, span). With `--png` it plots both cross-tracks.

## Dry run (`dry/`, 2026-12-27, no sim)

`fake_xplane.py` on loopback (a straight track at 70 m/s north with 3 m/s
east; RREF in float32, RPOS in doubles) against the private gateway, 30 s
recorded with `--record-only 30`:

| | float32 (RREF) | bus (RPOS) |
|---|---|---|
| fixes on the float32 grid | 100 % | 0 % |
| cross-track jumps over 0.3 m in 30 s | 128 | 0 |
| largest cross-track jump | 0.554 m | 0.000 m |

The gateway logged, once at start:

```
xplane: position from RPOS at 20 Hz; not also written from GPS1TALT (datarefs: sim/flightmodel/position/elevation), GPS1LAT (datarefs: sim/flightmodel/position/latitude), GPS1LONG (datarefs: sim/flightmodel/position/longitude)
```

The fake saw the request at 20 Hz, re-sent every 5 s (`rref_resubscribe`),
and a rate-0 request when the gateway was stopped with SIGTERM.

This proves the kit and the plugin's wire format against the protocol as
documented, not against X-Plane. The flight is still owed.

![dry run: cross-track of the float32 path against the RPOS bus path](dry/dry.png)

## Regenerate

```sh
# Dry run, in the agent container, from the tree's root:
python3 doc/evidence/aer-9189-xppos1/fake_xplane.py --port 49000 --seconds 120 &
XP=127.0.0.1 PY=python3 sh doc/evidence/aer-9189-xppos1/gateway.sh . DRY/home
python3 doc/evidence/aer-9189-xppos1/xppos1_flight.py --out DRY/run --src src \
    --xp 127.0.0.1 --record-only 30 &
# when DRY/run/READY appears:
touch DRY/run/GO
# when DRY/run/DONE appears:
kill $(cat DRY/home/gateway.pid)
python3 doc/evidence/aer-9189-xppos1/analyze.py DRY/run --png DRY/dry.png

# The flight, in the night window, from the agent container (XPBENCH_TOKEN):
KEY=<beelink key file> sh doc/evidence/aer-9189-xppos1/push.sh
KEY=<beelink key file> sh doc/evidence/aer-9189-xppos1/orchestrate.sh f1
python3 doc/evidence/aer-9189-xppos1/analyze.py doc/evidence/aer-9189-xppos1/f1 \
    --png doc/evidence/aer-9189-xppos1/f1/xtrack.png
```
