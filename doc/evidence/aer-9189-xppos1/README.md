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
float32 holds exactly, the latitude steps (smallest, median, how many
distinct sizes, and the smallest gap between two sizes, which is the
resolution), and the cross-track from a line fitted to the bus track (largest
fix-to-fix jump, jumps over 0.3 m, span). With `--png` it plots both
cross-tracks.

## Flight f1 (session `bc9b94df0df0`, 2026-12-28 05:11-05:16Z)

X-Plane 12, SR22, this tree (3352534f) as the private gateway. X-Plane
answered the RPOS request on the first try: `GPS1LAT` read
`34.43386764571115` in the hold. The gateway logged once at start:

```
xplane: position from RPOS at 20 Hz; not also written from GPS1TALT (datarefs: sim/flightmodel/position/elevation), GPS1LAT (datarefs: sim/flightmodel/position/latitude), GPS1LONG (datarefs: sim/flightmodel/position/longitude)
```

The guidance computer flew HDG 090 magnetic (true track 102 deg, variation
-11.7 deg): 60 s level at 7,810 ft, most bank 0.8 deg, then 60 s at about
-700 fpm, most bank 1.0 deg. About 17.5 fixes a second in each series.

| 60 s level | float32 (RREF) | bus (RPOS) |
|---|---|---|
| fixes on the float32 grid | 100 % | 0 % |
| distinct latitude step sizes | 3 | 1,046 |
| latitude resolution (smallest gap between step sizes) | 0.423 m | under 1 um (the metric's floor) |
| largest fix-to-fix cross-track jump | 0.505 m | 0.059 m |
| cross-track jumps over 0.3 m | 129 | 0 |

| 60 s at -700 fpm | float32 (RREF) | bus (RPOS) |
|---|---|---|
| fixes on the float32 grid | 100 % | 0 % |
| distinct latitude step sizes | 4 | 1,045 |
| latitude resolution | 0.423 m | under 1 um |
| largest fix-to-fix cross-track jump | 0.451 m | 0.011 m |
| cross-track jumps over 0.3 m | 120 | 0 |

The smallest latitude step itself (bus 0.996 m level, 1.066 m descending) is
the aircraft's motion: on a true track of 102 deg the airplane moves about
1 m south between fixes. The float32 steps come only in whole multiples of
0.423 m (0.846, 1.270, ...); the bus's are all different. Compute's `LAT`
carried the same strings as `GPS1LAT` on all 3,933 writes, none on the
float32 grid.

![f1: cross-track of the float32 path (red) against the RPOS bus path (blue), level then descending](f1/xtrack.png)

Not flown: an approach to a runway. The -700 fpm leg stands in for a final
approach's descent; the grid does not depend on height or runway.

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

This proved the kit before the flight; f1 above is the evidence against
X-Plane.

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
