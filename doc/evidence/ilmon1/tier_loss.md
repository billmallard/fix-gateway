# ILMON1: the wrong-law loss per monitoring tier

From `doc/evidence/ilmon1/tier_loss.py`, on ATTSIM1's fitted SR22. Loss in ft below the held altitude or path at the bottom of a 0.25 g pull-out, counted from the first alert or release (APMON1's caution is `AP MISTRACK`), at AC 23-17C's delay for the regime. Turbulence is MIL-F-8785C's vertical gust (APMON1's `Turbulent`), **20 seeds a level**; calm is one flight.

## Soft IFR, met: the provider runs its bounds and limits

Twice the loss, worst seed, and the first cue's range over the seeds.

| Case | Use | Delay | calm | light | low-altitude moderate | moderate |
|---|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | 3 s | 283 (cue 3.4 s) | 518 (cue 2.8 to 8.9 s) | 585 (cue 2.0 to 7.3 s) | 686 (cue 2.7 to 11.8 s) |
| VS -500 toward 3,000 ft, 145 KTAS | descent | 3 s | 355 (cue 3.3 s) | 475 (cue 1.3 to 5.9 s) | 500 (cue 1.1 to 6.1 s) | 533 (cue 0.9 to 7.4 s) |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | 3 s | 393 (cue 3.2 s) | 490 (cue 1.1 to 6.0 s) | 527 (cue 0.1 to 6.0 s) | 520 (cue 0.1 to 7.4 s) |
| ALT at 95 KIAS, as at an MDA | approach | 1 s | 103 (cue 3.8 s) | 242 (cue 3.0 to 8.7 s) | 300 (cue 2.3 to 7.8 s) | 357 (cue 3.0 to 10.0 s) |
| VS -500 at 95 KIAS, as on a path | approach | 1 s | 149 (cue 3.8 s) | 206 (cue 1.9 to 5.5 s) | 256 (cue 1.4 to 6.6 s) | 242 (cue 0.1 to 6.9 s) |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | 1 s | 735 (cue 4.0 s) | 1143 (cue 4.0 to 11.3 s) | 979 (cue 4.0 to 6.4 s) | 1376 (cue 4.0 to 13.1 s) |

## The heights those losses support (worst of 20 seeds a level, up to the next 100 ft)

| Figure | Worst twice the loss | Height AGL |
|---|---|---|
| Approach, ALT or VS coupled | 357 ft | 400 ft |
| All other operations, ALT and VS | 686 ft | 700 ft |
| LVL (from a steep descent) | 1376 ft | 1400 ft |

## Soft IFR, not met: the provider declares and runs nothing (calm air)

**A cost, not a minimum**: such a provider is refused at attitude level (design 9.13), so no height is given for it.

| Case | Use | First cue | Delay | Loss | x2 |
|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | AP MISTRACK at 2.1 s | 3 s | 215 | 430 |
| VS -500 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 2.2 s | 3 s | 218 | 435 |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | AP MISTRACK at 2.3 s | 3 s | 212 | 423 |
| ALT at 95 KIAS, as at an MDA | approach | AP MISTRACK at 2.3 s | 1 s | 99 | 198 |
| VS -500 at 95 KIAS, as on a path | approach | AP MISTRACK at 2.4 s | 1 s | 105 | 210 |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | AP MISTRACK at 4.0 s | 1 s | 368 | 735 |
