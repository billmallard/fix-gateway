# t1: timeline from the decision

Decision: the MAP's suspend, at 1999 ft.

| t (s) | Event | Alt (ft) | Lateral | Vertical | Plan | Message |
|---|---|---|---|---|---|---|
| -256.9 | engine: leg 2 AYABU TERM | 3220 | GPS | ALT | state 2; NO INTEGRITY DATA |  |
| -214.2 | engine: leg 2 AYABU LNAV | 3220 | GPS | ALT | state 2; NO INTEGRITY DATA |  |
| -160.6 | engine: leg 3 YETPO LNAV | 3220 | GPS | ALT | state 1; SEQ AYABU -> YETPO |  |
| -159.2 | engine: leg 3 YETPO LNAV | 3220 | GPS | VS | state 1; SEQ AYABU -> YETPO |  |
| -64.8 | engine: leg 3 YETPO LNAV | 2197 | GPS | ALT | state 1; SEQ AYABU -> YETPO |  |
| -61.8 | engine: leg 4 RW05 LNAV | 2192 | GPS | ALT | state 1; SEQ YETPO -> RW05 |  |
| -60.4 | engine: leg 4 RW05 LNAV | 2192 | GPS | VS | state 1; SEQ YETPO -> RW05 |  |
| -31.8 | engine: leg 4 RW05 LNAV | 2001 | GPS | ALT | state 1; SEQ YETPO -> RW05 |  |
| 0.0 | decision | 1999 | GPS | ALT | leg 4, state 3 |  |
| 0.1 | engine: leg 4 RW05 LNAV | 1999 | GPS | ALT | state 3; SEQ YETPO -> RW05 |  |
| 2.2 | **power: throttle full** | 1999 | GPS | ALT | leg 4, state 3 |  |
| 5.2 | **VS rate +700** | 2000 | GPS | ALT | leg 4, state 3 |  |
| 8.2 | **VS** | 2008 | GPS | ALT | leg 4, state 3 |  |
| 8.6 | modes | 2009 | GPS | VS | leg 4 |  |
| 8.7 | engine: leg 4 RW05 LNAV | 2009 | GPS | VS | state 3; SEQ YETPO -> RW05 |  |
| 11.2 | **ALT SEL 5200 (the missed's altitude)** | 2016 | GPS | VS | leg 4, state 3 |  |
| 14.4 | **Fly the missed** | 2044 | GPS | VS (ALT armed) | leg 4, state 3 |  |
| 14.7 | engine: leg 6 BUYBA TERM | 2047 | GPS | VS | state 1; SEQ ALT -> BUYBA |  |
| 286.0 | modes | 5201 | GPS | ALT | leg 6 |  |
| 286.2 | engine: leg 6 BUYBA TERM | 5201 | GPS | ALT | state 1; SEQ ALT -> BUYBA |  |
| 358.0 | in the hold | 5200 | GPS | ALT | leg 7, state 1 |  |
| 358.1 | engine: leg 7 BUYBA HOLD | 5200 | GPS | ALT | state 1; SEQ BUYBA -> BUYBA |  |

- Pilot actions after the decision: 5, the last at 14.4 s.
- Lowest IAS in the first 120 s: 104 kt.
- NAV flying a missed leg from: 1.1 s.
- The engine in its hold phase (FPLPHASE HOLD) from: 358 s.

## GOMISS3: the MAP's suspend

- Suspended at the MAP (FPLSUSPMAP 1) 14.6 s before Fly the missed.
- Lateral modes on the bus from the suspend to Fly the missed: GPS.
- APMSG in that window: none.
- Heading in that window: 48-50 M (a spread of 1.4 deg).
- No bank past 5 deg after Fly the missed; heading over the next 120 s: 49-50 M.
- Lateral modes in the 120 s after Fly the missed: GPS.
