# ILMON1: the wrong-law loss per monitoring tier

From `doc/evidence/ilmon1/tier_loss.py`, on ATTSIM1's fitted SR22. Loss in ft below the held altitude or path at the bottom of a 0.25 g pull-out, counted from the first alert or release, at AC 23-17C's delay for the regime.

## Soft IFR, met: the provider runs its bounds and limits

| Case | Use | First cue | Delay | Loss | x2 |
|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | release: Past selected altitude at 10.6 s | 3 s | 517 | 1035 |
| VS -500 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 12.2 s | 3 s | 542 | 1084 |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 12.5 s | 3 s | 483 | 967 |
| ALT at 95 KIAS, as at an MDA | approach | release: Past selected altitude at 11.3 s | 1 s | 402 | 804 |
| VS -500 at 95 KIAS, as on a path | approach | AP MISTRACK at 12.6 s | 1 s | 419 | 838 |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | release: Rate far from target at 10.0 s | 1 s | 644 | 1289 |

## Soft IFR, not met: the provider declares and runs nothing

| Case | Use | First cue | Delay | Loss | x2 |
|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | AP MISTRACK at 13.1 s | 3 s | 762 | 1525 |
| VS -500 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 11.3 s | 3 s | 604 | 1209 |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 11.6 s | 3 s | 533 | 1065 |
| ALT at 95 KIAS, as at an MDA | approach | AP MISTRACK at 13.5 s | 1 s | 628 | 1256 |
| VS -500 at 95 KIAS, as on a path | approach | AP MISTRACK at 11.4 s | 1 s | 452 | 903 |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | nothing within 60 s | - | more than 2973 ft at 60 s, at -3180 fpm | - |

## The heights twice those losses support

| Configuration | Approach | All other operations |
|---|---|---|
| Soft IFR, met: the provider runs its bounds and limits | 900 ft | 1300 ft |
| Soft IFR, not met: the provider declares and runs nothing | 1300 ft | none: no cue |
