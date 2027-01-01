# Declaring who writes a FIX key (ARCHG1)

Every box talks to every other box through the FIX database, so a key is a
contract: one meaning, one unit, one datum, and one writer at a time. ARCH0
(AER-6340) found 53 keys with more than one live writer and nothing to stop the
54th. `ALT` alone has six writers, and among them they put at least three
different altitudes on the bus: indicated, MSL and pressure. This check stops that count from rising, and makes it fall as each key is
fixed.

Backlog item ARCHG1 (AER-6350). Policy: ORG-018 (maos-workspace).

## The records

| File | What it holds |
|---|---|
| `src/fixgw/database/writers.yaml` | One line per key that some module writes or reads: its units, the datum of an altitude or position key, its writers by kind, and its selector if it has one. For the source keys, each writer also declares its datum, quality and failure mode (below). Each fix-gateway reader declares what it needs and does without the key (PROV1, below). It is a design record: the gateway never loads it, and `database/*.yaml` is still the runtime truth for a key. |
| `tests/arch/key_writers_baseline.yaml` | The keys allowed more than one live writer today, each with its writers. It can only shrink. |
| `tests/arch/datum_baseline.yaml` | The keys whose writers declare more than one datum today, each writer with its datum. It can only shrink. |
| `tests/arch/concept_names.yaml` | The files allowed to define a class named `Waypoint`, `Point`, `Position`, `Leg`, `Plan` or `Route`, or a name ending with one (`ApproachLeg`), which it lists by its own name, and of any class whose fields hold an ident and `lat`/`lon` (CONCEPT2). |

`tools/check_key_writers.py` scans the tree and checks it against all of them.
CI runs it inside the pytest step (`tests/arch/test_key_writers.py`). A failure
is also printed in the job summary. To run it locally:

```sh
python tools/check_key_writers.py      # prints each failure; exit 1 if any
```

## What counts as a writer

The scan is static. It imports nothing from `plugins/` and finds a write when:

- a module calls `db_write`, `write`, `set_value` or `setValue` with a key:
  a literal, a module constant (`KEY = "ALT"`), or a name built from literal
  text whose expansions are keys: an f-string (`f"QVOTE{n}"`), a `%` format
  (`"FPLIMP%dID" % i`) or `.format` (`"FPL{}ID".format(i)`). A placeholder bound
  by a loop over literals (`for field in ("ID", "LAT")`) stands for those
  strings, and a `range()` or `enumerate()` counter, or a `%d`, for digits;
- a module writes in a loop over literal keys
  (`for key, value in (("FPLSEQ", n), ...): write(key, value)`);
- a module calls one of its own functions that hands a parameter on to a write
  (`_setval(key, v)`, two levels deep);
- a module sets `.value` on, or calls `.set()` on, an item it got with
  `get_item("KEY")`;
- shipped YAML names a key under a write path: a canfix map's `inputs` (bus to
  database), and elsewhere an `output` or `outputs`, such as a compute function;
- a module that writes in a loop over a key table declares the table as a
  module constant named `SOURCE_KEYS`, `ENGINE_KEYS` or `OUTPUT_GROUPS` (demo,
  onspeed), and every key in it is a write;
- a simulator's key map names the key: the X-Plane connection's `recv` rows
  and `datarefs` map, and the `<output>` chunk names of the FlightGear protocol
  file (`fix_fgfs.xml`);
- demo streams the rows the `fixgw.sim` generator builds, so a key a row is
  given in `sim/generator.py` or `sim/fplroute.py` (`row["FPLCMD"] = c`, a
  `(key, value)` pair on a `writes` list) is a demo write, except the `REF*`
  keys. `ROW_STREAMS` in the scanner names those files;
- a module takes a traffic source slot (`fixgw.plugins.stratux.traffic.open_slot`
  or `.claim`), so it writes every key of both slots
  (`config/database/traffic_slots.yaml`, TFCNET4; its config names the slot)
  through `TrafficWriter`, at the call's line. The slot keys are built
  (prefix + `"%d" % n`) and the counters go through `self._block(...)`, so the
  writes themselves are not seen (TFCREG1);
- a compute `group` row named with a database variable (`TFCkTGT`) writes each
  key it expands to, as compute expands it (TFCNET4).

A key written under a computed name (`db_write(self.key, v)`) is not seen. Write
the key as a literal, a module constant or one of the tables above, so the
record can name it. Unseen today, among others: `rais` (keys from the RAIS server's own
configuration), the config-named keys of `rpi_bmp085`, `rpi_button`,
`rpi_mcp3008` and `rpi_rotary_encoder`, the profile-named keys of `hidmap`, and
`knobster`, `megasquirt`, `mgl`,
`rtl_433` and the keys a `tessera` page file pulses or sets (its autopilot
requests, `APCMD`, are declared at the write).

Files under `tools/`, `examples/` and the tests are not writers: they write to a
bench, not to an aircraft.

Two shapes reach a key without naming it at the write (OUT1, AER-6521):

- an item a module gets from one of its own functions that returns the item
  for a key parameter (pyEfis's `self._item(ACK_KEY)`), then writes with
  `.value =`, `.set()` or `.output_value()`. `output_value()` is how pyEfis
  sends an item's value to the gateway;
- a loop over a module-level table of keys
  (`for key, value in zip(SLOT_KEYS, slots): db_write(key, value)`, and
  `enumerate`), where the table is a list of key literals, a comprehension
  over `"CASMSG{}".format(n)` or an f-string, or a `+` of such tables.

Three more were unseen until BRF37 (fix-gateway#454):

- a name bound to a write or a wrapper (`w = self.parent.db_write`, then
  `w("APENG", e)`, as the guidance computer writes);
- a dict from a literal word to a key name, bound anywhere in the module
  (`self.keys = {"supp": f"NAV{n}SUPP"}`, sdr_vor). `self.keys["supp"]`
  resolves as the f-string would, at a write, at `get_item(...)`, and through a
  wrapper that indexes the dict with its parameter (`_set(word, v)`:
  `get_item(self.keys[word]).set(v)`);
- `.set()` on an item fetched on the same line (`get_item("KEY").set(v)`).

The catalog the scan matches against is the shipped database read with two
engines (`CATALOG_VARS` in the scanner). With one engine, as `variables.yaml`
ships, the second engine's keys do not exist, and a plugin that writes one
(shadin's `FUELF2`) went unseen.

Four more shapes are pyEfis's (ARCHG2b, AER-6541):

- a function that hands its key to an item from such a getter
  (`fixbridge._set(key, v)`: `item = self._get(key)`, then `.value =` and
  `.output_value()`) is a write wrapper, so `self._set("FPLSEQ", n)` is a write;
- a function whose whole body returns a key name built from its parameters
  (`_slot_key(n, name)`: `return f"FPL{n}{name}"`) resolves at each call, with
  the call's arguments in the placeholders;
- a loop over a module-level tuple of rows written out in the source binds
  each name to its column (`for name, _, blank in SLOT_FIELDS`). X-Plane's
  autopilot adapter copies its dials into `ALTSEL`, `HEADBUG` and the rest
  this way, from `TARGETS`;
- an item from a binding the module makes for a key
  (`self._bank_bug = bugs.BugBinding("BANKBUG", self)`, then
  `self._bank_bug.item`).

Where the key comes from the panel config through another module, a static
scan cannot follow it: the altimeter's ALTSEL editor writes whatever
`alt_bug_dbkey` names. The write then says which keys it reaches, in a comment
on its line, or alone on the line above it:

```python
item.output_value()  # writes: ALTSEL
```

The comment must sit on a write the scan cannot name, and name keys the
database has; otherwise the scan stops with the file and line (a `ScanError`).
So a declaration cannot go stale silently: when the write moves or the scan
learns to name it, the comment has to change. Name the keys the shipped panels
use. A panel config that points the editor at another key is not seen.

The register sorts each module into one of these fields:

- **`writers`**: fix-gateway plugins and compute modules. These are live writers.
- **`pyefis`**: pyEfis instruments, such as the altimeter knob on `BARO` and the
  HSI on `NAVSRC`. These are live writers too. fix-gateway cannot scan pyEfis,
  so `--generate --pyefis` fills them from a scan of a pyEfis checkout, and
  ARCHG2 checks them from pyEfis's side. Writes whose keys come only from a
  panel's config (`hmi` actions, `button`, `listbox`, the kiosk defaults, live
  bindings, a gauge's encoder) are not seen.
- **`sim`**: X-Plane, FlightGear, demo, replay and test plugins. They stand in
  for a live writer, so they are declared but never count as a second writer.
- **`relay`**: netfix, command and the persisters. They pass on another
  client's write. One function is a relay inside a module that is not: the
  flight plan engine's `_republish_route`. After a restart it writes back the
  route block the editor last committed, unchanged and with the same
  `FPLSEQ`, as `state_persist` restores `NAVSRC` (`doc/flightplan_keys.md`).
  Its route-block writes are `relay: [flightplan]`. `FPLLDSEQ`, which only the
  engine writes, stays in `writers`. `RELAY_SITES` in the scanner names the
  function and the keys it may relay.

## The provider declaration (SRC4)

The writer list says who writes a key. It does not say what the number means
when each of them writes it, and ARCH2 (AER-6349) found that they disagree:
`GPS_ELLIPSOID_ALT` in two datums, `ALT` in four, `GPS_ACCURACY_HORIZ` as gpsd's
`epx`, MAVLink's `h_acc` or a constant. Consumers then rebuild what is missing:
the flight plan engine guesses that an install has no fix-type source because
the key was never written (AER-4217), and gdl90_out needs a per-install
`geo_altitude_datum` setting.

So every writer of a source key declares, in its key's line:

| Column | What it says | Tokens |
|---|---|---|
| `datum` | what the number is measured from; for an accuracy key, its statistic | altitude: `indicated`, `pressure`, `msl`, `ellipsoid`, `above_home`, `above_ground`, `density`; position: `wgs84`; heading and track: `magnetic`, `true`; accuracy: `p95`, `one_sigma`, `assumed`, `unstated`; and `unrecorded` |
| `quality` | how the writer tells a reader the value is good | `bad`, `fail` (flags it sets), `passthrough` (copies its source's flags), the FIX keys it writes that qualify this one (`GPS_FIX_TYPE`, `GPS_ACCURACY_HORIZ`), or `none` |
| `on_loss` | what the key does when the writer loses its input | `silence` (goes old after its tol), `fail`, `holds_last` (stays fresh on a dead source), `writes_zero`, `on_change` (a setting or an engine output), `follows` (a compute select) |
| `rate_hz` | how often it writes, where the code or its doc says | a number; leave the writer out when it is not known |

Each cell is `"<token>[, <token>]: note"`. The note says where the value comes
from, and what is wrong with it if anything is:

```yaml
GPS_ELLIPSOID_ALT: {units: ft, datum: {garmin_gnx375: 'msl: NMEA GGA altitude, above the geoid (GALT1)', ...}, quality: {garmin_gnx375: 'GPS_FIX_TYPE: no accuracy key', ...}, on_loss: {...}, writers: [...]}
```

The source keys are ARCH2 section 3.2's, listed as `PROVIDER_KEYS` in the tool:
position, GPS altitude and quality, `ALT`, attitude, accelerations and rate of
turn, airspeed, `BARO`, the active waypoint, and the navigation guidance from
`EXT*` to `COURSE`/`CDI`. `datum` applies to the altitude, position, heading,
track and accuracy keys among them. Simulators declare too: a sim that puts MSL
in `ALT` puts the wrong number in front of the pilot on the bench.

The record states today's truth, wrong parts included. It was seeded from
ARCH2 section 3.1 and read again against `dev` at `66dc8eb`. That tree has SRC1,
SRC2 and MAVALT1. Where the code could not settle a cell, it says `unrecorded`
or `unstated`. The gateway does not read this file, and nothing consumes the
columns yet: pointing the engine's integrity check and gdl90_out at them is a
follow-on.

A writer may also declare an `origin` (ORG-020): `own`, or `relayed: <device>`
when the value is another device's passed on. No cell means `own`. A redundant
lane needs this, because a relayed value is not independent. The first one is
onspeed's `IAS`: in a `SPHERICAL_PROBE` firmware build it is the airspeed the
EFIS sent to OnSpeed (`doc/plugins/onspeed.md`), so its cell is
`own, relayed: ...`.

## What reads a key (PROV1)

The writer columns say what each source puts on the bus. Nothing said what an
output needs, so nothing could say when an install fails to feed it. EFB5 and
EFB5b found that gdl90_out needs `GPS_ACCURACY_HORIZ` and
`GPS_ACCURACY_VERTICAL` by trial on a tablet, because the xplane provider
writes neither. The reader half records the need, and
`tools/check_provider_coverage.py` joins it to the writers for one install.

Each fix-gateway module that reads a key declares, in the key's line:

| Column | What it says | Tokens |
|---|---|---|
| `readers` | whether the reader's output is withheld, or useless to the device it feeds, without the key | `requires`, `optional` |
| `on_invalid` | what the reader sends or does when the key is old, bad, failed or never written. Every `requires` reader fills it | `not_available` (its protocol's "not available" code), `withholds` (does not send the message or produce the output), `flags_output` (its output carries the flags), `substitute`, `ignores`, `uses_value` (uses the value whatever its flags), `unrecorded` |
| `substitute` | what stands in when no source writes the key, and in the note its guard | a setting in the reader's connection config (`assumed_accuracy_ft`), or a key the reader reads (`TALT`) |

and per key, for an exchange between modules:

| Column | What it says |
|---|---|
| `handoff` | `echo_rule` on a pilot setting (roadmap 9.1(b)); or `staging: <SEQ key>`, the key the block's writer writes last, so a reader acts when it changes (`FPLSEQ`, `FPLIMPSEQ`) |

```yaml
GPS_ACCURACY_VERTICAL: {..., readers: {gdl90_out: 'requires: the geo altitude''s VFOM; ...'}, on_invalid: {gdl90_out: 'not_available, substitute: VFOM 0x7FFF, ...'}, substitute: {gdl90_out: 'assumed_accuracy_ft: only while no source has ever written the key; ...'}}
```

The readers declared so far are gdl90_out, fpl_exchange, flightplan, compute (a
function's `inputs`, and the keys of wind_triangle's `gate`), xplane (`send:`, `dataref_writes:` and its autopilot
adapter), canfix (`outputs`), tessera (`show:`, and the state keys its autopilot mode keys light from) and mavlink. pyEfis is not
declared here: ARCHG2 checks pyEfis from its side.

### The read scan

The scan reads the code for reads, as it does for writes: a read call
(`db_read`, `db_get_item`, `get_item`, `read` and the rest of `READ_CALLS`)
on a key named in any form the write scan names, and a module's own function
that hands a parameter on to one, at any depth. gdl90_out reads through
`accuracy_ft(key)`, which calls `valid(key)`, then `item(key)`, then
`get_item(key)`. A name bound to such a function (`v = self.r.valid`) is one
too. A class that subclasses a fix-gateway class imported by name
(`from fixgw.autopilot import Adapter`) takes the base class's reads and read
wrappers: the autopilot adapters read `APCMD` in
`fixgw/autopilot.py`, and those reads are xplane's and guidance's. Shipped YAML reads are listed in `READ_YAML` in the scanner: compute's
`inputs`, magvar's `altitude` and the keys of wind_triangle's `gate` (WIND2), a canfix map's `outputs`, X-Plane's `send` and `dataref_writes`, the
tessera page's `show`, and gdl90_out's `geo_altitude_key`.

- **A declared reader with no read in its code fails.**
  `GPS_ACCURACY_VERTICAL: writers.yaml lists gdl90_out as a reader, and the scan finds no read of it in gdl90_out's code`.
  The read moved, or stopped. Remove the reader, or read the key under a name
  the scan sees.
- **A read the register does not declare is a notice**, printed before the
  failures, for a module that declares a reader somewhere and does not write
  the key. It is not a failure, because a read under a computed name
  (`self.geo_key`, a traffic slot's `"TFC%d" % n`) is not seen, so the scan
  cannot show the declared side is complete.

The other reader checks: a `requires` reader with no `on_invalid`; a token
outside its column's list; an `on_invalid` or `substitute` cell for a module
that is not a reader; a substitute that is neither a key the reader reads nor
a setting in its shipped connection config; a substitute whose reader's
`on_invalid` does not say `substitute`; `echo_rule` on a key that is not a
pilot setting; and a `staging` key that is not in the database, or that no
writer of the block writes.

### Coverage for an install

```sh
python tools/check_provider_coverage.py ~/makerplane/fixgw/config/preferences.yaml.custom
python tools/check_provider_coverage.py PREFERENCES --reader gdl90_out   # every key it reads
python tools/check_provider_coverage.py --all --reader gdl90_out        # and every writer, with its datum
```

The input is a preferences file. Its `enabled:` block is laid over the shipped
`preferences.yaml`, as the gateway lays `preferences.yaml.custom` over it. For
each enabled reader the tool lists each `requires` key that no enabled module
writes and no substitute covers, and exits 1 when there is one. On the EFB5
bench set (xplane, gdl90_out, flightplan and compute) it prints both accuracy
keys for gdl90_out.

- **A writer** is an enabled module under `writers` or `sim`, since a simulator
  stands in for the source on a bench. The panel counts when `NETFIX` is
  enabled, because the panel reaches the bus through it. A relay never
  originates a value.
- **A substitute** covers the key when it is a key with an enabled writer, or a
  setting the install sets, read from the connection file the preferences'
  `includes:` names, in the install's directory first. The tool prints a
  `note:` line for each one in effect. The output then carries a value its
  source did not report, and the note says so.
- **Not followed:** whether a compute output's own inputs are fed. compute's
  missing inputs are listed under compute.

## Writers by class (ARCHG3b)

Roadmap 9.1 counts writers by class (Bill, 2026-11-26, card 08ec3c22 on
AER-6623), and the check counts them the same way:

- **A sensed or derived value has one live writer.** Rival sources reach it
  through a `select`. The baseline above is the debt against this rule.
- **The panel is one writer.** All of a key's `pyefis` modules count as one
  writer, `pyefis`, so the HSI and the autopilot panel both moving `HEADBUG` is
  one writer. The register still lists each module, so ARCHG2 can check each
  one from pyEfis's side. The baseline names the panel `pyefis`.
- **A pilot setting may have the panel and external devices as writers.** The
  settings are `ALTSEL`, `VSSEL`, `IASSEL`, `HEADBUG`, `NAV1CRS`, `NAV2CRS` and
  `BARO`, marked `kind: setting` in the register. Each external writer in
  `writers` declares an `echo` cell, which says whether it keeps from fighting
  the panel:

| `echo` token | What the writer does |
|---|---|
| `echo_rule` | Writes only when its device's value has moved past its eps from the value it last agreed with the bus. Holds a value it was sent until the device shows it, or a settle time passes. The reference is X-Plane's autopilot adapter (`plugins/xplane/autopilot.py`, `_sync_from_sim` and `_sync_to_sim`). |
| `overwrites` | Anything short of the echo rule: it writes each value its device reports, whatever the panel set. |

A setting whose external writers all declare `echo_rule` is allowed its
writers, and it is not on the baseline. A setting with an `overwrites` writer is
counted as any other key. 9.1(b) names only the echo rule (MAOS-DESIGN
`3c3970f`), so a device that holds the setting itself is `overwrites` too.
`BARO` is on the baseline for this reason, because of `canfix`:

- `canfix` sends the panel's value to the CAN-FIX node as a node-specific
  `ParameterSet` and writes back every broadcast the node sends. It does not
  resend what it just received, but nothing holds the panel's value until the
  node shows it, so a broadcast sent before the node applied the set puts the
  old value back on the bus.

`grand_rapids_eis` follows the echo rule (ARCHG3c). It sends nothing to the
EIS, so it writes the EIS's baro field only when the field moved from the value
it last wrote, and a setting made on the panel holds until the EIS's knob
moves. `BARO` keeps its baseline entry, with both devices, until `canfix`
follows the rule too. Simulators do not
declare an echo, because they never count as a writer.

The list of settings is `SETTING_KEYS` in the tool, not the register. Adding a
key to it is Bill's ruling, so a `kind: setting` on any other key fails.

- **A command channel may have the writers granted to it** (9.1(c), AER-7036).
  A command key carries events, not a value, and `seq` arbitrates its writers,
  so no `select` applies. The channels include `APCMD` and `FPLCMD`,
  marked `kind: command` in the register. `COMMAND_KEYS` in the tool names each
  one's granted writers: the panel on both, and the Tessera head on `APCMD`
  (Elon, AER-7033). A marked channel whose writers are all
  granted is not on the baseline. A writer outside the grant fails, because 9.1's
  `FPLCMD` block says a third writer needs its own ruling. An unmarked channel is
  counted as any other key.

- **A claimed key has one granted source at a time.** One source holds it
  for the process, and every other leaves it alone with a log line naming the
  holder, so the grant counts as one writer. The autopilot state keys
  (`fixgw.autopilot.claim`) are granted to `CLAIMED_WRITERS`, the guidance
  computer. A key marked `kind: claimed` outside them fails, a writer outside
  the grant fails, and a further claimed block is a ruling for Elon.

- **A slot key has one granted source per slot, by configuration.** Each
  source's config names its slot, and the first to open it holds it for the
  process. The position slots (`GPS1LAT` and the rest; `fixgw.position.claim_slot`)
  are granted to `SLOT_WRITERS`. The traffic source slots (`TFS1_*`, `TFS2_*`;
  `fixgw.plugins.stratux.traffic.open_slot`, TFCNET4) are granted to
  `TRAFFIC_WRITERS`, `stratux` and `tfcnet`, with `demo` the sim writer: Elon's
  ruling for the TFC block (TFCREG1, AER-8760, 2026-12-23), carried to the
  slots when compute's traffic select became the TFC block's one writer. A
  writer outside a grant is a ruling.

The class holds across writers for `APCMD` since AFC9 (AER-8335). Before it,
the verb and its seq were two keys, `APCMD` and `APCMDSEQ`, and two heads that
interleaved could make a source act on one head's verb twice and drop the
other's. Now each request is one `"<seq> VERB"` line, as `FPLCMD`'s is, and a
source acts on each write once (`doc/autopilot_keys.md`, "Requests").

### Quality flags at a handoff (WOLD1)

The database follows the same writer the register does. When a different
writer writes a key's value, the `old`, `bad`, `fail` and `secfail` flags
another value writer set are cleared, and the write applies its own
(Architecture's ruling, fix-gateway#592; roadmap 9.1, MAOS-DESIGN#59;
`doc/database.rst`, "Old"). A writer standing aside therefore leaves no flag
behind, and the writer taking over need not clear it. Before WOLD1 the
magnetic model had to clear MAGVAR's flags by hand when X-Plane took it (MAGV1).

The same writer keeps its flags across its own bare writes (AER-4450). A
flag from a writer that never writes the value (`fixgwc flag`, Net-FIX `@f`)
holds. A write from outside any plugin neither clears a flag nor takes one over.

This is not arbitration. On a key on the baseline, each value carries its own
writer's flags, so one failed source's `fail` alternates with the other's clean
writes. It does not stand over them. The remedy is still one writer through a
`select`.

## The checks, and what to do when one fails

**`ALT: newplugin writes it (src/...:42) and writers.yaml does not list newplugin`.**
Your module writes a key that the register does not list for it. This is the
step this change exists for: decide whether your module should write the key at
all.

- If the key is new, or your module is its first writer, add the module to
  the key's line in `writers.yaml`. A new key also needs its block in roadmap
  section 9.1 (MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md`). That block says
  what the key means, its units and datum, and who writes it.
- If the key already has a writer, read the next failure, which you will hit
  next.

**`VS: 2 live writers (a, b), and it is not on the baseline; add a selector`.**
A second live writer is not allowed. Use the bearing-pointer pattern (roadmap
9.1, `BRG1`/`BRG2`):

1. Each source writes a key of its own, such as `NAV1CDI` and `GPSCDI`.
2. A pilot-set or configured key chooses between them, such as `NAVSRC`.
3. One compute `select` in `config/connections/compute.yaml` writes the shared
   key (`CDI`), so the shared key has exactly one writer.

The scan reads the `select`s from `compute.yaml` and records each one as the
key's `selector`. A key with a selector passes only when the selector is its
only live writer.

**`HEAD: gained live writer(s) c; the baseline allows only a, b`.**
A key that already has several writers cannot gain another. The fix is the
same selector. Adding the module to the baseline is the change a reviewer is
told to refuse.

**`HEAD: now has 1 live writer(s) and is still on the baseline`** and
**`HEAD: lost writer(s) c`.**
Good news: a key got fewer writers. Delete the entry, or the module, from
`tests/arch/key_writers_baseline.yaml`. The baseline only shrinks, and this
check is what makes it shrink.

**`VS: writers.yaml lists gone under writers, and the scan finds no write from it`.**
The register must state today's truth, so remove the stale writer.

**`FPL1ALT: writers.yaml gives a datum for a str key`.**
A datum describes a number. An altitude constraint string or a path terminator
has none, so remove it; `--generate` drops it too.

**`HEAD: writers.yaml lists no writer; remove the entry, or say why it has none in no_writer`.**
A key the database declares for a writer that nothing shipped provides yet
has no writer to list. Say why in `no_writer`, as `CASACKBTN` does: the
`rpi_button` plugin writes whatever key its `btnkey` names, and no shipped
config names that one. When something starts writing the key, the check
fails until `no_writer` is removed, so the note cannot go stale.

**`ALT: an altitude or position key needs a datum`.**
Say what the number is measured from: MSL, ellipsoid (HAE), indicated (baro
corrected), pressure (29.92), or height above home or above ground, and for a
position, the horizontal datum. Where writers differ, give a mapping per writer,
as `ALT` does. Those differences are the bugs. Write
`unrecorded` only if nobody has read the writer's code yet.

**`HEAD: bbb writes it and declares no `quality` in writers.yaml`.**
A source key's writer must declare `quality` and `on_loss`, and its `datum`
where that applies. Read the writer's code and fill the cell: what it sets on
the key, and what it does when the device goes quiet. If you cannot tell, say
so in the note; do not leave it out.

**`ALT: writers.yaml `datum` for bbb is 'baro'; a datum is one of ...`.**
A cell's first word comes from its column's list above. A `quality` key must
be one the same writer writes.

**`LAT: its writers declare more than one datum (...)`.**
A key has one datum. A writer that puts a different one there needs its own
key (GALT1 moved the GPS MSL writes from `GPS_ELLIPSOID_ALT` to `TALT`), or its conversion fixed (MAVALT1 made mavlink's
`ALT` indicated). `unrecorded` and `unstated` count as different from
everything, so read the code rather than leaving them on a shared key. The keys
that disagree today are on `tests/arch/datum_baseline.yaml`. A listed key may
not gain a writer or change a datum, and when its writers agree it must come off
(`its writers now agree on one datum and it is still on the datum baseline`).

**`BARO: canfix writes a pilot setting and declares no echo in writers.yaml`.**
A device that writes a pilot setting must say how it treats the panel's value.
Read the plugin and choose the `echo` token that describes what it does today
(the table above). If it ignores the panel, write `overwrites`. The key then
stays a counted multi-writer key until the plugin is fixed.

**`VS: writers.yaml marks it kind: setting, and roadmap 9.1 names only ...`.**
Only the seven settings may carry `kind: setting`. A new setting needs Bill's
ruling, then a change to `SETTING_KEYS`, which a reviewer sees. An `echo` cell on
a key that is not a setting fails for the same reason.

**`VS: writers.yaml marks it kind: command, and roadmap 9.1(c) grants only ...`.**
Only the listed command channels may carry `kind: command`, and only their
granted writers may write them (`FPLCMD: aaa writes a command channel that
grants only pyefis`). A new channel or writer is a ruling, routed through Elon,
then a change to `COMMAND_KEYS`.

**`APCMD: a command channel whose writers are all granted, and still on the baseline`.**
Delete the entry from `tests/arch/key_writers_baseline.yaml`.

**`BARO: a pilot setting whose external writers all follow the panel, and still on the baseline`.**
Good news: every device now follows the panel. Delete the entry from
`tests/arch/key_writers_baseline.yaml`.

**`class Waypoint: defined in src/.../model.py, and concept_names.yaml allows it only in ...`.**
ARCH0 found seven shapes of a waypoint. Use one of the existing ones, or give
the new shape a name that says what it is. Adding a file to
`tests/arch/concept_names.yaml` is a one-line edit, and it is an architecture
change: under ORG-018, INTEGRATOR holds a PR that makes it for review.

**`class StagedPoint: defined in src/...; the name ends with Point, a route concept, and concept_names.yaml does not list StagedPoint`.**
The same rule, by suffix (CONCEPT1): a `StagedPoint` with a `Point`'s fields is
an eighth shape of a waypoint under another name. Use the existing shape, or
name it for what it is. Listing the name in `tests/arch/concept_names.yaml`
(`StagedPoint: [the file]`) is the same architecture change for review.

**`class PathFix: defined in src/...; its fields hold an ident and lat/lon, so it is a waypoint shape, and concept_names.yaml does not list PathFix`.**
The same rule, by fields (CONCEPT2): a class (or namedtuple, TypedDict or
`make_dataclass`) whose annotated fields include `id`, `ident`, `fix_id` or
`icao` and both `lat` and `lon` is a shape of a waypoint, whatever its name.
Use an existing shape. Listing the name in `tests/arch/concept_names.yaml` is
the same architecture change for review; a shape that is not a waypoint (a
traffic target, a sim reference fix) goes under `exempt:` instead, where its
name is not guarded.

**`class Fix: concept_names.yaml exempts it in ..., which no longer defines it as a waypoint shape`.**
Remove the file from the `exempt:` entry.

## Regenerating

```sh
python tools/check_key_writers.py --generate --pyefis ../pyEfis
```

This rewrites `writers.yaml` and both baselines from the scan. It keeps the
provider columns and the declared pyEfis writers, and adds any a pyEfis checkout
shows when one is given. It never drops a pyEfis writer; take a stale one out
by hand when ARCHG2 reports it. Use it to fill in the line for a
new key. Do not use it to make the ratchet pass: a regenerated baseline that
grew is the thing a reviewer looks for. `test_generate_reproduces_the_committed_records`
fails if the committed files are not exactly what the scan states.

The first version was generated on 2026-11-22 from fix-gateway `dev` `cf26588`
and pyEfis `dev` `ab272bf`. It reproduces ARCH0's table B exactly: 53 keys with
more than one proven live writer, with the same writers. The datums were then
read from each writer's code. The record includes what is wrong today:

- `mavlink` puts MSL in `ALT`, and puts height above home in `AGL`.
- Three of the four `GPS_ELLIPSOID_ALT` writers put MSL there (fixed by
  GALT1/TALTSRC1: they write `TALT`).

GALT1, MAVALT1 and ARCH1 to ARCH3 fix those keys. This change only records them.
