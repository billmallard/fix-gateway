# m1: timeline from the decision

Decision: the MAP's suspend, at 2119 ft.

| t (s) | Event | Alt (ft) | Lateral | Vertical | Plan | Message |
|---|---|---|---|---|---|---|
| -284.7 | engine: leg 2 CODAM TERM | 3220 | GPS | ALT | state 2; NO INTEGRITY DATA |  |
| -215.6 | engine: leg 2 CODAM LNAV | 3220 | GPS | ALT | state 2; NO INTEGRITY DATA |  |
| -162.2 | engine: leg 3 RW09 LNAV | 3220 | GPS | ALT | state 1; SEQ CODAM -> RW09 |  |
| -160.8 | engine: leg 3 RW09 LNAV | 3220 | GPS | VS | state 1; SEQ CODAM -> RW09 |  |
| -59.7 | engine: leg 3 RW09 LNAV | 2118 | GPS | ALT | state 1; SEQ CODAM -> RW09 |  |
| -0.0 | engine: leg 3 RW09 LNAV | 2119 | GPS | ALT | state 3; SEQ CODAM -> RW09 |  |
| 0.0 | decision | 2119 | GPS | ALT | leg 3, state 3 |  |
| 2.2 | **power: throttle full** | 2119 | GPS | ALT | leg 3, state 3 |  |
| 5.2 | **VS rate +700** | 2122 | GPS | ALT | leg 3, state 3 |  |
| 8.2 | **VS** | 2131 | GPS | ALT | leg 3, state 3 |  |
| 8.3 | modes | 2131 | GPS | VS | leg 3 |  |
| 8.4 | engine: leg 3 RW09 LNAV | 2131 | GPS | VS | state 3; SEQ CODAM -> RW09 |  |
| 11.2 | **ALT SEL 4600 (the missed's altitude)** | 2138 | GPS | VS | leg 3, state 3 |  |
| 14.4 | **Fly the missed** | 2166 | GPS | VS (ALT armed) | leg 3, state 3 |  |
| 14.6 | engine: leg 5 BOYVA TERM | 2168 | GPS | VS | state 1; SEQ ALT -> BOYVA |  |
| 224.0 | modes | 4601 | GPS | ALT | leg 5 |  |
| 224.1 | engine: leg 5 BOYVA TERM | 4601 | GPS | ALT | state 1; SEQ ALT -> BOYVA |  |
| 391.5 | engine: leg 6 BOYVA HOLD | 4600 | GPS | ALT | state 1; SEQ BOYVA -> BOYVA |  |
| 391.6 | in the hold | 4600 | GPS | ALT | leg 6, state 1 |  |

- Pilot actions after the decision: 5, the last at 14.4 s.
- Lowest IAS in the first 120 s: 97 kt.
- NAV flying a missed leg from: 14.5 s.
- The engine in its hold phase (FPLPHASE HOLD) from: 391 s.

## GOMISS3: the MAP's suspend

- Suspended at the MAP (FPLSUSPMAP 1) 14.4 s before Fly the missed.
- Lateral modes on the bus from the suspend to Fly the missed: GPS.
- APMSG in that window: none.
- Heading in that window: 95-96 M (a spread of 1.6 deg).
- The turn began (bank past 5 deg, right) 2.9 s after Fly the missed, 0.57 nm past the MAP, at 2201 ft.
- Lateral modes in the 120 s after Fly the missed: GPS.
