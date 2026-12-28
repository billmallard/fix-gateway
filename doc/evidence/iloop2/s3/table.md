| Step | Yardstick | X-Plane's servos (`attitude`) | our core (`core`) |
|---|---|---|---|
| `LVL` at the hand-over | | from -2130 fpm at -10.3 deg: peak +60, then +20; 202 ft lost | from -108 fpm at -0.7 deg: peak -55, then -115; 0 ft lost |
| `VS` -1000 (descend_1000) | within 14%, lag 5.8 s | bus -998 (-1002 to -995), +0.2%; truth -1024; lag 5.1 s; IAS 129-165; no mistrack | bus -997 (-1001 to -978), +0.3%; truth -1127; lag 4.6 s; IAS 140-167; no mistrack |
| capture, from above | 50 ft, no rise | 10 ft over; VS rose 0 fpm at ALT | 7 ft over; VS rose 0 fpm at ALT |
| `VS` -500 (descend_500_after_level) | within 14%, lag 5.8 s | bus -497 (-500 to -495), +0.4%; truth -558; lag 3.7 s; IAS 143-156; no mistrack | bus -496 (-499 to -489), +0.6%; truth -417; lag 3.9 s; IAS 144-157; no mistrack |
| capture, from above | 50 ft, no rise | 5 ft over; VS rose 0 fpm at ALT | 5 ft over; VS rose 0 fpm at ALT |
| `VS` +500 (climb_500) | within 5%, lag 5.8 s | bus +492 (+485 to +495), -1.6%; truth +420; lag 5.5 s; IAS 149-118; no mistrack | bus +492 (+481 to +496), -1.5%; truth +537; lag 5.2 s; IAS 150-120; no mistrack |
| capture, from below | 50 ft, no rise | 6 ft over; VS rose 0 fpm at ALT | 6 ft over; VS rose 0 fpm at ALT |
| ALT 20 s after LVL | 1.1 m (3.6 ft) | 0.3 ft low, 1.1 ft high of APALTREF 7780 | 0.0 ft low, 1.4 ft high of APALTREF 7300 |
| ALT 60 s, before the descent | 1.1 m (3.6 ft) | 0.6 ft low, 0.0 ft high of APALTREF 6800 | 5.3 ft low, 0.2 ft high of APALTREF 6300 **outside** |
| ALT 20 s at the end | 1.1 m (3.6 ft) | 0.0 ft low, 0.0 ft high of APALTREF 7300 | 0.1 ft low, 0.1 ft high of APALTREF 6800 |
| `HDG` turn_right_60 | 0.7 deg, no overshoot, 50 ft | command 20.0 deg: bank within 0.09 deg of it; most 21.3; 0.0 deg past the bug; altitude spread 3 ft; on the bug in 31.9 s | command 22.1 deg: bank within 0.41 deg of it; most 22.5; 0.0 deg past the bug; altitude spread 4 ft; on the bug in 29.8 s |
| `HDG` turn_left_90 | 0.7 deg, no overshoot, 50 ft | command 20.7 deg: bank within 0.23 deg of it; most 22.2; 0.0 deg past the bug; altitude spread 5 ft; on the bug in 49.2 s | command 22.8 deg: bank within 0.42 deg of it; most 23.1; 0.0 deg past the bug; altitude spread 6 ft; on the bug in 45.7 s |
| `HDG` turn_right_90 | 0.7 deg, no overshoot, 50 ft | command 20.9 deg: bank within 1.51 deg of it; most 22.7; 0.0 deg past the bug; altitude spread 3 ft; on the bug in 43.3 s | command 23.1 deg: bank within 0.55 deg of it; most 23.6; 0.0 deg past the bug; altitude spread 5 ft; on the bug in 39.5 s |
| `ILPEFF` while engaged | | | -7.5% to +6.7% of travel |
| `ILMSG` seen | | none | none |
