# ATTSRC1: the proposed source comparison, replayed (AER-8919, fix-gateway#694)

The evidence for `doc/attitude_source.md` section 6: the comparison rule of its
sections 5.2 to 5.4 run over a recorded flight, with faults planted on top.

| File | What it is |
|---|---|
| `replay.py` | The rule, standalone (no fixgw import), and the cases. Its docstring says what the input pair is and is not |
| `results.md` | Its output, unedited |

The input is FGCMON's X-Plane run xp3,
`doc/evidence/aer-8623-fgcmon/xplane/xp3/keys.csv.gz`, already in the tree: 30.2
minutes of coupled flight in turbulence, with X-Plane's attitude and ArduPlane
SITL's own estimate both recorded.

```sh
cd doc/evidence/aer-8919-attsrc1
python3 replay.py > results.md
```

Python 3 standard library only, about 6 s. The synthetic second heading uses a
fixed seed (8919), so the output is the same on every run.
