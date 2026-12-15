# mavlink_roll_drift

| Criterion | Pass | Detail |
|---|---|---|
| type: valid, lane: 1, key: ROLL, window: [2, 88] | yes | 860 samples, 0 flagged, max gap 103 ms (tol 300) |
| type: valid, lane: 2, key: ROLL, window: [2, 88] | yes | 860 samples, 0 flagged, max gap 104 ms (tol 300) |
| type: track, lane: 1, key: ROLL, channel: roll, window: [2, 88], tol: 1.0, lag: 0.2 | yes | 860 samples, worst |error| 0.362 (tol 1.0) |
| type: track, lane: 2, key: ROLL, channel: roll, window: [2, 19], tol: 1.0, lag: 0.2 | yes | 170 samples, worst |error| 0.313 (tol 1.0) |
| type: difference, key: ROLL, lanes: [2, 1], at: [75, 85], expect: scripted, channel: roll, tol: 0.5 | yes | mean +5.998 over 100 pairs, expected +6.000 (tol 0.5) |

Overall: PASS

Truth: synthetic, profile gentle
