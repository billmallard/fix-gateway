# MAPORIENT1 on the Beelink (AER-8141, 2026-12-15)

The Tessera map page's ORIENT key (15) pressed on the bench, with both PR
branches staged: fix-gateway `aer-8141/maporient1` @ 13416b41 and pyEfis
`aer-8141/maporient1` @ f95ace3e. The session's local lines were replaced first:
the shipped `variables.yaml` and `tessera/map.yaml` were copied over the active
ones (they differed from the session's only in comments), and the session's
`TSBTN{id}66` binding was removed from the active `databindings/default.yaml`,
so the stock binding is what carried the press.

Presses are `AD_PRESS 15` written to `/dev/tessera` from a second fd, the
panel's own synthetic touch. MAP was first in the bench's `connections/tessera.yaml`
for the session, so the panel showed it at fixgw start (`@xstatus` Page = MAP);
that came from config order, not a rail tap. The plugin counted 4 presses, 4
acks, 0 refused. Frames are `ffmpeg -f x11grab` of the kiosk, cropped to the
map tab (x 1248 to 1920, 1:1). X-Plane was not running: the map holds its last
track (022) with NO POS, which is enough to show the rotation.

`nd_on_strip.png`, the bench panel as configured (`nd_mode: expanded`, no ND
key): MAPORIENT 1, 0, 1 after each press, and the map stays TRK UP in all three.
The ND arc is track up by design (`view_orientation`), so on this panel the key
changes its word and not the map.

`nd_off_strip.png`, the same map with `nd_mode: "off"` for the session: NORTH UP,
TRK UP, NORTH UP, following MAPORIENT 1, 0, 1.

Afterwards the panel file, the rail order and the bindings were restored from
backups (`cmp` clean), and both repos went back to `dev` with
`bench-deploy.sh --restore=<repo>`.

`session.sh` is the script, run one phase at a time under
`flock /tmp/pyefis-bench.lock`: `setup`, `restart`, `state`, `grab <name>`,
`press`, `ndoff`, `restore`.
