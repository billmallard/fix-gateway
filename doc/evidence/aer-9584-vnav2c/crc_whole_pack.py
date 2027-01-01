#  SPDX-License-Identifier: GPL-2.0-or-later
"""Re-check every FAS block in a procedures pack the way the engine does on
load (fixgw.plugins.flightplan.fas.crc_ok: the CRC-32Q encoded from the
decoded columns), and count which the engine would take as flyable.

    PYTHONPATH=src python3 doc/evidence/aer-9584-vnav2c/crc_whole_pack.py <procedures.sqlite>
"""

import collections
import sqlite3
import sys

from fixgw.plugins.flightplan import fas, procedures_pack


def main(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    meta = dict(tuple(r) for r in con.execute("SELECT key, value FROM pack_meta"))
    print(f"pack {meta.get('id')} cycle {meta.get('cycle')} schema_version {meta.get('schema_version')}")
    total, bad = collections.Counter(), []
    supported = collections.Counter()
    for row in con.execute("SELECT * FROM fas_blocks"):
        total[row["approach_type"]] += 1
        if not fas.crc_ok(row):
            bad.append(f"{row['airport']} {row['approach_ident']} {row['runway']}: published {row['crc']}, "
                       f"from the columns {fas.crc(row)}")
        if procedures_pack.fas_supported(row):
            supported[row["approach_type"]] += 1
    print(f"blocks: {sum(total.values())} {dict(sorted(total.items()))}")
    print(f"re-compute to the published CRC from their columns: {sum(total.values()) - len(bad)}")
    print(f"fail: {len(bad)}")
    for line in bad:
        print(f"  {line}")
    print(f"straight-in LP/LPV with usable limits (fas_supported): {sum(supported.values())} "
          f"{dict(sorted(supported.items()))}")
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    print(f"service_levels table: {'service_levels' in tables} (without it the engine offers no LP or LPV)")


if __name__ == "__main__":
    main(sys.argv[1])
