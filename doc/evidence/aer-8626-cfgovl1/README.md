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

## Live bench, after the merge (#648, `f64b7159`)

`bench/kiosk-after-migration.png`: the Beelink kiosk at 2026-12-21 18:24Z,
after the migration. Both files are the shipped copies (unedited mtime), the
bench lines come from the overlays, and fixgw started clean. X-Plane was not
running, so the glass shows NO POS, as it did before the migration.

`bench/kiosk-xplane-live.png`: the same bench at 2026-12-22 10:24:21Z, during
sim-bench session `ce316327b61d` (AER-8617). X-Plane answers the RREF
subscriptions the overlay addresses to `10.110.10.167`
(`10.110.10.167.49001 > 10.110.10.241.49005` in tcpdump), and netfix reads
fresh values (flags `00000`) at 10:24:12Z:

```
@rLAT;34.43388366699219;00000
@rLONG;-119.84809112548828;00000
@rPITCH;-8.559470176696777;00000
@rROLL;1.7450520992279053;00000
@rIAS;92.6878433227539;00000
@rALT;7986.58349609375;00000
@rHEAD;28.05230712890625;00000
```

The red NAV flag and `CRS ---` are expected: that session flies no flight
plan. Frame grabbed with `ffmpeg -f x11grab -i :0 -frames:v 1` on the
Beelink; values read with `@r<KEY>` on netfix port 3490.
