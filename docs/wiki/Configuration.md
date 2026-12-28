# Configuration

FIX-Gateway is configured entirely by YAML files under `src/fixgw/config/`.
Two questions are answered there: **which plugins run** (and how), and **what
keys exist** (and their aircraft-specific values). Getting-started walkthrough:
[`doc/getting_started.rst`](https://github.com/billmallard/fix-gateway/blob/dev/doc/getting_started.rst).

## The files

| File | Answers | Edit? |
|---|---|---|
| `default.yaml` | the database file, init files, which connection files are read, logging | rarely |
| `preferences.yaml` | maps each `*_CONFIG` name to a connection file, and holds the `enabled:` on/off flags | **no** — use `preferences.yaml.custom` |
| `preferences.yaml.custom` | your overrides of `preferences.yaml` | yes |
| `connections/<plugin>.yaml` | one plugin's settings | **no** — use `connections/<plugin>.yaml.custom` |
| `<any file>.yaml.custom` | your overrides of the file beside it ([below](#site-overlays-custom)) | yes |
| `database.yaml` | the key namespace (a set of includes) | **no** — use `database/custom.yaml` |
| `database/custom.yaml` | your added/overridden keys | yes |
| `database/variables.yaml` | engine/cylinder/tank/node counts | prefer a `variables:` block in `preferences.yaml.custom` ([[The FIX Database]]) |
| `init_data/*.ini` | initial + aircraft-specific values (V-speeds, bands) | yes (`custom.ini`) |

`{CONFIG}` in a path setting expands to the config directory, so paths stay
portable. The server expands it in `database file` and `initialization files`;
some plugins expand it in their own path settings (`canfix`, `canaerospace`,
`dronecan` and `avionicsduino` in `mapfile`, `data_recorder` in `filepath`, `state_persist`,
`flightplan`, `audio` and `fuel` in `state_file`, and `fuel` in `log_file`).

## Turning a plugin on or off

Every shipped plugin is already wired in. Turning one on or off is a single flag
in `preferences.yaml.custom`:

```yaml
enabled:
  XPLANE: true
  DEMO: false
```

The server reads `preferences.yaml`, then merges `preferences.yaml.custom` over
it, key by key. Leave `preferences.yaml` alone so updates can replace it; it
lists every flag and its shipped value. Every other config file takes a
`.custom` the same way: see [Site overlays](#site-overlays-custom).

How the flag reaches the plugin:

**1. The connection file** `connections/<name>.yaml` describes the plugin:

```yaml
xplane:
  load: XPLANE                  # a flag name, looked up in preferences 'enabled:'
  module: fixgw.plugins.xplane  # the Python module
  # ...any plugin-specific settings (passed to the plugin as self.config)
```

`load:` may also be a plain `yes` / `no`, which skips `enabled:` entirely, so
no flag can change it; no shipped connection file does this. A flag name that is
missing from `enabled:` counts as off.

**2. `preferences.yaml`** maps a stable include name to that file, and sets the
flag:

```yaml
includes:
  XPLANE_CONFIG: connections/xplane.yaml
enabled:
  XPLANE: false
```

**3. `default.yaml`** lists which include names are read:

```yaml
connections:
  include:
    - NETFIX_CONFIG
    - COMPUTE_CONFIG
    - XPLANE_CONFIG
```

The shipped `default.yaml` lists every connection file in `connections/`
except the test suite's `test.yaml`, and `preferences.yaml` has a flag for
each, so you only ever touch the flag. The full plugin catalogue is on the
**[[Plugins]]** page.

> **One key, one writer.** Before enabling two source plugins, check they don't
> both write the same keys — e.g. `xplane` and `stratux` both publish attitude
> and will fight. Enable exactly one source per key (see
> [[Architecture]] → *One key, one writer*).

## Site overlays (`.custom`)

To change a shipped config file, put only your changes in `<file>.custom` beside
it and leave the file itself alone. `preferences.yaml.custom` is the first
example of the rule; it applies to every YAML file the server reads:
`default.yaml`, every `connections/` file, `database.yaml` and the files under
`database/`. A plugin's own map file (`mapfile`) takes one as well.

```yaml
# connections/xplane.yaml.custom
xplane:
  ipaddress: 10.0.0.20          # the X-Plane machine
  datarefs:
    VPATH: sim/flightmodel/position/vpath
```

The server reads the file, then lays the `.custom` over it:

- **Mappings merge key by key**, at every depth. Above, `datarefs:` keeps every
  shipped row and gains `VPATH`; every other `xplane:` setting stays shipped.
- **Anything else replaces**: a number, a string, `null` and **a list**. A list
  in your overlay replaces the shipped list whole, so you own that list from
  then on and an update to it no longer reaches you. Overlay a list (a Tessera
  `pages:`, a `recv:` row) only when you need a different one.
- **Nothing deletes a shipped key.** `null` is a value, as it is in the shipped
  files; turn a block off with its own `load:` or `enabled:` setting.
- The overlay applies to the file actually read: with
  `includes: {XPLANE_CONFIG: mine.yaml}`, the server reads `mine.yaml.custom`.
  An overlay may change an `include:` itself.

Because the shipped file is never edited, every update keeps refreshing it (see
[Running](#running)), and your lines ride on top of the new version. The log
names each overlay at start, at WARNING, with every list it replaces:

```
WARNING:...:cfg - Config overlay applied: '.../connections/tessera.yaml.custom'; it replaces these lists in full: tessera.pages
```

A `.custom` whose file is gone (renamed upstream) is not read, and the log says
so at start. An update never ships a `.custom` (`preferences.yaml.custom`
excepted), so yours are never replaced or frozen.

**Moving an edited file to an overlay.** Copy the lines you changed into
`<file>.custom`, then delete the edited `<file>`. The next start copies the
shipped version back, marked unedited. Copying `<file>.dist` over it does not
work: the copy has a fresh timestamp, so it still counts as edited. A gateway
release from before overlays ignores `.custom` files, so rolling back past it
drops your overlaid settings.

**Errors stop the start.** A file or overlay that does not parse, and a key
written twice in one mapping, are load errors that name the file and line.
Before overlays, a file that did not parse loaded as empty, and a repeated key
silently kept the last value.

## Initial and aircraft-specific values

`init_data` files set values after the database is built — this is where an
airplane's numbers live. They use a simple `KEY[.aux] = value` syntax:

```ini
# aux values (V-speeds) on the IAS key
IAS.Vs   = 48
IAS.Vne  = 165
# a gauge band
OILP1.lowAlarm = 25
# a plain initial value
NAVSRC   = 2
```

A key may be named with a database variable from `database/variables.yaml`,
so one line sets every key it stands for: with `c: 6`, `CHTec.highAlarm = 230`
sets `CHT11` to `CHT16`. To give one of them its own value, name it on a later
line (`CHT13.highAlarm = 220`).

Comments go on their own line, starting with `#`. Anything after the `=` is
the value, so a trailing comment becomes part of it, and a bad aux value stops
the gateway at startup.

`default.yaml` lists the init files in order (later overrides earlier), so a
layered setup is idiomatic:

```yaml
initialization files:
  - "{CONFIG}/init_data/default.ini"                 # sensible defaults
  - "{CONFIG}/init_data/tires.ini"
  # - "{CONFIG}/init_data/airplanes/cessna/c170b.ini"# per-airframe
  # - "{CONFIG}/init_data/engines/rotax/582.ini"     # per-engine
  - "{CONFIG}/init_data/custom.ini"                   # your edits win
```

Make your edits in `custom.ini` (and `database/custom.yaml`) so software updates
to the shipped files still reach you.

## Runtime state vs. configuration

Most values are *sensed* (written by a source every cycle). A few are *pilot
selections* — e.g. `NAVSRC` (the EFIS nav-source selector) or `POSSRC` (the
position source, automatic or a pinned slot). Those aren't sensed,
so left alone they reset to their `init_data` default on every start. The
`state_persist` plugin (on in the shipped config; `STATE_PERSIST: false` turns it off) remembers the last value of
selected keys across restarts, so a selection survives a reboot:

```yaml
state_persist:
  load: STATE_PERSIST
  module: fixgw.plugins.state_persist
  keys:              # keys whose last value should persist
    - NAVSRC
    - GPSSRC
    - POSSRC
    - MAPDCLTR         # ...and the other moving-map keys, then XFILL and PITCHSET
  # state_file: "{CONFIG}/persist_state.json"   # optional; default shown
  # restore_delay: 2.0                           # seconds after start
```

It restores the saved values `restore_delay` seconds after start, then saves
any change to the file within a second.

## Running

```bash
./fixGw.py                        # start the server (installed: fixgw)
./fixGw.py --config-file PATH     # use a specific default.yaml
./fixGw.py --debug                # or --verbose; raise the log level
./fixGwClient.py                  # console debug client (installed: fixgwc)
./fixGwClient.py --gui            # GUI debug client
```

Without `--config-file`, the server runs from `~/makerplane/fixgw/config/`. On
every start it copies the shipped config there: missing files are copied, files
you have not edited are updated to the new version, and a file you have edited
is left alone, with the new version written beside it as `<name>.dist`. That is
why edits belong in the `custom` files and `.custom` overlays: the rest keep
receiving updates.

With `--config-file`, the server reads that file and the `preferences.yaml`
beside it. A file outside `~/makerplane/fixgw/config/` is never updated, which
suits a per-aircraft config directory.

Under systemd the server exits at once unless `default.yaml` has
`auto start: true` (the shipped value).

### Log size

A warning logged from a hot loop is the usual way a disk fills. The server
passes at most `per interval` repeats of one log line (same logger, level, file
and line) every `interval` seconds and replaces the rest with one line, for
example `suppressed 990 repeats (over 10 in 1 s) of: ...`. The defaults are in
`default.yaml`; an install without the setting uses them too:

```yaml
log rate limit:
  per interval: 10   # 0 turns the limit off
  interval: 1.0
```

Under systemd, also cap the journal itself: copy
`extras/extras/journald-aerocommons.conf` to
`/etc/systemd/journald.conf.d/50-aerocommons.conf` and restart
`systemd-journald`. It sets `SystemMaxUse=200M` and `RuntimeMaxUse=50M`.

`recent log records` in `default.yaml` (2000) is how many log records the
gateway also keeps in memory, for the `aircraft_page` plugin's log view
([[Plugins]]). `0` turns it off.
