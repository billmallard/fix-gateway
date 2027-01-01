# Fuel computer FIX keys (FUELC2)

Spec: `doc/fuel_computer.md` (FUELC1), section 1, ratified by Bill on
AER-7686 (2026-12-10) and recorded in MAOS-DESIGN
`docs/AVIONICS_STACK_ROADMAP.md` section 9.1, "Fuel computer (flow
totalizer)". Backlog item FUELC2 (fix-gateway#478, AER-8023), capability
CAP-304. The keys are defined in `database/fuel.yaml`, which the default
`database.yaml` includes before `custom.yaml`.

The fuel computer integrates the fuel flow already on the bus (`FUELFe`) into
fuel used, and subtracts that from a fuel load the pilot sets. It adds to the
tank gauges (`FUELQt`, `FUELQT`) and never replaces or corrects them. All
quantities are **usable** gallons, as `FUELQt` is (FUEL1 D2). Other units and
mass are display conversions.

## Writers

FUELC2 minted the keys with `no_writer` in `src/fixgw/database/writers.yaml`,
naming the row that adds each writer. FUELC3 (fix-gateway#479) added the
`fuel` plugin (`doc/plugins/fuel.md`) as the writer of its stage 1 keys, and
FUELC6 (fix-gateway#481) as the writer of `FUELRNG` and `FUELDEST`; both
removed their keys' `no_writer`. FUELRING2 (fix-gateway#680) added
`FUELEST` with its writer. FUELC4 (pyEfis#814) did the same for
`FUELCMD`, whose writer is the panel module named in the register's `pyefis`
list. The rest still name their row:

| Row | Issue | Adds the writer of | State |
|---|---|---|---|
| FUELC3 | fix-gateway#479 | The `fuel` plugin: every stage 1 key except `FUELCMD` and `FUELREMX` | Landed |
| FUELC4 | pyEfis#814 | `FUELCMD`, from the panel's fuel-load control (`pyefis/instruments/fuel_computer`) | Landed |
| FUELC6 | fix-gateway#481 | `FUELRNG` and `FUELDEST`, the `fuel` plugin's stage 2 | Landed |
| FUELRING2 | fix-gateway#680 | `FUELEST`, the basis of `FUELRNG` and `FUELDEST` | Landed |
| FUELC8 | fix-gateway#483 | `FUELREMX`, from the `shadin` plugin | `no_writer` |

A key with no writer reads its initial value, and a key with a `tol` goes
`old` at it. A panel bound to one shows it as stale, never as a number the
gateway computed. The `fuel` plugin ships off (`FUEL: false`), so on a stock
install its keys read the same way until it is turned on.

## Stage 1

| Key | Type | Units | Range | Initial | tol (ms) | Writer | Meaning |
|---|---|---|---|---|---|---|---|
| `FUELFT` | float | gal/hr | 0.0 to 200.0 | 0.0 | 2000 | fuel plugin (FUELC3) | Total fuel flow, the sum of `FUELF1` to `FUELF<e>`. It **fails** while any engine's flow has never been written, unlike `FUELQT`'s `sum`, which leaves a missing tank out (brief section 4). |
| `FUELUSED` | float | gal | 0.0 to 999.9 | 0.0 | 2000 | fuel plugin (FUELC3) | Fuel used since the last fuel load, or, for a load applied `@START`, since the engine run began. The time integral of `FUELFT`, valid from power-up and counting from 0 until the first load. |
| `FUELREM` | float | gal | 0.0 to 999.9 | 0.0 | 2000 | fuel plugin (FUELC3) | Usable fuel remaining by flow: the fuel load minus `FUELUSED`. `fail` until a load is set. `bad` while `FUELSTAT` carries RESTORED or GAP. |
| `ENDUR` | int | s | 0 to 86400 | 0 | 2000 | fuel plugin (FUELC3) | Time to burn `FUELREM` at the current `FUELFT`: `FUELREM / FUELFT * 3600`. It inherits `FUELREM`'s flags, and is `bad` while `FUELFT` is 0. |
| `FUELDIFF` | float | gal | -999.9 to 999.9 | 0.0 | 2000 | fuel plugin (FUELC3) | `FUELREM - FUELQT`. `fail` while either input is failed or unwritten. The gateway never acts on it (brief section 5). |
| `FUELSTAT` | int | - | 0 to 7 | 0 | 2000 | fuel plugin (FUELC3) | Status bitfield: `0x01` SET (a load has been entered), `0x02` RESTORED (carried across a gateway restart and not yet confirmed), `0x04` GAP (flow was missing for longer than its `tol`, so `FUELUSED` undercounts). Cleared only by a pilot command. |
| `FUELCMD` | str | - | - | "" | 0 | panel (FUELC4) | Command, `"<seq> VERB [arg] [@START]"`. See "The command channel" below. |
| `FUELCMDACK` | int | - | 32-bit signed | 0 | 0 | fuel plugin (FUELC3) | `seq` on success, `-seq` on refusal. |
| `FUELMSG` | str | - | - | "" | 0 | fuel plugin (FUELC3) | The last refusal reason or note, 32 characters at most. |
| `FUELREMX` | float | gal | 0.0 to 999.9 | 0.0 | 2000 | external fuel computer (FUELC8) | Usable fuel remaining reported by an **external** fuel computer, such as a Shadin FC-10's `ZR`. One writer, that computer's source plugin (`shadin`). The `fuel` plugin does not read it. |

## Stage 2

Ratified with stage 1 and built after it (brief section 6). FUELRING2
(pyEfis `docs/fuel_range_rings.md` sections 1.4 and 7, ratified by Bill
2026-12-24) changed what `FUELRNG` and `FUELDEST` charge each mile: the fuel
per nm of the basis `FUELEST` names, not this instant's `FUELFT / GS`, which
read up to 29 gal low in a climb (brief section 6).

| Key | Type | Units | Range | Initial | tol (ms) | Writer | Meaning |
|---|---|---|---|---|---|---|---|
| `FUELEST` | int | - | 0 to 15 | 8 | 2000 | fuel plugin (FUELRING2) | Basis bitfield, exactly one bit set: `0x01` SETTLED (from the last 2 min of settled flight), `0x02` HELD (a settled basis, held while not settled), `0x04` PLANNED (the configured cruise numbers, before the first settle), `0x08` NO BASIS. |
| `FUELRNG` | float | nM | 0.0 to 9999.9 | 0.0 | 2000 | fuel plugin (FUELC6) | Range: `FUELREM` over the basis's fuel per nm. `fail` with NO BASIS. It inherits the flags of `FUELREM` and `FUELFT`, and on a PLANNED basis those of `GS` and `TAS`. |
| `FUELDEST` | float | gal | -999.9 to 999.9 | 0.0 | 2000 | fuel plugin (FUELC6) | Fuel remaining at the destination: `FUELREM - FPLDESTDIS *` the basis's fuel per nm. `fail` with no active plan, in `VECTORS` and with NO BASIS. It inherits the flags of every input. |

## FUELMM4: the disagreement with the tanks, for CAS

Not part of the ratified block, and not bound by its frozen decision (e):
FUELMM4's own (fix-gateway#586). Two bools for CAS, off until the installer
sets `disagree_gal` and `disagree_s` in `connections/fuel.yaml`
(`doc/plugins/fuel.md`). The fuel plugin acts on neither: it never refuses a
load and never moves `FUELREM` (frozen decision (c)).

| Key | Type | Units | Range | Initial | tol (ms) | Writer | Meaning |
|---|---|---|---|---|---|---|---|
| `FUELDISAG` | bool | - | - | False | 2000 | fuel plugin (FUELMM4) | `FUELDIFF`, either way, beyond `disagree_gal` for `disagree_s`; false again once within it as long. It carries `FUELDIFF`'s flags (false while they are set), and **fails** while the alert is off. CAS `FUEL DISAGREE`, a caution. |
| `FUELLOADHI` | bool | - | - | False | 0 | fuel plugin (FUELMM4) | A load just set reads above the tanks: `FUELDIFF > disagree_gal` right after the ack, both inputs valid. True for 1 s, an event; CAS latches `FUEL LOAD > TANKS`, an advisory, until acknowledged. |

## FUELMM7: no fuel load once the engine runs, for CAS

FUELMM7's own (fix-gateway#589). One bool for CAS. The engine run is the
fuel computer's own, from `TACHe` (`doc/fuel_computer.md` section 2), so the
fuel plugin, not CAS, says when one has begun. The other FUELMM7 line, a
restored load not yet confirmed, reads `FUELSTAT` directly (CAS `FUELSTAT & 3
== 3`) and needs no key.

| Key | Type | Units | Range | Initial | tol (ms) | Writer | Meaning |
|---|---|---|---|---|---|---|---|
| `FUELNOLOAD` | bool | - | - | False | 2000 | fuel plugin (FUELMM7) | No load set (`FUELSTAT` SET clear) and an engine run has been in progress since the gateway started. False again on a load; a run that ends does not clear it. Never true with no fresh tach reading. CAS `FUEL LOAD NOT SET`, an advisory. |

`FPLDESTDIS` and `FPLDESTETE`, the flight plan engine's distance and time to
the destination, are in the same ratified block. FUELC5 (fix-gateway#480) put them in
`database/flightplan.yaml` with the engine code that writes them; their row is
in `doc/flightplan_keys.md`.

## Choices this row made

The ratified block gives each key's type, units and meaning, and the range
and `tol` of some. This row chose the rest. The `fuel` plugin's build row can
revisit any of them:

- **`tol` 2000 ms** on every plugin output. The plugin writes `FUELUSED`,
  `FUELREM` and `FUELSTAT` on its own 1 s tick even when nothing changed
  (brief section 2, "Redundant nodes"), so a 2 s `tol`, as on the engine
  keys, turns them `old` when the plugin stops. `FUELCMD`, `FUELCMDACK` and
  `FUELMSG` are events and carry 0, as `FPLCMD`, `FPLCMDACK` and `FPLMSG` do.
- **`FUELSTAT` 0 to 7**: the three bits the block defines.
- **`FUELEST` 0 to 15, initial 8** (FUELRING2): the four bits, and NO BASIS
  until the plugin first writes it.
- **`FUELCMDACK`** carries `FPLCMDACK`'s 32-bit range.
- **`FUELRNG` 0.0 to 9999.9 nM**, the range of `FPLREMDIS`.
- **`FUELDEST` -999.9 to 999.9 gal**, signed as the block says, with
  `FUELDIFF`'s range.
- **No `aux`.** No alert, threshold, reserve figure or colour belongs to the
  block (frozen decision (e)), so no key carries the `lowWarn` or `lowAlarm`
  `FUELQT` has. They are FUELC-ALRT's.

## The command channel

`FUELCMD` takes `"<seq> VERB [arg] [@START]"`, the `FPLCMD` grammar, and the
`fuel` plugin answers on `FUELCMDACK` with `seq` or `-seq`. The verbs are
`FULL`, `TABS`, `SET <gal>`, `ADD <gal>`, `TANKS` and `SAME`. `@START`, on
`FULL`, `TABS` and `SET` only, applies the load as of the start of the engine
run. Each verb's effect and refusals are in brief section 3. Unlike the
`FPLCMD` parser, the `fuel` plugin refuses any token a verb does not consume
(`FUELMSG` `PARSE`).

**The grant.** `FUELCMD` is a command channel (roadmap 9.1(c)): `kind:
command` on its register row, and `"FUELCMD": (PANEL,)` in `COMMAND_KEYS`
(`tools/check_key_writers.py`). The panel, every pyEfis module together, is
its one writer, and `seq` arbitrates a second panel head. The grant is closed,
as for `FPLCMD`: another writer, such as a Tessera fuel page, needs its own
ruling and then a change to `COMMAND_KEYS`.

**The reader cell.** The `fuel` plugin's `readers: {fuel: requires}` cell on
`FUELCMD`, with its `on_invalid`, landed with FUELC3, the plugin that reads
it. The writer check fails a reader the scan finds no read from, so the cell
could not precede the plugin's code, any more than a writer could.

## Frozen decisions

From the ratified block, unchanged:

- (a) Every key here has exactly one writer: the `fuel` plugin, except
  `FUELCMD` (the panel) and `FUELREMX` (the external fuel computer's source
  plugin). The display reads them and never re-derives them.
- (b) Quantities are usable gallons.
- (c) The integrator never writes a tank key, and nothing in the gateway
  moves `FUELREM` toward the tank sensors. Only a pilot command (`TANKS`)
  does. A load can be applied as of the start of the engine run (`@START`),
  and `FUELUSED` then counts the whole run's burn.
- (d) An external fuel computer publishes on `FUELREMX`, never on `FUELREM`
  and, after FUELC8, never again on `FUELQT`.
- (e) No alert, threshold, reserve figure or colour belongs to these keys.
