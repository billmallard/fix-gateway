# ILMON1: the wrong-law loss per monitoring tier

From `doc/evidence/ilmon1/tier_loss.py`, on ATTSIM1's fitted SR22. Loss in ft below the held altitude or path at the bottom of a 0.25 g pull-out, counted from the first alert or release, at AC 23-17C's delay for the regime.

## Soft IFR, met: the provider runs its bounds and limits

| Case | Use | First cue | Delay | Loss | x2 |
|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | AP MISTRACK at 3.4 s | 3 s | 141 | 283 |
| VS -500 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 3.3 s | 3 s | 177 | 355 |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 3.2 s | 3 s | 197 | 393 |
| ALT at 95 KIAS, as at an MDA | approach | AP MISTRACK at 3.8 s | 1 s | 51 | 103 |
| VS -500 at 95 KIAS, as on a path | approach | AP MISTRACK at 3.8 s | 1 s | 75 | 149 |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | AP MISTRACK at 4.0 s | 1 s | 368 | 735 |

## Soft IFR, not met: the provider declares and runs nothing

| Case | Use | First cue | Delay | Loss | x2 |
|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | AP MISTRACK at 2.1 s | 3 s | 215 | 430 |
| VS -500 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 2.2 s | 3 s | 218 | 435 |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 2.3 s | 3 s | 212 | 423 |
| ALT at 95 KIAS, as at an MDA | approach | AP MISTRACK at 2.3 s | 1 s | 99 | 198 |
| VS -500 at 95 KIAS, as on a path | approach | AP MISTRACK at 2.4 s | 1 s | 105 | 210 |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | AP MISTRACK at 4.0 s | 1 s | 368 | 735 |

## The heights twice those losses support

| Configuration | Approach | All other operations |
|---|---|---|
| Soft IFR, met: the provider runs its bounds and limits | 200 ft | 800 ft |
| Soft IFR, not met: the provider declares and runs nothing | 300 ft | 800 ft |
