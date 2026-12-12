# Evidence: the node diagram (WEB1b, AER-7816, fix-gateway#445)

Rendered from the real gateway, run from a copy of the shipped config, in
headless Chrome at a phone's width (390 CSS px, device scale 2). This is a
phone-sized render, not a photo of a phone.

The copy changes only what the render needs: two engines of four cylinders
and three tanks (`variables.yaml`), `canfix` on python-can's virtual bus,
demo off, `rpi_bmp085` on (off a Pi it fails to load, which shows a failed
plugin), and the page on loopback. `gateway.py` runs the gateway and, in the
same process, three CAN-FIX nodes sending frames on the virtual bus: 0x31
(engine 1's tach and CHTs), 0x32 (engine 2's) and 0x40 (the three tanks;
tank 3 with the quality bit set, which the gateway stores as `BAD`). The
frames go through the canfix plugin, so the writers are the real
`canfix:0xNN`.

| File | What it is |
|---|---|
| `home-no-profile.png` | The home page with no aircraft profile on the box: no feed path, and the note saying so |
| `home-profile.png` | The same after `profile.json` is copied into place as `aircraft_profile.json`: labels, roles and feed paths |
| `keys-node-0x40.png` | Tapping Node 0x40: its keys in the key table |
| `keys-engine-1.png` | Tapping Engine 1: its tach and CHT keys |
| `api_graph_no_profile.json`, `api_graph_profile.json` | `/api/graph` at the two moments |
| `profile.json` | The profile fixture (`meta.fuel` schema 2) |

Regenerate, from the repository root, with python-can and python-canfix on
`PYTHONPATH` (in the sandbox, also `FONTCONFIG_FILE` pointing at a fonts.conf
that lists a DejaVu directory, or Chrome draws no glyphs):

```sh
CHROME=/path/to/chrome-headless-shell sh doc/evidence/aer-7816-node-diagram/capture.sh
```
