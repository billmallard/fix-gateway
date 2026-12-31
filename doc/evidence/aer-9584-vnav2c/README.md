# VNAV2c evidence: the FAS block CRC over a whole pack (AER-9584)

`crc_whole_pack.py` runs the engine's own on-load check
(`fixgw.plugins.flightplan.fas.crc_ok`, the CRC-32Q encoded from the pack's
decoded columns) over every row of a procedures pack's `fas_blocks` table.

`crc_whole_pack_2613.txt` is its output on the Beelink bench's installed
pack, `/home/pyefis/makerplane-data/procedures/2613/procedures.sqlite`
(makerplane-data `procedures-conus`, cycle 2613, effective 2026-12-24,
schema_version 4; sha256 `bddb1b9b...f638f724`), copied off the bench on
2026-12-31 and run with:

    PYTHONPATH=src python3 doc/evidence/aer-9584-vnav2c/crc_whole_pack.py procedures.sqlite

All 4,915 FAA blocks (4,196 LPV, 719 LP) re-compute to their published CRC
from the columns. That pack predates makerplane-data AER-9154: it has no
`service_levels` table, so the engine offers no LP or LPV on it. The first
pack with both is the first cycle built after AER-9154 reached `main`.
