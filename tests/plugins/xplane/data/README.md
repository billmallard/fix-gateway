# X-Plane crossfill fixtures

X-Plane's nav data on the bench is licensed (XPNavData, from cycle 2611) and
may not be reproduced: `src/fixgw/sim/XPLANE_BEHAVIORS.md`, XPB-021. So the
two crossfill fixtures keep only X-Plane's behaviour, and every ident, position
and elevation in them is the FAA's, from the FAA CIFP (`FAACIFP18`, cycle 2611,
effective 2026-10-29, public domain).

## `fplx3_g1000_plugin.jsonl` (FPLX4, rebuilt in AER-7983)

The in-sim plugin's log from the FPLX3 G1000 bench check (X-Plane 12.4.4,
SR22, 2026-12-01), recorded against XPNavData 2611 and rebuilt by
`fplx3_faa_rebuild.py`:

- Kept as recorded: every line, its time, direction and order; every message
  and its fields (hello, connect plan, acks, heartbeats, read-backs, rollback,
  the pilot's edit); each read-back entry's type, ident and order, doubled
  entries included (`WINCH WINCH`, `MQO MQO`).
- From the FAA: each entry's position; an airport's elevation (its reference
  point record) and a runway's (its landing threshold record). VORs by their
  navaid record; fixes by the destination's terminal waypoint record, else
  the en-route one.
- An entry for a leg with no fix (type 0, `(800)`): X-Plane names it by the
  FAA leg altitude (the KSMX RNAV 12 missed approach's CA to 800 ft), so the
  name and altitude are kept. It is never compared, and takes the position of
  the entry before it.
- A lat/lon entry that is not a runway (type 2048: XFT1, or BLOSS, which
  X-Plane's data lacks): X-Plane made it from the point the gateway sent, so
  it holds the gateway's coordinates and is kept. The script refuses one more
  than 1e-5 deg from every point the gateway sent under that ident.
- The plan text X-Plane re-saved (`"plan"`) gets the same position and
  elevation on each of its lines, in X-Plane's format (`%.6f`, trailing space).
  A departure re-saved in flight holds the aircraft's altitude there, not the
  airport's elevation, and keeps it.
- Lines the gateway sent (`"dir": "out"`) are the gateway's own, from its FAA
  data, and are unchanged.

The script refuses to run unless it writes the original back byte for byte
with its own formatting, unless every ident has an FAA record, and unless
every line of the plan text has an entry to take its position from. To rebuild:

    python3 fplx3_faa_rebuild.py ORIGINAL.jsonl FAACIFP18 > fplx3_g1000_plugin.jsonl

The original log is not in this repository. The same script rebuilt the
FPLX4 and FPLX5a bench logs in `doc/evidence/` and xplane-fpl-bridge's
`bench/` logs (AER-7986); it still rebuilds this fixture byte for byte. The FAA file is in the CIFP
download from https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/cifp/.

What changed against the recording: positions by at most 1.1e-5 deg (under
0.001 nm; the type-0 entry aside), KSBA's elevation by 1 ft, and the two KSMX
runway elevations, which differ from the FAA threshold elevations by more.
No test compares these values: the crossfill tests read
the fixture's wording, entry types and order, and a fix moved 3 nm in it fails
none of them.

## `fplx2_procedures.jsonl` (FPLX2 block a, FPLX7)

Built the same way in fix-gateway #532, from maos-workspace
`makerplane/briefs/fplx2_evidence/a_ground_sr22.jsonl`. Its method, including
`RZS4` (4 nm from RZS on the course from FLOUT, no FAA record), is in the
comment above `FPLX2` in `test_xplane_crossfill.py`.

The ident lists and positions in `test_xplane_crossfill.py` (`PLACES`,
`ROUTE_TEXT` and the inline read-backs) are FAA CIFP 2611 too.
