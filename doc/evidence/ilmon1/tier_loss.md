# ILMON1: the wrong-law loss per monitoring tier

From `doc/evidence/ilmon1/tier_loss.py`, on ATTSIM1's fitted SR22. Loss in ft below the held altitude or path at the bottom of a 0.25 g pull-out, counted from the first alert or release (APMON1's caution is `AP MISTRACK`), at AC 23-17C's delay for the regime. Turbulence is MIL-F-8785C's vertical gust (APMON1's `Turbulent`); seeds a level: calm 1, light 100, low-altitude moderate 100, moderate 300.

## Soft IFR, met: the provider runs its bounds and limits

Twice the loss: the 99th percentile / the worst flight, per level.

| Case | Use | Delay | calm | light | low-altitude moderate | moderate |
|---|---|---|---|---|---|---|
| ALT hold, 145 KTAS | cruise | 3 s | 283 | 554 / 641 | 585 / 616 | 787 / 997 |
| VS -500 toward 3,000 ft, 145 KTAS | descent | 3 s | 355 | 480 / 483 | 524 / 641 | 595 / 636 |
| VS -1,000 toward 3,000 ft, 145 KTAS | descent | 3 s | 393 | 493 / 514 | 537 / 633 | 599 / 629 |
| ALT at 95 KIAS, as at an MDA | approach | 1 s | 103 | 279 / 332 | 300 / 355 | 460 / 510 |
| VS -500 at 95 KIAS, as on a path | approach | 1 s | 149 | 207 / 215 | 272 / 287 | 311 / 338 |
| LVL from ATTX1's hand-over, law at -10 deg, air-data check out | manoeuvring | 1 s | 735 | 874 / 1143 | 1194 / 1409 | 1487 / 1573 |

## The heights those losses support

Each figure: the largest 99th percentile of twice the loss over the cases and levels it covers, up to the next 100 ft. Doubling is the margin (AC 25.1329-1C para 101b(4)(d)4(bb), for scale).

| Figure | 99th percentile, twice the loss | Height AGL | Flights over the height, doubled | Largest single loss |
|---|---|---|---|---|
| Approach, ALT or VS coupled | 460 ft | 500 ft | 1 of 1002 | 255 ft |
| All other operations, ALT and VS | 787 ft | 800 ft | 3 of 1503 | 498 ft |
| LVL (from a steep descent) | 1487 ft | 1500 ft | 3 of 501 | 787 ft |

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
