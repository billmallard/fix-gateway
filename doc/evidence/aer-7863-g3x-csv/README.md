# BRF55 evidence: a recorded flight as a Garmin G3X CSV (AER-7863)

Two flights, converted by `fixgw.plugins.data_recorder.g3x`:

1. **`demo_flight.csv`**: the real gateway from a copy of the shipped config,
   with `demo` (on in the shipped config) as the data source and
   `aircraft_page` and `data_recorder` turned on in `preferences.yaml.custom`
   as a user would, `aircraft_ident: N123MP`, on loopback. After 100 s the
   flight's CSV is downloaded from the page's `/flights/<name>` link, as a
   pilot would on a phone. `recordings.png` is `/recordings` at that moment
   in headless Chrome at a phone's width (390 CSS px, device scale 2).
2. **`syn1_demo9_flight.csv`**: the 24-minute SYN1 demo9 climb-out profile
   (`python3 -m fixgw.sim generate`, nav keys only, no engine keys), placed
   as a recording and converted with the command line, `--utc-offset=-08:00`.

`check.py` then reads each CSV: rows and time span, whether the first 71
columns equal the published G3X Touch header in `tests/fixtures/g3x/`, which
columns hold a value, which engine columns are blank, whether any engine cell
is a 0 or a 32 (0 C in F), and what the open-source
[g3xtools](https://github.com/ryandrake08/g3xtools) log reader
(`g3xlog.py`, Apache-2.0, at commit
`3a8731f07f2d8e40a0fe536538e0d5ae96e6f826`) makes of it. g3xtools is used as
the one G3X importer that can be run here; FlySto's and Savvy's importers
are not public.

| File | What it shows |
|---|---|
| `check.txt` | the result for both CSVs |
| `demo_flight.csv`, `demo_flight_headers.txt` | the page's download and its HTTP headers |
| `syn1_demo9_flight.csv` | the command line's output for the SYN1 flight |
| `recordings.png` | the flight's "Flight as G3X CSV" link on `/recordings` |
| `api_recordings.json` | the read API's reply, with the `g3x` field |

What `check.txt` shows:

- Both CSVs: the first 71 display names and short keys equal the reference,
  every row has all 94 cells, and no engine cell is 0 or 32.
- `demo_flight.csv`: `demo` writes 4 cylinders and 2 tanks, so CHT5-6,
  EGT5-6 and `FQty3` are blank in every row. g3xtools accepts it and
  classifies it a flight.
- `syn1_demo9_flight.csv`: no engine keys, so every engine column is blank.
  g3xtools refuses it: it reads `E1 OilP` as a whole number in every row.
  That is the cost of "blank, never zero" with a strict reader.

**What this is not:** an upload to FlySto or Savvy. The CSVs here are the
files to try there.

Regenerate from the repository root (headless Chrome, fonts that fontconfig
can find, and a g3xtools checkout with `g3xlog.py`, `sdcard.py` and
`cache.py`):

    CHROME=/path/to/chrome-headless-shell G3XTOOLS=/path/to/g3xtools \
      sh doc/evidence/aer-7863-g3x-csv/capture.sh
