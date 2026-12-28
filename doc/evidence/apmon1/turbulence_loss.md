# APMON1: the loss from the caution in turbulence

From `doc/evidence/apmon1/turbulence_loss.py` (Safety and Compliance's probe on fix-gateway#847) on MIL-F-8785C's vertical gust: a -10 deg law out of ALT on ATTSIM1's SR22, APMEAS1's loss from the first caution at the AC 23-17C delay and a 0.25 g pull-out, six seeds per level. "Over the limit" is twice the loss past 500 ft (cruise) or 200 ft (approach). Per flight: `turbulence_loss.jsonl`.

| Case | Turbulence | Caution at (s) | Loss from it, 0.25 g (ft) | Twice | Seeds over the limit |
|---|---|---|---|---|---|
| cruise ALT 145 KTAS, 3 s | calm | 3.4 | 141 | 282 | 0 of 1 |
| cruise ALT 145 KTAS, 3 s | light | 2.8 to 8.9 | 105 to 241 | 210 to 482 | 0 of 6 |
| cruise ALT 145 KTAS, 3 s | low-altitude-moderate | 2 to 7.3 | 96 to 292 | 192 to 584 | 1 of 6 |
| cruise ALT 145 KTAS, 3 s | moderate | 3.2 to 11.8 | 156 to 292 | 312 to 584 | 3 of 6 |
| approach ALT 95 KIAS, 1 s | calm | 3.8 | 51 | 102 | 0 of 1 |
| approach ALT 95 KIAS, 1 s | light | 3 to 8.7 | 51 to 121 | 102 to 242 | 1 of 6 |
| approach ALT 95 KIAS, 1 s | low-altitude-moderate | 2.3 to 7.8 | 46 to 150 | 92 to 300 | 1 of 6 |
| approach ALT 95 KIAS, 1 s | moderate | 3.5 to 10 | 82 to 159 | 164 to 318 | 4 of 6 |
