# TESSND1 on the Beelink (AER-8180, 2026-12-15)

The Tessera map page's ND key (16) pressed on the bench, with fix-gateway
`aer-8180/tessnd1` @ 560f8acb staged. pyEfis was staged twice:

- `aer-8180/tessnd1` @ 984cd67a for the OFF, ARC and CTR frames.
- `aer-8180/tessnd1-with-maporient2` @ 236b2b3d for the N UP frame. That is
  this branch merged with MAPORIENT2's (`aer-8173/maporient2`, pyEfis#891),
  so the frame shows what the pilot sees once both have landed.

The session's local lines, as `session.sh setup` makes them:

- The shipped `variables.yaml` (`s: 67`) and `tessera/map.yaml` (key 16)
  replaced the active copies.
- `nd_mode_key: MAPNDMODE` was added to the panel map in `screens/managed.yaml`.
  The configurator does not bind it yet.
- MAP was put first on the rail.

The pyEfis stock binding on `TSBTN{id}67` came from the staged checkout.

Presses are `AD_PRESS 15` and `AD_PRESS 16`, written to `/dev/tessera` from a
second fd: the panel's own synthetic touch. The plugin counted 7 presses and
0 refused. `MAPNDMODE` went 1, 2, 0, 1 on the ND presses. Frames are
`ffmpeg -f x11grab` of the kiosk, cropped to the map tab (x 1248 to 1920,
1:1). X-Plane was not running, so the map holds its last track (022) with
NO POS.

- `glass_nd_strip.png`, left to right: ND OFF, ARC, CTR, then N UP over ARC
  on this branch alone. Without MAPORIENT2 the ND keeps the arc track up, as
  on `dev` today.
- `glass_nup_strip.png`, left to right: N UP over ARC on this branch alone;
  N UP over ARC with MAPORIENT2, which draws the north-up CTR rose while
  `MAPNDMODE` stays 1; TRK UP again, back to the arc.
- `panel_strip.png`: the map page at OFF, ARC, CTR, and N UP over ARC, drawn
  by the firmware's renderer (`doc/plugins/images/tessera/README.md`). The
  bench has no camera. `panel_layouts.py` renders the shipped page from the
  map keys read off the bus during the session (`live_keys.txt`), setting
  only `MAPNDMODE` and `MAPORIENT` to each state. The rail is the shipped
  order, not the session's.

Afterwards the panel file, the rail and the two config files were restored
from backups. `cp -p` kept their shipped mtime, so fixgw still refreshes them.
`cmp` was clean on each. Both repos went back to `dev` with
`bench-deploy.sh --restore=<repo>`.

`session.sh` is the script, run one phase at a time under
`flock /tmp/pyefis-bench.lock`: `setup`, `restart`, `check`, `state`,
`press [key]`, `grab <name>`, `restore`.
