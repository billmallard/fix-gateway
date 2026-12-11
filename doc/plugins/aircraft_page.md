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

## The read API

Every reply is JSON with `"api": 1`. The number changes only when a field is
removed or changes meaning; new fields can appear without it changing, so a
reader must ignore fields it does not know.

| Path | Reply |
|---|---|
| `GET /api` | `{"api": 1, "routes": {path: description}}` |
| `GET /api/status` | `version`; `gateway`, the non-plugin entries of the gateway's status; `plugins`, `[{"name", "running", "status": {...}}]` with each plugin's own `get_status()` lines; `load_failures`, `[{"name", "error"}]` |
| `GET /api/keys` | `filter`, `every`, `count`, `total` and `keys`, `[{"key", "description", "value", "units", "old", "bad", "fail", "secfail", "annunciate", "writers": [...]}]` in key order. The same `q=` and `all=1` as `/keys`. A non-finite value is sent as its text (`"nan"`), so the reply stays JSON |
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
read every key, the plugin list and the configuration path. There is no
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
