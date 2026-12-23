# FGCSPD: the speed protection's strips (AER-8762, fix-gateway#623)

`tests/sitl/speed_sequence.py` flown through the guidance computer on the two
inner loops of `doc/flight_guidance.md` section 3.5: ArduPlane SITL 4.7.2 on its
own plane model (the pinned build, `tests/sitl/pins.json`), and the stand-in with
its speed model. The pilot sets only the lever, `VSSEL`, `ALTSEL` and `APCMD`.
The limits come from the airplane: the minimum speed is 8 kt under the cruise IAS
measured level at the harness's lever. Each plot shows IAS against the minimum
speed and its 5 kt caution band, the vertical speed, and the altitude; shaded is
where the protection flew its bound (`hold` = `min` in the CSV).

## ArduPlane SITL (minimum 33.8 KIAS; cruise 41.8)

VS +800 with the lever cut from 50% to 15%. The protection held within 1.1 s
(at 37.9 kt, on the speed's trend); the speed dipped to 30.2 kt and was held at
34.2 at the end of 90 s, descending at the power the lever gave. FMA `VS`
throughout, no `AP MISTRACK`.

![SITL: VS +800 at 15%: IAS held at the minimum](sitl/speed_vs.png)

ALT hold with the lever at idle (the engine out). The protection held within
0.8 s. SITL's plane lost 15.5 kt in 4 s (41.4 to 25.9), and ArduPlane took about
3 s to pitch into the descent, so the speed dipped to 25.8 kt, 8 kt under the
minimum. It was back above the minimum 9 s after the cut and glided at 36.3 kt
and 1,950 fpm, 1,340 ft given up in 45 s, the FMA `ALT` and `APALTREF` unchanged.
The dip is reported as a known failure of the SITL leg (`tests/sitl/run.py`
`KNOWN_FAILURES`). The steady 2.5 kt above the minimum is ArduPlane chasing its
VS ramp, which ran ahead during that lag (the safe side).

![SITL: ALT at idle: IAS dips, recovers, and is held while the altitude goes](sitl/speed_alt.png)

## The stand-in (minimum 102 KIAS; cruise 110)

The same sequence: held within 1 kt of the minimum in both (101.1 and 102.1 kt
the lowest).

![Stand-in: VS +800 at 15%](standin/speed_vs.png)
![Stand-in: ALT at idle](standin/speed_alt.png)

## What the SITL runs found (five runs, 2026-12-23)

- **The inner loop must out-sink the airframe at idle.** TECS's default
  `TECS_SINK_MAX` (5 m/s, 984 fpm) capped the glide at 900 fpm against 1,500
  asked, and the speed fell to 28 kt against 33.8. `tests/sitl/inner_loop.parm`
  now sets 10 m/s. Any inner loop has the same requirement.
- **A proportional energy law sits low.** Drag grows with speed, which the
  energy balance leaves out: SITL's plane held 2 kt under the minimum for a
  minute. A one-sided integral of the error (at most 500 fpm) took it out.
- **The first run hit the ground**: the harness's 400 m takeoff was too low
  for two descents. This sequence takes off to 1,500 m.

## Regenerate

```sh
PYTHONPATH=src python -m tests.sitl.run --sequence speed --inner-loop sitl --out <out>
PYTHONPATH=src python -m tests.sitl.run --sequence speed --inner-loop standin --out <out>
python doc/evidence/aer-8762-fgcspd/plot_strip.py <out>/speed/sitl/speed_vs.csv speed_vs.png "<title>"
```
