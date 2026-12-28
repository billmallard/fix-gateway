| Step | Yardstick | X-Plane's servos (`attitude`) | our core (`core`) |
|---|---|---|---|
| `LVL` at the hand-over | | from -1950 fpm at -9.4 deg: peak +1046, then -794; 194 ft lost | from -533 fpm at -0.7 deg: peak -51, then -51; 25 ft lost |
| `VS` -1000 (descend_1000) | within 14%, lag 5.8 s | not flown | bus -995 (-998 to -974), +0.5%; truth -1072; lag 4.7 s; IAS 121-159; no mistrack |
| capture, from above | 50 ft, no rise | n/a | 6 ft over; VS rose 0 fpm at ALT |
| `VS` -500 (descend_500_after_level) | within 14%, lag 5.8 s | not flown | bus -496 (-498 to -489), +0.7%; truth -604; lag 3.6 s; IAS 136-150; no mistrack |
| capture, from above | 50 ft, no rise | n/a | 5 ft over; VS rose 0 fpm at ALT |
| `VS` +500 (climb_500) | within 5%, lag 5.8 s | not flown | bus +488 (+478 to +493), -2.2%; truth +383; lag 5.7 s; IAS 143-106; no mistrack |
| capture, from below | 50 ft, no rise | n/a | 6 ft over; VS rose 0 fpm at ALT |
| ALT 20 s after LVL | 1.1 m (3.6 ft) | n/a | 1.3 ft low, 0.7 ft high of APALTREF 8770 |
| ALT 60 s, before the descent | 1.1 m (3.6 ft) | n/a | 0.5 ft low, 0.0 ft high of APALTREF 7800 |
| ALT 20 s at the end | 1.1 m (3.6 ft) | n/a | 0.0 ft low, 0.2 ft high of APALTREF 8300 |
| `HDG` turn_right_60 | 0.7 deg, no overshoot, 50 ft | n/a | command 20.6 deg: bank within n/a deg of it; most 20.9; 0.0 deg past the bug; altitude spread 1 ft; on the bug in 28.5 s |
| `HDG` turn_left_90 | 0.7 deg, no overshoot, 50 ft | n/a | command 21.5 deg: bank within 0.23 deg of it; most 21.7; 0.0 deg past the bug; altitude spread 2 ft; on the bug in 44.6 s |
| `HDG` turn_right_90 | 0.7 deg, no overshoot, 50 ft | n/a | command 21.9 deg: bank within 0.43 deg of it; most 22.3; 0.0 deg past the bug; altitude spread 2 ft; on the bug in 39.4 s |
| `ILPEFF` while engaged | | | -14.2% to +6.9% of travel |
| `ILMSG` seen | | Air data lost, X-Plane autopilot disconnected | none |
