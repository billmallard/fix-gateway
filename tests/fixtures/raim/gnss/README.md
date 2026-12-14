# A recorded `gnss` pack (RAIM3, AER-8027)

`gnss_navcen-20261127.json` is the `mp-gnss/1` document makerplane-data's RAIM1
builder writes (makerplane-data `docs/gnss.md`), built from that repository's
recorded NAVCEN responses: the YUMA almanac of GPS week 2447 (time of
applicability 2026-11-29T17:04:00Z, GPS time), 32 satellites, and the NANUs
through 2026105, which resolve to 9 outage windows. Used by
`tests/plugins/flightplan/test_raim.py` and `tests/sim/test_raim3_flight.py`,
which add their scripted outages to it as extra NANU windows.

NAVCEN data is a work of the US federal government (17 U.S.C. 105); the pack
records it as `LicenseRef-US-Government-Work`, with NAVCEN's attribution.

It is the document only: no `pack_meta`, no signature. The device reads the same
JSON at `<data root>/gnss/current/gnss.json`; the signature is checked by the
updater that installs it, not by fix-gateway.

## Regenerating

From a makerplane-data checkout (`dev` at `34e36e4b52bb`):

```
python3 -m packtools.cli make-gnss --fixture tests/fixtures/gnss/navcen-20261127 \
    --now 2026-11-27T16:00:00Z --out gnss_navcen-20261127.json
```

The builder writes canonical bytes (sorted keys, fixed separators), so the same
inputs give the same file.
