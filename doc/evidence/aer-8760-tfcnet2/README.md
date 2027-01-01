# AER-8760 (TFCNET2) evidence: the tfcnet plugin on the Beelink map

Plugin: [doc/plugins/tfcnet.md](../../plugins/tfcnet.md). Captured 2026-12-23
on the Beelink (simulator bench): fix-gateway `aer-8760/tfcnet2-plugin` @
`aeef6127`, staged with `bench-deploy.sh --ref`, and pyEfis `dev` @
`775b7e84`. The plugin ran inside the bench's own fixgw, with `TFCNET: true`
and the shipped `connections/tfcnet.yaml` (adsb.fi, 40 nm, 2 s). STRATUX and
DEMO were off.

Traffic data: adsb.fi open data, https://adsb.fi (personal, non-commercial
use; the block dumps below are adsb.fi data).

| File | What it is |
|---|---|
| `tfcnet2_map_t40_t70.png` | The map pane, about 40 s (left) and 70 s (right) after fixgw started with the plugin on, 1:1 crops of x11grab frames |
| `tfcnet2_targets_zoom.png` | The two targets inside the 10 NM ring, 1:1, the same two moments |
| `tfcnet2_glass_t70.png` | The whole screen at 70 s |
| `block_t40.txt`, `block_t70.txt` | The TFC block read back over netfix at each frame: `TFCSRC`, `TFCCOUNT`, `TFCDROP`, ownship, then per occupied slot each field as `value;aobfs` |
| `run_capture.sh` | The capture, as run under the bench lock |
| `standin.py` | The parked-ownship stand-in |
| `dump_block.py` | The block dump |
| `mutants.py` | The nine planted faults and the tests that catch each (run from the repository root; every line should read KILLED) |

## What to see

- Internet traffic on pyEfis's own traffic layer, read from the TFC block
  that the plugin wrote through the stratux `TrafficWriter`. At 10 NM two
  targets are inside the ring; the other 11 or 12 are farther out in the
  40 nm query.
- Between the frames both move east along their tracks, and one descends:
  `+257` at 40 s, `+252` at 70 s.
- `TFCSRC` reads 2 (internet) at both frames, and `TFCCOUNT` 13 and then 14,
  with no flag set.
- Every slot has `EXTR` true. Each position is dead-reckoned from its own
  time to the write, and a position plus its snapshot's age is over 1 s
  nearly always. The spike predicted this (section 5, item 4).
- `block_t70.txt` slot 2 reads `old` (`01000`): its newest adsb.fi position
  passed 6 s, so the plugin stopped re-reporting it, and the writer evicts it
  at 10 s.
- Nothing on the glass yet says the traffic is from the internet. pyEfis
  reading `TFCSRC` for a `TFC (NET)` label is TFCNET3.

## What the capture did on the bench, and what was put back

- **The branch was staged** with `bench-deploy.sh --ref
  fix-gateway=aer-8760/tfcnet2-plugin --owner AVIONICS --issue AER-8760`.
  The first staging, at `4dded8a7`, carried a `;` in the `TFCSRC`
  description. That is netfix's field delimiter, and pyEfis drew nothing from
  16:17:30 to about 16:19:30 UTC. `aeef6127` fixed the description and was
  staged over it. `tests/test_database.py`'s netfix-report test catches this
  shape.
- **Config, for the capture only.** The bench's `default.yaml` carries a
  bench-only line, so the deploy does not refresh it and its include list
  lacked `TFCNET_CONFIG`. `run_capture.sh` added it, and `TFCNET: true` in
  `preferences.yaml.custom`, from backups. Both files were then put back from
  those backups and checked with `cmp`, byte-identical.
- **Parked ownship stand-in.** The sim bench has no position outside its
  flying window (23:00 to 06:00 Central). `standin.py` wrote `LAT`/`LONG`
  (35.966, -83.265, the bench position) and `ALT` 1300 over netfix once a
  second for 150 s. When it stopped, the plugin logged "no valid ownship
  position; not polling" and, 7 s later, "no successful traffic poll for 7 s;
  traffic source failed": liveness, on the bench.
- **fix-gateway was restored** with `bench-deploy.sh --restore=fix-gateway`.
  Heads after: pyEfis `dev` `775b7e84`, fix-gateway `dev` `dc4f52d9`,
  makerplane-data `dev` `9623b8c`, and the staging claim cleared. The first
  staging also pulled pyEfis from `b009e739` to `775b7e84`, a docs-only
  change, which stays.
- **pyEfis was restarted** by each deploy. The map is at its start-up 10 NM.
- `connections/tfcnet.yaml` stays in the bench's config directory, seeded by
  fixgw at start. Nothing on `dev` includes it.

## Reproduce

On the Beelink, as `pyefis`, with the branch staged and the three scripts in
`~/bench-scratch/aer8760`:

```sh
flock -w 900 /tmp/pyefis-bench.lock sh ~/bench-scratch/aer8760/run_capture.sh
```

Then put the config back from `~/bench-scratch/aer8760/*.bak` and restore
fix-gateway with `bench-deploy.sh --restore=fix-gateway`.
