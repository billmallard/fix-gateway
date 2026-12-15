# Writing a Plugin

A plugin is a Python module with a `Plugin` class that talks to the database.
Because everything goes through the database, a new plugin needs to know nothing
about any other plugin — read the keys you need, write the keys you produce.

Start from [`src/fixgw/plugins/skel.py`](https://github.com/billmallard/fix-gateway/blob/dev/src/fixgw/plugins/skel.py)
and read [`doc/plugin.rst`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugin.rst).

## The shape

A plugin with one worker loop lets `PluginBase` own the thread. Override
`loop_body()`, which the worker calls until shutdown, and `worker_setup()` if
something has to happen once first, such as opening the port:

```python
import serial
import fixgw.plugin as plugin

class Plugin(plugin.PluginBase):
    def worker_setup(self):
        try:
            self.port = serial.Serial(self.config["port"], 9600, timeout=0.5)
        except serial.SerialException:
            raise plugin.PluginFail("Could not open " + self.config["port"])

    def loop_body(self):          # one pass; keep each pass short
        line = self.port.read_until()
        # ...parse, then write to the database:
        # self.db_write("IAS", value)
```

The base starts the worker as `self.thread` in `run()`. `stop()` sets
`self.stopping`, joins the worker and raises `plugin.PluginFail` if it outlives
`join_timeout` (1 s). `dynon`, `gpsd` and `shadin` use this shape.

Rules that matter:

- **Each `loop_body()` pass must return promptly.** The worker checks
  `self.stopping` between passes, so use short I/O timeouts. To pause, use
  `self.stopping.wait(seconds)`, which wakes at shutdown.
- **A `PluginFail` from either hook logs its message and ends the worker.** Use it
  for a device you cannot reach. Any other exception ends the worker too, and the
  gateway's thread hook logs its traceback under your plugin's name.
- **`is_running()` is the worker's liveness.** When the worker ends, for any
  reason, the status page shows `Running: False`. The server checks about every
  four seconds and exits when no plugin is running. A plugin that fails to load
  appears there too, with its error.
- **A pure callback plugin needs no thread:** override `run()` to register its
  callbacks and return, and `stop()` to remove them.
- **Older plugins override `run()` and `stop()`** and start their own
  `MainThread`. They still work, and `is_running()` reads their `self.thread`.
  Such a `run()` must not call `super().run()`: the base raises
  `NotImplementedError` for a plugin that does not define `loop_body()`.
  `tests/arch/plugin_lifecycle_baseline.yaml` lists them, and a new plugin may not
  join that list.
- If you override `__init__`, call `super().__init__(...)` first.

## The database API (from `PluginBase`)

| Call | Does |
|---|---|
| `self.db_read(key)` | read the current value |
| `self.db_write(key, value)` | write a value (a source's main job) |
| `self.db_get_item(key)` | get the raw item (to set `.bad`/`.fail`/aux directly) |
| `self.db_callback_add(key, fn, udata=None)` | subscribe: `fn` is called when `key` changes |
| `self.db_callback_del(key, fn, udata=None)` | unsubscribe (do this in `stop()`) |
| `self.config` | your plugin's settings dict (from its connection YAML) |
| `self.log` | a logger (`.info/.debug/.warning/.error`) |

**Callback signature** — `fn(key, value, udata)` — where `value` is the item
tuple `(value, annunciate, old, bad, fail, secfail)`:

```python
def on_ias(key, value, udata):
    if not isinstance(value, tuple):
        return                    # meta/aux updates arrive as non-tuples; skip
    v, annunc, old, bad, fail, secfail = value
    ...
```

## Two idioms worth copying

**A source** reads a device and writes keys — and flags them honestly. Prefer
letting `tol` handle staleness (just stop writing when the device is quiet), and
set `bad`/`fail` when you *know* the data is wrong:

```python
self.db_write("OILP1", psi)
self.db_get_item("OILP1").fail = sensor_open_circuit
```

**A consumer / derived plugin** subscribes and reacts. Register in `run()`,
unregister in `stop()`:

```python
def run(self):
    for key in self.config.get("keys", []):
        self.db_callback_add(key, self.on_change)
```

Two house patterns you'll see throughout the codebase, worth following:

- **Construct-never-raises:** a missing device / bad config should degrade
  gracefully (log + no-op), never crash the gateway on startup.
- **Ignore non-tuple callbacks:** metadata/aux updates fire your callback with a
  non-tuple `value` — guard with `isinstance(value, tuple)`.

## `get_status()`

Optionally return a dict of status the user can see (connection counts, message
counters). An `OrderedDict` keeps your fields in order:

```python
def get_status(self):
    return OrderedDict([("connected", self.connected),
                        ("messages", self.msg_count)])
```

## Wiring it in

Four coordinated edits load your plugin (same as any other — see
**[[Configuration]]**):

1. `connections/<name>.yaml` — `{ load: NAME, module: fixgw.plugins.<name>, ... }`
2. `preferences.yaml.custom` — `includes: { NAME_CONFIG: connections/<name>.yaml }`
3. `preferences.yaml.custom` — `enabled: { NAME: true }`
4. `default.yaml` — add `- NAME_CONFIG` to the `connections: include:` list

Put the module under `src/fixgw/plugins/`, add a test under `tests/`, and run
`make test`. The suite includes `tests/test_one_writer.py`, which starts the
gateway from each shipped configuration and fails if any key has two writers.
It also includes `tests/arch/test_key_writers.py`, which scans the source and
fails when a module writes a key that
[`src/fixgw/database/writers.yaml`](https://github.com/billmallard/fix-gateway/blob/dev/src/fixgw/database/writers.yaml)
does not list it as writing. Add your plugin to the line of each key it
writes. For a source key (`PROVIDER_KEYS` in `tools/check_key_writers.py`:
position, GPS altitude and accuracy, `ALT`, attitude, accelerations and rate of
turn, airspeed, `BARO`, the active waypoint and the navigation guidance), also
declare what your plugin does with its quality flags (`quality`), what the key does when the
device goes quiet (`on_loss`) and, for an altitude, position, heading, track
or accuracy key, its `datum`. Write the key names as literals or module
constants so the scan can see them. How:
[`doc/key_writers.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/key_writers.md).
