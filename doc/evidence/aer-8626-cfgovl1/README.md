# CFGOVL1: the sim bench's edited connection files as overlays (AER-8626)

`bench-active/` holds the Beelink sim bench's hand-edited
`connections/xplane.yaml` and `connections/tessera.yaml`, copied from
`~/makerplane/fixgw/config` on 2026-12-21. Their `.dist` copies matched this
branch's shipped files byte for byte (`cmp`), so every difference between the
two is the bench's own.

`bench-overlays/` holds the same bench-only lines as `.custom` overlays: the
X-Plane address, the RREF block, the five blanked `recv:` rows, `dataref_hz`
and the crossfill host for `xplane.yaml`, and the udev port for `tessera.yaml`.
The ROT and engine-gauge datarefs the bench file also carried are now shipped,
so they are not in the overlay.

`compare.py` lays each overlay over the shipped file with the gateway's own
loader and compares the result with the bench file:

```
python3 doc/evidence/aer-8626-cfgovl1/compare.py
```

Output on this branch:

```
xplane: lists replaced whole: ['xplane.recv.3', 'xplane.recv.4', 'xplane.recv.17', 'xplane.recv.18', 'xplane.recv.20']
  only in the bench file: xplane.recv.16 = ['_', '_', '_', '_', '_', '_', '_', '_']
tessera: lists replaced whole: none
  identical
```

The one difference is row 16. The bench file blanked it; the shipped file has
no row 16 since BRF43. Neither config reads a slot from that row.

The live bench step (revert both files to shipped, install these overlays,
restart fixgw, bench check, X-Plane and Tessera) follows the merge. Until then
the bench's gateway would ignore the overlays.
