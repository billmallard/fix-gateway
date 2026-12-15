# onspeed_alt_lag

| Criterion | Pass | Detail |
|---|---|---|
| type: valid, lane: 1, key: ALT, window: [2, 88] | yes | 860 samples, 0 flagged, max gap 105 ms (tol 2000) |
| type: valid, lane: 2, key: ALT, window: [2, 88] | yes | 860 samples, 0 flagged, max gap 103 ms (tol 2000) |
| type: track, lane: 1, key: ALT, channel: palt, window: [2, 88], tol: 10, lag: 0.3 | yes | 860 samples, worst |error| 5.114 (tol 10.0) |
| type: track, lane: 2, key: ALT, channel: palt, window: [12, 88], tol: 10, lag: 10.2 | yes | 760 samples, worst |error| 4.320 (tol 10.0) |
| type: departs, lane: 2, key: ALT, channel: palt, window: [12, 88], min: 30, lag: 0.3 | yes | 760 samples, worst |error| 103.634 (must exceed 30.0) |

Overall: PASS

Truth: X-Plane at 10.110.10.167
