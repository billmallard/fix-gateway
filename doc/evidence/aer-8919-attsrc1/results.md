# ATTSRC1 replay: the proposed comparison over FGCMON run xp3

Made by `python3 replay.py` from `../aer-8623-fgcmon/xplane/xp3/keys.csv.gz`.
Soak t = 177 to 1988 s: 30.2 min, 9027 samples at 0.2 s, banks to 23.9 deg.

## 1. Normal flight: no plant

Source a is X-Plane's attitude (`ROLL`, `PITCH`), source b ArduPlane SITL's (`ILAROLL`, `ILAPITCH`). Heading b is the synthetic stand-in (module docstring).

| Axis | Rule | Worst raw difference | Worst filtered difference | Longest over the threshold | Miscompares |
|---|---|---|---|---|---|
| roll | > 6 deg for 2 s | 15.78 deg | 7.52 deg | 0.6 s | 0 |
| pitch | > 5 deg for 2 s | 1.26 deg | 0.54 deg | 0.0 s | 0 |
| heading (synthetic b) | > 6 deg + bank/2 for 60 s (120 s in a turn); off past 20 deg | 6.43 deg | 4.52 deg | 0.0 s | 0 |

### What each part of the rule buys

Roll, the axis with the largest normal disagreement, with parts of the rule removed.

| Filter (1 s mean) | Persistence (2 s) | Miscompares in 30 min | First at t (s) |
|---|---|---|---|
| off | off | 16 | 178.0 |
| on | off | 4 | 1056.7 |
| off | on | 0 | - |
| on | on | 0 | - |

## 2. Planted faults on source a (the source on the glass)

| Plant | Window (s) | Bank there | Caught at t (s) | Delay from the plant crossing the threshold | Verdict |
|---|---|---|---|---|---|
| roll +7 deg step, level | 400-430 | max 2 deg | 403.0 | 3.0 s | caught |
| roll drifting 0 to 8 deg over 60 s (the lanes brief's case 2), level | 500-600 | max 2 deg | 548.0 | 3.0 s | caught |
| pitch +6 deg step, level | 640-660 | max 2 deg | 642.9 | 2.9 s | caught |
| roll +7 deg step, in a 20-deg-bank turn | 1258-1280 | max 23 deg | 1261.1 | 3.1 s | caught |
| roll +4 deg bias, under the threshold | 1100-1180 | max 6 deg | - | - | not caught |
| heading +10 deg step, level (synthetic b) | 400-520 | max 2 deg | 460.6 | 60.6 s | caught |
| heading +10 deg step through repeated turns (synthetic b) | 1320-1500 | max 23 deg | - | - | not caught |
| heading +10 deg step through the last turns, into straight flight (synthetic b) | 1700-1988 | max 23 deg | 1933.4 | 233.4 s | caught |

## 3. Compare unavailable and not independent

- Source b old from t = 700 to 705 s: the roll compare reads **unavailable** from 700.1 to 705.1 s, never agree (25 of 25 ticks in the span unavailable), and returns to agree after.
- The same flight with the two sources declared dependent (as the bench must declare them: both are the simulator): every tick reads **not independent**, the planted fault included. The bench never shows agree.
