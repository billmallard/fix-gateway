# NDNUP1 on the Beelink (AER-8256, 2026-12-16)

The ND key under N UP, pressed on the bench, with both branches staged by
`bench-deploy.sh --ref` (owner AVIONICS, issue AER-8256):

- fix-gateway `aer-8256/nd-skips-arc-nup` @ cd389855
- pyEfis `aer-8256/nd-skips-arc-nup` @ d7ee7249

The active `tessera/map.yaml`, `databindings/stock.yaml` and
`buttons/map-nd.yaml` were `cmp`-identical to the staged checkouts. The panel
map is the configurator's map tab in `screens/managed.yaml`, as configured on
the bench, which already binds `orientation_key` and `nd_mode_key`. The one
session-local change was to put MAP first on the rail, so that `AD_PRESS`
reaches the map page. It was restored from a backup and checked with `cmp`.

Presses are `AD_PRESS 15` (ORIENT) and `AD_PRESS 16` (ND), written to
`/dev/tessera`: the panel's own synthetic touch. The plugin counted 12
presses, 0 refused. `cycle.log` has the readback of `MAPORIENT` and
`MAPNDMODE` 3 s after every press, beside the frame taken then, and the
SHAs and service PIDs at the start and the end (they did not change).
X-Plane was not running, so the map holds its last track (022) with NO POS.

The bench was found at N UP over ARC. Track up first:
- TRK UP: ARC, then 16 -> 2 (CTR), 0 (OFF), 1 (ARC).
- ORIENT -> N UP with ARC held: `MAPNDMODE` stays 1 (drawn as the rose, the key's ARC grey),
  then 16 -> 2, 0, 2, 0. ARC is never reached.
- Back: ORIENT -> TRK UP at OFF, 16 -> 1 (ARC), ORIENT -> N UP with ARC held,
  which is the state the bench was found in.

Files:

- `glass_trkup_strip.png`, `glass_nup_strip.png`, `glass_flip_strip.png`:
  `ffmpeg -f x11grab` frames of the kiosk, cropped to the map tab (x 1248
  to 1920, top 1050 rows, 1:1), one per row of the lists above.
- `panel_trkup_rows.png`, `panel_nup_rows.png`, `panel_flip_rows.png`: the
  Tessera map page's bottom row (ORIENT 15, ND 16) for the same frames, top to
  bottom. `panel_nup_arc.png` is the whole page at N UP over ARC. These are
  drawn by the firmware's renderer (`doc/plugins/images/tessera/README.md`,
  the Beelink gcc build), from the layout `panel_layouts.py` makes. That layout
  is the shipped page with the map keys read off the bus (`live_keys.txt`)
  and each frame's readback from `cycle.log`. The bench has no camera, so
  these are renders of what the plugin sends, not photos.
- `glass_button_looks.png`: pyEfis's glass ND button (`buttons/map-nd.yaml`)
  in each look, drawn offscreen by pyEfis's own Button class
  (`button_looks.py`). The configurator's map tab has no ND button. It is on
  the map-controls test screen, which the bench does not show.

`session.sh` is the bench script. Run one phase at a time under
`flock /tmp/pyefis-bench.lock`: `setup`, `restart`, `cycle`, `status`,
`restore`. `strips.py` builds the strips from the frames and renders.
Afterwards both repos went back to `dev` with `bench-deploy.sh --restore=<repo>`,
and the active map page, binding and button were `cmp`-identical to `dev`.
