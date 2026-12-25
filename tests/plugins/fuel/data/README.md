# Fuel plugin test data

`fuelring1_run2_fuel.jsonl.gz`: the FUELRING1 spike's X-Plane run 2, copied
byte for byte from pyEfis `docs/images/fuelring1/run2/fuel.jsonl.gz` (pyEfis
`dev`, last changed in fe86fd21; sha256
`4ebe4dd780e87b4c2504eadaf15aa04bdf3374f2605f41fc12c35998abf384dd`).
xplane-bench session `e5d1276a0355`, flown 2026-12-24 10:37Z: X-Plane 12
SR22, an air start, a climb to 8,500 ft at about 115 KIAS, cruise, and a 500
fpm descent, logged at 5 Hz by the spike's bench hook (pyEfis
`docs/images/fuelring1/kit/fuelclimb.py`). pyEfis `docs/fuel_range_rings.md`
section 1.3 describes the flight; `tools/fuelring_replay.py` there is the
replay this repo's `test_fuelring_replay.py` follows.

Fetch it again with:

    gh api -H "Accept: application/vnd.github.raw" \
        "repos/billmallard/pyEfis/contents/docs/images/fuelring1/run2/fuel.jsonl.gz?ref=dev" \
        > fuelring1_run2_fuel.jsonl.gz
