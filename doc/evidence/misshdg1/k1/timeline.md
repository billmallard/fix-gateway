# k1: timeline from the decision

Decision: the MAP's suspend, at 1598 ft.

| t (s) | Event | Alt (ft) | Lateral | Vertical | Plan | Message |
|---|---|---|---|---|---|---|
| -253.9 | engine: leg 4 TAWBA TERM | 2460 | GPS | ALT | state 2;  |  |
| -183.6 | engine: leg 4 TAWBA LNAV | 2460 | GPS | ALT | state 2;  |  |
| -128.0 | engine: leg 5 RW24 LNAV | 2460 | GPS | ALT | state 1; SEQ TAWBA -> RW24 |  |
| -126.6 | engine: leg 5 RW24 LNAV | 2460 | GPS | VS | state 1; SEQ TAWBA -> RW24 |  |
| -46.1 | engine: leg 5 RW24 LNAV | 1598 | GPS | ALT | state 1; SEQ TAWBA -> RW24 |  |
| 0.0 | decision | 1598 | GPS | ALT | leg 5, state 3 |  |
| 0.0 | engine: leg 5 RW24 LNAV | 1598 | GPS | ALT | state 3; SEQ TAWBA -> RW24 |  |
| 2.1 | **power: throttle full** | 1598 | GPS | ALT | leg 5, state 3 |  |
| 5.1 | **VS rate +700** | 1601 | GPS | ALT | leg 5, state 3 |  |
| 8.1 | **VS** | 1611 | GPS | ALT | leg 5, state 3 |  |
| 8.3 | modes | 1611 | GPS | VS | leg 5 |  |
| 8.4 | engine: leg 5 RW24 LNAV | 1612 | GPS | VS | state 3; SEQ TAWBA -> RW24 |  |
| 11.1 | **ALT SEL 4000 (the missed's altitude)** | 1618 | GPS | VS | leg 5, state 3 |  |
| 14.3 | **Fly the missed** | 1647 | GPS | VS (ALT armed) | leg 5, state 3 |  |
| 14.6 | engine: leg 6 (no fix) TERM | 1650 | GPS | VS | state 1; SEQ RW24 ->  |  |
| 17.4 | modes | 1684 | GPS | VS | leg 7 | NAV: heading 340 |
| 17.6 | engine: leg 7 (no fix) HEADING | 1686 | GPS | VS | state 1; SEQ ALT ->  | NAV: heading 340 |
| 27.6 | modes | 1803 | GPS | VS | leg 7 |  |
| 27.6 | engine: leg 7 (no fix) HEADING | 1804 | GPS | VS | state 1; SEQ ALT ->  |  |
| 162.6 | engine: leg 7 (no fix) TERM | 3395 | GPS | VS | state 1; SEQ ALT ->  |  |
| 196.8 | engine: leg 8 BZM TERM | 3793 | GPS | VS | state 1; SEQ HDG 340 -> BZM |  |
| 217.2 | modes | 4002 | GPS | ALT | leg 8 |  |
| 217.3 | engine: leg 8 BZM TERM | 4002 | GPS | ALT | state 1; SEQ HDG 340 -> BZM |  |
| 408.4 | engine: leg 9 BZM HOLD | 4000 | GPS | ALT | state 1; SEQ BZM -> BZM |  |
| 408.5 | in the hold | 4000 | GPS | ALT | leg 9, state 1 |  |

- Pilot actions after the decision: 5, the last at 14.3 s.
- Lowest IAS in the first 120 s: 96 kt.
- NAV flying a missed leg from: 1.1 s.
- The engine in its hold phase (FPLPHASE HOLD) from: 408 s.

## GOMISS3: the MAP's suspend

- Suspended at the MAP (FPLSUSPMAP 1) 14.5 s before Fly the missed.
- Lateral modes on the bus from the suspend to Fly the missed: GPS.
- APMSG in that window: none.
- Heading in that window: 240-241 M (a spread of 1.8 deg).
- The turn began (bank past 5 deg, right) 4.8 s after Fly the missed, 0.63 nm past the MAP, at 1704 ft.
- Lateral modes in the 120 s after Fly the missed: GPS.

## MISSHDG1: the heading leg

- FPLPHASE HEADING for 145 s, 3 s after Fly the missed.
- Lateral modes on it: GPS; APMSG: NAV: heading 340; FPLMSG: SEQ ALT -> .
- After it: leg 7, FPLPHASE TERM, APLAT GPS.
- First steady track (2 deg for 3 s): 42 s; first settled (10 s halves within 5 deg): 44 s.
- Largest 3 s track spread once settled: 1.2 deg.
- Legs activated by hand: 0.
