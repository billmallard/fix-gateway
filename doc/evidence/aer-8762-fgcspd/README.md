# FGCSPD: the speed protection's strips (AER-8762, fix-gateway#623)

`tests/sitl/speed_sequence.py` flown through the guidance computer on the two
inner loops of `doc/flight_guidance.md` section 3.5: ArduPlane SITL 4.7.2 on its
own plane model (the pinned build, `tests/sitl/pins.json`), and the stand-in with
its speed model. The pilot sets only the lever, `VSSEL`, `ALTSEL` and `APCMD`.
The limits come from the airplane: the minimum speed is set under the cruise IAS
measured level at the harness's lever, 6.5 kt under it (SITL's idle glide is
fastest at about 36 kt). Each plot shows IAS against the minimum
speed and its 5 kt caution band, the vertical speed, and the altitude; shaded is
where the protection flew its bound (`hold` = `min` in the CSV).

## ArduPlane SITL (minimum 35.3 KIAS; cruise 41.8)

VS +800 with the lever cut from 50% to 25%. The protection held within 0.7 s,
on the speed's trend at 40.9 kt; the speed dipped to 34.2 kt and was held at
35.2 at the end of 90 s, descending at the power the lever gave. FMA `VS`
throughout, no `AP MISTRACK`.

![SITL: VS +800 at 25%: IAS held at the minimum](sitl/speed_vs.png)

ALT hold with the lever cut to idle (the engine out). The protection held within
0.6 s, at 40.3 kt. SITL's plane loses about 16 kt in 4 s at idle (0.2 g), and
ArduPlane took about 3 s to pitch into the descent, so the speed dipped to
25.7 kt, about 10 kt under the minimum. It was back above the minimum 10 s after
the low point and glided at 36.3 kt and 1,985 fpm, 1,360 ft given up in 45 s,
the FMA `ALT` and `APALTREF` unchanged. The dip is reported as a known failure
of the SITL leg (`tests/sitl/run.py` `KNOWN_FAILURES`).

**Correction, 2026-12-26 (`doc/evidence/aer-9089-alt-idle/`).** The recovery
above was not the protection's. At 458 s the strip's `ILVERT` goes blank: the
pitch sat past the envelope monitor's 20 deg for 2 s, `AP LIMIT` disconnected
the autopilot, and ArduPlane's own mode dived (2,300 fpm by 460 s). The FMA
stays `ALT` after a disconnect, so the checks after it passed. Coupled, nose on
the -20 deg limit, the plane holds 28 kt, so the "mushed down at 950 fpm, nose
on the limit, speed 28 kt" run below reads as the coupled case.

![SITL: ALT at idle: IAS dips, recovers, and is held while the altitude goes](sitl/speed_alt.png)

## The stand-in (minimum 102 KIAS; cruise 110)

The same sequence (minimum 103.5): held within 1 kt of it in both (103.5 and
103.0 kt the lowest).

![Stand-in: VS +800 at 15%](standin/speed_vs.png)
![Stand-in: ALT at idle](standin/speed_alt.png)

## What the SITL runs found (twelve runs, 2026-12-23 and 24)

- **The inner loop must out-sink the airframe at idle.** TECS's default
  `TECS_SINK_MAX` (5 m/s, 984 fpm) capped the glide at 900 fpm against 1,500
  asked, and the speed fell to 28 kt against 33.8. `tests/sitl/inner_loop.parm`
  now sets 10 m/s. Any inner loop has the same requirement.
- **A proportional energy law sits low.** Drag grows with speed, which the
  energy balance leaves out: SITL's plane held 2 kt under the minimum for a
  minute. A one-sided integral of the error (at most 500 fpm) took it out.
- **SITL's plane has a narrow window at idle.** It stalls at about 25 kt and
  glides no faster than about 36 kt with its nose at ArduPlane's -20 deg limit
  (the guidance computer's envelope monitor trips at 20 deg, so the limit
  stays). An idle cut from its 42 kt cruise dips it to 25-26 kt before
  ArduPlane's pitch catches up, whatever the minimum. With an 8 kt margin
  (minimum 33.8) one CI run in six reached the stall at 24.9 kt and mushed
  down at 950 fpm, nose on the limit, speed 28 kt. The fixes: the band is
  entered on the speed 2 s ahead, a new bound goes out the cycle it starts,
  and the minimum sits 6.5 kt under cruise (35.3), so the protection asks for
  more descent from the start. Four runs since have all recovered, one of
  them from 24.9 kt. That narrows the risk; it does not remove it, because
  the dip belongs to the airframe and the inner loop.
- **The first run hit the ground**: the harness's 400 m takeoff was too low
  for two descents. This sequence takes off to 1,500 m.

## Regenerate

```sh
PYTHONPATH=src python -m tests.sitl.run --sequence speed --inner-loop sitl --out <out>
PYTHONPATH=src python -m tests.sitl.run --sequence speed --inner-loop standin --out <out>
python doc/evidence/aer-8762-fgcspd/plot_strip.py <out>/speed/sitl/speed_vs.csv speed_vs.png "<title>"
```
