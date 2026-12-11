# The aircraft page (`aircraft_page`)

The aircraft's own web page, read-only (BACKLOG WEB1, fix-gateway#442). Open
it from a phone or laptop on the aircraft's Wi-Fi to see whether everything
is talking without a shell:

- **Status:** the gateway's version, every plugin that loaded, running or
  not, with its own status lines, and every plugin that failed to load, with
  the error.
- **Keys:** every FIX key with its value, units, quality flags (`OLD`, `BAD`,
  `FAIL`, `SECFAIL`) and the plugin that writes it, filterable by name or
  description.
- **Data packs:** each pack's cycle, status and expiry, and the advisories
  that apply, from makerplane-data's status file when it is on this box;
  "unknown" when it is not.
- **Recordings** (WEB2, fix-gateway#443): the data recorder's files, newest
  first, with the date and time each opened and its size, each a download,
  byte for byte the file on disk. The CAN frame file beside a recording, when
  frame capture is on, downloads too.
- **Flights as G3X CSV** (BRF55, fix-gateway#472): each flight, one gateway
  run, in the Garmin G3X Touch data log format, which FlySto and Savvy read
  from a G3X. The
  link sits on the flight's first recording.
- **Log** (WEB2): the gateway's last log records, filterable by level and
  logger, and downloadable as text.

Everything is also JSON, the page's read API (below), for scripts and for the
pages built on it (WEB1b's node diagram, WEB2's logs and flight data).

The page needs no internet: no script, font, stylesheet or image comes from
anywhere, and the HTML pages carry no script at all. The key filter is a
plain form that reloads the page.

## Read-only

Nothing on the page changes the aircraft, in any phase of flight, and no
phase of flight hides anything on it.

- Every path answers `GET` and `HEAD` only. `POST`, `PUT`, `DELETE`, `PATCH`
  and `OPTIONS` get `405` on every path, and the body is never read.
- The plugin reads `status.get_dict()` and `database.writers()` on each
  request. It never writes a key and never adds a database callback: a
  callback runs in the writing plugin's thread, so a slow page would stall
  that plugin.
- The database names the plugin behind every write (the innermost
  `fixgw.plugins` module on the stack), so the proof is the writer registry:
  after a run that reads every route, `aircraft_page` is in no key's writers.
  `tests/plugins/aircraft_page` checks this on its own and in the real gateway
  from the shipped config, and checks that a write made while a request is
  served would show up.

The flight-plan exchange is a separate page (`fpl_exchange`, port 8080),
because it posts pending plans. Each page links to the other when both are
on.

## The pages

| Path | What it shows |
|---|---|
| `/` | Status, the data packs, and the gateway's details (configuration file, CPU and memory, key count) |
| `/keys` | The keys a plugin has written. `q=` filters by name or description (any case, 64 characters at most); `all=1` lists every key, written or not |
| `/recordings` | The data recorder's files, newest first, each linked to its download; or why there are none |
| `/recordings/<name>` | One listed file, as a download (`application/octet-stream`, `Content-Disposition: attachment`) |
| `/flights/<name>` | One flight as a G3X CSV download (`text/csv`), `<name>` as `g3x.name` in the recordings JSON |
| `/log` | The recent log, newest first. `level=` shows that level and above (`DEBUG` to `CRITICAL`, or a number); `logger=` shows that logger and the loggers below it, so `fixgw.netfix` covers `fixgw.netfix.client` but not `fixgw.netfixer` |
| `/log.txt` | The same records as text, oldest first, in the gateway's stderr format, as a download. The same `level=` and `logger=` |

## The read API

Every reply is JSON with `"api": 1`. The number changes only when a field is
removed or changes meaning; new fields can appear without it changing, so a
reader must ignore fields it does not know.

| Path | Reply |
|---|---|
| `GET /api` | `{"api": 1, "routes": {path: description}}` |
| `GET /api/status` | `version`; `gateway`, the non-plugin entries of the gateway's status; `plugins`, `[{"name", "running", "status": {...}}]` with each plugin's own `get_status()` lines; `load_failures`, `[{"name", "error"}]` |
| `GET /api/keys` | `filter`, `every`, `count`, `total` and `keys`, `[{"key", "description", "value", "units", "old", "bad", "fail", "secfail", "annunciate", "writers": [...]}]` in key order. The same `q=` and `all=1` as `/keys`. A non-finite value is sent as its text (`"nan"`), so the reply stays JSON |
| `GET /api/recordings` | `state` (`"on"`, `"stopped"` when the recorder loaded but is not running, `"empty"`, or `"off"` when the gateway loaded no recorder), `reason` when there are no files, `directory`, `recording` (the name of the file being written, or null), `count`, `bytes` (all files, frame files included), and `files`, `[{"name", "date", "opened", "index", "bytes", "recording", "frames": {"name", "bytes"} or null, "g3x": {"name", "segments"} or null}]`, newest first. `g3x` is set on a flight's first recording: the name its CSV downloads by from `/flights/<name>` and how many recordings the flight spans. `index` is the segment's index in its gateway run, null for an hourly file from before segments |
| `GET /api/log` | `state` (`"on"`, or `"off"` when `recent log records` is 0), `capacity`, `held`, `level`, `logger`, `count`, and `records`, `[{"time", "level", "logger", "message"}]`, oldest first. The same `level=` and `logger=` as `/log` |
| `GET /api/packs` | `state` (`"known"` or `"unknown"`), `reason` when unknown, `file`, `written` (the file's time, UTC), `generated` and `worst` from the file, `packs`, `[{"id", "name", "kind", "status", "severity", "cycle", "effective", "expires", "days", "next_cycle", "next_effective", "detail"}]`, and `advisories`, `{"enabled", "checked", "error", "active": [{"id", "severity", "title", "applies", "action"}]}` or null |

`writers` is the runtime registry: a key's writers are the plugins that have
written it since the gateway started, `canfix:0xNN` for a CAN-FIX node.

### Pack currency

The pack file is the one `pyefis-data status --json --out` writes
(makerplane-data `pyefis_data/cli.py`), by default
`~/.makerplane/pyefis/status.json` in the home of the user the gateway runs
as. It is optional. The page reads it on each request and says "unknown",
with the reason, when the file is missing, larger than 1 MiB, not JSON, has no
pack list, or records a failed check. Fields it does not know are ignored. On
a hub whose displays are separate boxes the file is on the displays, not
here, and the page says so; a hub-wide pack view is a later question.

### Recordings

The page lists what the `data_recorder` plugin this gateway loaded has
written, through the recorder's own definition of its layout
(`data_recorder/segments.py`), so a change to how the recorder names its files
changes both at once. With the recorder off the page says so; files an
earlier run left are not looked for, because the page knows the directory
only from the running recorder's config. A recording still being written
downloads what is on disk at the moment of the request, up to the recorder's
last flush (`flush_seconds`).

The page never deletes, renames or accepts a file.

Nothing outside the recorder's directory can be read. A download is found by
its name in the listing made for that request; the request path is never
joined onto the directory. The listing leaves out anything that is not a
regular file inside the directory: a symlink, to a file or to a directory, is
not listed, and the file is opened without following a link. Tests cover
`..`, encoded `..`, absolute paths, and both kinds of symlink out.

### Flights as G3X CSV

A flight is one gateway run, from start to shutdown, as a G3X writes one log
per power-up: the run's segments in order, as `segments.runs()` groups them.
Its CSV is made as it downloads, by `fixgw.plugins.data_recorder.g3x`, which
is also a command for a recordings directory copied off the box:

    python3 -m fixgw.plugins.data_recorder.g3x --list ~/.makerplane/fixgw/fdr
    python3 -m fixgw.plugins.data_recorder.g3x <any recording of the flight> --ident N123AB

The file follows a published G3X Touch log (log content version 1.02): the
`#airframe_info` line, a row of display names with units, a row of short
column keys, then one row a second in local time with the UTC time and
offset beside it. The first 71 columns are the G3X Touch's fixed block, by
its names and in its order; then engine 1 (`E1 OilT`, `E1 OilP`, `E1 RPM`,
`E1 MAP`, `E1 FFlow`, `E1 CHT1`-`6`, `E1 EGT1`-`6`), fuel quantity
(`FQty1`-`3`), `Volts1` and `Amps1`. Temperatures are in degrees F, as a
US-unit G3X logs them. The column-to-key table and the reference header are
in `g3x.py` and `tests/fixtures/g3x/`. The UTC offset is this box's time zone
at the recorded time (`--utc-offset` overrides it on the command line).

A cell is blank, never zero, when the gateway had no value: the key is not
recorded, nothing wrote it during the run, or it was old, bad or failed at
that second. A key that is only in a recording's opening snapshot does not
count as written, since the snapshot holds every key at its initial value
whether or not a source exists. So a setting written before the recorder
started and never changed exports blank. Columns the gateway has no key for
(GPS altitude, the nav and autopilot block, transponder) are always blank.

An importer that requires a value in every row will refuse a flight with no
engine data: the open-source g3xtools reads `E1 OilP` as a whole number in
every row.

### Recent log

The gateway logs to stderr (journald on a Pi). It also keeps a copy of its
last records in memory, `recent log records:` in `default.yaml` (2000 by
default, 0 for none), from the moment logging is configured at start-up, so
the start-up records are there. It keeps what the logging levels in
`default.yaml` let through, `WARNING` and above as shipped; set a lower level
there to see more. A logging call never waits on the copy: it takes no lock,
and once full the oldest record is dropped. A message longer than 8192
characters, traceback included, is cut.

## Network

- **Off by default** (`AIRCRAFT_PAGE: false`). A test runs the real gateway
  from the shipped config and finds the port refused.
- **Source filter.** `allow:` lists the networks a client may connect from.
  Empty accepts any IPv4 client. An entry that does not parse accepts nobody,
  and the error is logged. A refused client's connection is closed without
  an answer. `host:` can bind the server to the Wi-Fi interface only.
- At most 4 connections are served at once, and the next is closed; a
  connection idle for 10 s on one read is dropped.

The allow-list and the capped server are `fixgw/lanserver.py`, shared with
`fpl_exchange` and with `gdl90_out`'s discovery filter.

What this does **not** protect against: anything that can reach the page can
read every key, the plugin list, the configuration path, the flight
recordings and the gateway's log. There is no
login. Keep it on the aircraft's own network, with `allow:` set to it; it is
never meant to be reachable from the internet.

## Configuration

`connections/aircraft_page.yaml`:

| Key | Default | Meaning |
|---|---|---|
| `host` | `""` | Address to listen on; `""` is every interface |
| `port` | `8000` | TCP port |
| `allow` | `[]` | Client networks, e.g. `["192.168.10.0/24"]`; empty is any |
| `pack_status` | `~/.makerplane/pyefis/status.json` | makerplane-data's pack status file |

Turn it on in `preferences.yaml.custom`:

```yaml
enabled:
  AIRCRAFT_PAGE: true
```

and open `http://<panel>:8000/`.

An install that edited `default.yaml` or `preferences.yaml` keeps its own
copy, which has no `aircraft_page` entry: add `AIRCRAFT_PAGE_CONFIG` to the
connection includes in `default.yaml`, and
`AIRCRAFT_PAGE_CONFIG: connections/aircraft_page.yaml` under `includes:` in
`preferences.yaml.custom`.
