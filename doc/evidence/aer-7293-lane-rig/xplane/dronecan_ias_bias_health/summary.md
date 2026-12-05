# dronecan_ias_bias_health

| Criterion | Pass | Detail |
|---|---|---|
| type: valid, lane: 1, key: IAS, window: [2, 88] | yes | 860 samples, 0 flagged, max gap 102 ms (tol 2000) |
| type: valid, lane: 2, key: IAS, window: [2, 59] | yes | 570 samples, 0 flagged, max gap 103 ms (tol 2000) |
| type: difference, key: IAS, lanes: [2, 1], at: [5, 18], expect: 0, tol: 0.5 | yes | mean -0.004 over 130 pairs, expected +0.000 (tol 0.5) |
| type: difference, key: IAS, lanes: [2, 1], at: [30, 48], expect: scripted, channel: ias, tol: 0.5 | yes | mean +8.003 over 180 pairs, expected +8.000 (tol 0.5) |
| type: flagged, lane: 2, key: IAS, flag: bad, window: [61, 75] | yes | 140 of 140 samples bad, first at 61.02 s |
| type: valid, lane: 2, key: IAS, window: [78, 88] | yes | 100 samples, 0 flagged, max gap 104 ms (tol 2000) |

Overall: PASS

Truth: X-Plane at 10.110.10.167
