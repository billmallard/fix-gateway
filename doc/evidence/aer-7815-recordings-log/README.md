# WEB2 evidence: recordings and the recent log at a phone's width (AER-7815)

The real gateway from a copy of the shipped config, with `demo` (on in the
shipped config) as the data source, and `aircraft_page`, `fpl_exchange` and
`data_recorder` turned on in `preferences.yaml.custom` as a user would. One
change from the shipped config: the root logger is at `INFO` rather than
`WARNING`, so the recent log holds the start-up records. An hourly file from
before segments, `2026-12-10.09.json`, is placed in the recordings directory
first so the listing shows both kinds. Each page is rendered in headless
Chrome at 390 CSS px wide, device scale 2 (780 px images).

**What this is not:** a phone on the bench box's Wi-Fi, or a Pi. It is the
same HTML a phone would get, rendered by a desktop engine at a phone's width.

| File | What it shows |
|---|---|
| `recordings.png` | `/recordings`: the open segment (being written) and the hourly file, newest first, with the time each opened and its size |
| `log.png` | `/log`: every record the ring held, newest first |
| `log-filtered.png` | `/log?level=INFO&logger=fixgw.data_recorder` |
| `api_recordings.json`, `api_log_filtered.json` | the read API's replies from the same run |
| `recent.log` | `/log.txt`, the text download |
| `downloads.txt` | the open segment downloaded against the file on disk, the hourly file compared with `cmp`, four paths outside the directory answering 404, and `POST` answering 405 |

Regenerate from the repository root (headless Chrome, and fonts that
fontconfig can find):

    CHROME=/path/to/chrome-headless-shell sh doc/evidence/aer-7815-recordings-log/capture.sh
