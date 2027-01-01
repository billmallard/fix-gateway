# TAWS2 evidence: the terrain alert prototype and its runs

The record is [`../../terrain_alert_spike.md`](../../terrain_alert_spike.md);
its section 12 has every command. In short:

- `flta.py`: the prototype engine (offline; no key, no plugin).
- `tso_tables.py`, `tables_md.py`: the TSO-C151c Class C table lines and their
  bounds; `results/tables.*`.
- `paths.py`, `nuisance.py`, `summarize.py`: the false-alarm cases on real
  terrain; `results/nuisance.*`.
- `recordings/`: X-Plane truth logs from earlier sim-bench sessions, cut to 4 Hz
  by `extract_recordings.py`.
- `dsm_runways.py`: the terrain pack against every runway end; `results/dsm_conus.*`.
- `make_timing_tracks.py`, `timing.py`: bench timing; `results/timing_*`.
- `plot_case.py`: the images.

Images (`images/`), made with
`python3 plot_case.py --data $DATA --case "<case>" --variant <variant> --out images/<file>`:

- `circuit_kege25_none.png`, `circuit_kege25_base.png`: "pattern KEGE 25 left"
  with no near-runway logic (`none`) and with the recommended set (`base`).
- `valley_middlefork_base.png`: "valley Middle Fork Salmon at 2U8 1000 ft",
  `base`.

Blue is no alert, amber caution, red warning; an x marks the predicted conflict.
The lower panel is the height flown against the terrain under the aircraft.
