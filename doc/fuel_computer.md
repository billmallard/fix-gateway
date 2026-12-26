# Fuel computer: fuel used, remaining and endurance from the flow on the bus (design brief)

Status: **RATIFIED** 2026-12-10. Backlog item FUELC1 (fix-gateway#431, board
AER-7675), capability CAP-304. Written 2026-12-09. This document contains no
code, adds no key to `database/*.yaml`, and chooses no alert, threshold or
colour. Architecture passed it (AER-7685 to AER-7721), and Bill ratified D1
to D4 on AER-7686: D1, D3 and D4 as written, and D2 as revised for the load
applied as of engine start (card `confirmation:fuelc1:ratify:2`, accepted
2026-12-10). The section 1 block still has to land in roadmap section 9.1
before FUELC2 mints a key.

Revised 2026-12-09 (AER-7686) for Architecture's verdicts on AER-7685
(`Architecture: changes`, five items). An external fuel computer now writes a
key of its own, `FUELREMX`, so `FUELREM` keeps one writer (sections 1 and 10).
FUELC8 gains a release order. Section 2 now says how every redundant node
receives the fuel load. The FUELC2 and FUELC3 `Architecture:` lines name the
command grant and the shared state-file helper. A second pass (fix-gateway
#449) replaced section 2's command replay with a relay of the leader's
state, because netfix coalesces. It also had FUELC2 mint each row with
`no_writer` until the row that adds its writer, and split the Shadin readout
into its own row (FUELC9). A third pass dropped the relay cells from the
register, because forwarding between nodes is install config, and added the
leader's 1 s tick.

Revised 2026-12-10 (AER-7686) for Bill's ruling on D2: D1, D3 and D4 stand,
and D2 changes. Modelled on the JPI EDM-830, a fuel load forgotten at start
can now be applied in flight **as of engine start**, so the burn since
start is kept rather than discarded (the `@START` modifier, section 3). The
plugin tracks the engine run from fresh `TACHe` readings only (section 2).
`ADD` no longer resets `FUELUSED`, and its bound is on what is in the
tanks. `FUELCMD` refuses any token a verb does not consume.

Amended 2026-12-25 by FUELRING2 (fix-gateway#680, AER-8913), on Bill's
ruling of 2026-12-24 (FUELRING1 D1 and D2, pyEfis `docs/fuel_range_rings.md`
sections 1.4 and 7). `FUELRNG` and `FUELDEST` no longer charge the miles at
this instant's `FUELFT / GS`. They use the fuel per nm of a basis taken from
the last settled stretch of flight and held through climbs, descents and
turns. Before the first settle the basis comes from the configured cruise
numbers, and without them there is no figure. The new key `FUELEST` names
the basis in use. Sections 1 and 6 carry the change. The rest of the brief
is as ratified.

Sources read on 2026-12-09: fix-gateway `dev` 282266f, makerplane-data
`docs/fuel_provider_model.md` (FUEL1, accepted 2026-11-09), MAOS-DESIGN
`docs/AVIONICS_STACK_ROADMAP.md` section 9, canfix-spec (fork) `master`
1df7a8e, and the FAA corpus in maos-workspace `reference/faa_text/`.

## What the pilot gets

Here is a two-hour leg with 48 usable gallons. The engine burns about 9.5 gal/hr. Before
engine start the pilot presses FULL. One hour out, the panel reads:

| Readout | Value | Key |
|---|---|---|
| Fuel used | 9.6 gal | `FUELUSED` |
| Fuel remaining (by flow) | 38.4 gal | `FUELREM` |
| Endurance at this flow | 4 h 02 min | `ENDUR` |
| Remaining minus tank gauges | -1.1 gal | `FUELDIFF` |
| Range at the basis's fuel per nm (stage 2, FUELRING2) | 517 nm | `FUELRNG` |
| Fuel at destination (stage 2) | 28.9 gal | `FUELDEST` |

The tank gauges (`FUELQn`, `FUELQT`) stay on the panel exactly as they are
today. The computer adds to them. It never replaces them and it never
corrects them.

A standalone JPI FS-450 shows the same set of numbers. It costs $549 with
its transducer (Aircraft Spruce 10-00134, read 2026-12-07). Our builder has
already installed the transducer for the EMS, so here the feature is
software only.

## What exists today

| Piece | Where | State |
|---|---|---|
| Fuel flow per engine | `FUELFe`, gal/hr, `database/engine.yaml:73`; `e: 1` in `variables.yaml:4` | Written by `canfix` (`canfix/map.yaml:78-79`, ids 0x21A/0x21B), `shadin`, `megasquirt`, and the `demo` and `fgfs` sims. |
| Tank quantity | `FUELQt`, gal, `database/misc.yaml:49`; `t: 3` | Reads usable fuel. `FUELQn.Max` = capacity - unusable (FUEL1 D2). A source that reports tank contents (the `xplane` and `fgfs` sims) takes the profile's unusable fuel off first, with `tank_unusable` (FUELT2, `src/fixgw/fuel_tanks.py`). `FUELQn.redDepth` is the depth in gal of the 14 CFR 25.1553 red band below `Min`. The configurator writes it into `aircraft.ini` as the tank's unusable fuel only when unusable exceeds max(1 gal, 5 % of capacity); otherwise it is absent, meaning no band. No live writer. The regulation runs the band to the lowest reading obtainable in level flight, which no profile holds; unusable is its upper bound, so the band never draws short. |
| Tank total | `FUELQT`, `misc.yaml:61` | A compute `sum` over `FUELQt` (`connections/compute.yaml`), which is a sum across tanks and does not integrate over time (`plugins/compute.py:288`). |
| A second `FUELQT` writer | `plugins/shadin/__init__.py:85-91` | The Shadin plugin writes an FC-10 fuel computer's integrated "fuel remaining" (`ZR`) into `FUELQT`. That is a different quantity from the tank-sensor sum. It is carried as a baseline exception: `tests/arch/key_writers_baseline.yaml:33`, `FUELQT: [compute, shadin]`. |
| Time integration of flow | nowhere | No function in `compute.py` integrates over time. No key holds fuel used, remaining by flow, endurance, range or % power (CAP-304, `makerplane/briefs/capability_unknowns_2026q3.md`). |
| CAN-FIX | `canfix.json` (fork) | It has Fuel Flow (538, count 2) and Fuel Quantity (550, count 4), and no parameter for fuel used or remaining. The keys proposed here live only in the gateway. |
| Persistence precedents | `plugins/flightplan/__init__.py:130,589-648`; `plugins/state_persist/__init__.py` | Each writes its own JSON file atomically (a temp file, then `os.replace`) and restores it at boot. |
| Command-channel precedent | `FPLCMD` / `FPLCMDACK`, `database/flightplan.yaml:422-433`; `doc/flightplan_keys.md`, "Command channel" | `"<seq> VERB [arg]"`, acknowledged with `seq` on success or `-seq` on refusal. |

## 1. Proposed keys (a roadmap section 9.1 block)

The block below is written to be pasted into MAOS-DESIGN
`docs/AVIONICS_STACK_ROADMAP.md` section 9.1 once it is ratified. No key in it
exists yet, and this item mints none of them.

---

**Fuel computer (flow totalizer)**: *proposed* 2026-12-09 (FUELC1, AER-7675,
fix-gateway `doc/fuel_computer.md`; CAP-304). It integrates the fuel flow
already on the bus into fuel used, and subtracts that from a fuel load the
pilot sets. All of its outputs come from one fix-gateway plugin, `fuel`. The
tank-sensor keys (`FUELQn`, `FUELQT`) are unchanged. All quantities are
**usable** gallons, the FUEL1 D2 convention.

| Key | Meaning | Writer / derivation |
|---|---|---|
| `FUELFT` | Total fuel flow, `float`, gal/hr, `0.0-200.0`, `tol` 2000 | `fuel` plugin: the sum of `FUELF1..FUELF<e>`. It **fails** while any engine's flow has never been written. That is unlike `FUELQT`'s `sum` (section 4). |
| `FUELUSED` | Fuel used since the last fuel load, or, for a load applied `@START`, since the engine run began (section 3), `float`, gal, `0.0-999.9` | `fuel` plugin: the time integral of `FUELFT`. Valid from power-up, counting from 0 until the first load. |
| `FUELREM` | Usable fuel remaining by flow, `float`, gal, `0.0-999.9` | `fuel` plugin: the fuel load minus `FUELUSED`. `fail` until a load is set. `bad` while the status (below) carries RESTORED or GAP. |
| `ENDUR` | Time to burn `FUELREM` at the current `FUELFT`, `int`, s, `0-86400` | `fuel` plugin: `FUELREM / FUELFT * 3600`. It inherits `FUELREM`'s flags, and is `bad` while `FUELFT` is 0. |
| `FUELDIFF` | `FUELREM - FUELQT`, `float`, gal, signed, `-999.9-999.9` | `fuel` plugin. `fail` while either input is failed or unwritten. Never acted on by the gateway (section 5). |
| `FUELSTAT` | Status bitfield, `int`: `0x01` SET (a load has been entered), `0x02` RESTORED (carried across a gateway restart and not yet confirmed), `0x04` GAP (flow was missing for longer than its `tol`, so `FUELUSED` undercounts) | `fuel` plugin. It is cleared only by a pilot command (section 3). |
| `FUELCMD` | Command, `str`, `"<seq> VERB [arg] [@START]"`, `tol` 0 | The panel (pyEfis, which counts as one writer). The verbs and the `@START` modifier are in section 3. If a second head ever writes it, `seq` arbitrates it as a class (c) channel, like `FPLCMD`. |
| `FUELCMDACK` | `int`, `seq` on success, `-seq` on refusal | `fuel` plugin |
| `FUELMSG` | Last refusal reason or note, `str`, 32 characters at most | `fuel` plugin |
| `FUELREMX` | Usable fuel remaining reported by an **external** fuel computer, such as a Shadin FC-10's `ZR`, `float`, gal, `0.0-999.9` | That computer's source plugin (`shadin`), one writer. The `fuel` plugin does not read it. |

Stage 2 (section 6). These keys are ratified with this block and built after
it:

| Key | Meaning | Writer / derivation |
|---|---|---|
| `FPLDESTDIS` / `FPLDESTETE` | Distance (nm, `float`) and time (s, `int`) along the plan to the **destination**, which is the last slot before a missed-approach segment, or the last slot when there is none | The flight plan engine. Same flags as `FPLREMDIS` / `FPLREMETE`, including `bad` below 30 kt GS. |
| `FUELRNG` | Range, `float`, nm | `fuel` plugin: `FUELREM` over the fuel per nm of the basis `FUELEST` names (FUELRING2; ratified as `ENDUR / 3600 * GS`). `fail` with NO BASIS. It inherits the flags of `FUELREM` and `FUELFT`, and of `GS` and `TAS` on a PLANNED basis. |
| `FUELDEST` | Fuel remaining at the destination, `float`, gal, signed | `fuel` plugin: `FUELREM - FPLDESTDIS *` the basis's fuel per nm (FUELRING2; ratified as `FUELREM - FUELFT * FPLDESTETE / 3600`). `fail` with no active plan and with NO BASIS. It inherits the flags of every input. |
| `FUELEST` | The basis of `FUELRNG` and `FUELDEST`, `int` bitfield, exactly one bit set: `0x01` SETTLED, `0x02` HELD, `0x04` PLANNED, `0x08` NO BASIS | `fuel` plugin, 1 s, `tol` 2000 (FUELRING2). |

**Proposed frozen decisions:** (a) Every key in this block has exactly one
writer. That writer is the `fuel` plugin, except for `FUELCMD` (the panel)
and `FUELREMX` (the external fuel computer's source plugin). The display
reads them and never re-derives them (section 9, governing rule). (b) Quantities are usable gallons, in line with
`FUELQn` (FUEL1 D2). Other units and mass are display conversions. (c) The
integrator never writes a tank key, and nothing in the gateway changes
`FUELREM` from the tank sensors. Only a pilot command can do that (`TANKS`).
A load can be applied as of the start of the engine run (`@START`), and
then `FUELUSED` counts the whole run's burn.
(d) An external fuel computer, such as a Shadin FC-10, publishes its
integrated remaining on `FUELREMX`, never on `FUELREM` and never again on
`FUELQT`. `FUELREM` stays the `fuel` plugin's alone. If an installation ever
needs one remaining figure chosen from both, a `select` joins them under
9.1 "Writers by class" (a). That `select` is its own block, not this one. (e) No alert, threshold, reserve figure or colour belongs to
this block.

---

**Recommendation:** ratify the keys as named. **Reason:** each one is a fact
the panel would otherwise have to compute itself: endurance, the
disagreement with the tanks, fuel at the destination. The governing rule puts
each of those on the bus with one writer. A status bitfield rather than
several booleans keeps RESTORED and GAP together, because they can both be
true at once.

## 2. Where the integrator lives, and how it survives a restart

**Recommendation: its own plugin, `fixgw.plugins.fuel`, rather than a
`compute` function.** Reasons:

- **A compute function holds no state between callbacks and has no clock.**
  An integrator needs an accumulator, a time base, and a way to notice that
  the flow has *stopped arriving*. Without a tick of its own, a source that
  goes quiet leaves its last value standing. The next write would then be
  integrated across the whole silence.
- **It needs a persisted state file, a command channel and an ack**, as the
  flight plan engine does. The flight plan plugin is the precedent: it owns
  `flightplan_state.json`, writes it atomically and restores it itself
  (`plugins/flightplan/__init__.py:589-648`).
- **`state_persist` does not fit.** It restores values with a plain
  `db_write` two seconds after boot (`state_persist/__init__.py:105-118`).
  By then the integrator would already be counting from 0. The restore
  would also lose the "carried, not yet confirmed" state that the pilot
  needs to see.

**Integration.** The plugin samples `FUELFT` on its own monotonic clock,
trapezoid by trapezoid. A step is integrated only when both of its ends are
fresh, meaning not `old`, `bad` or `fail`, and the time between them is
within the flow key's `tol` (2000 ms). Any longer gap is **not bridged**:
the plugin sets `FUELSTAT` GAP and logs the gap's length. A bridged gap
would be an invented burn.

**The engine run.** Beside `FUELUSED`, the plugin keeps a second
accumulator, the run burn `R`, with the same gap rule, and a flag, the run
gap, set by any gap since `R` last reset. A run begins when any engine's
`TACHe` (`src/fixgw/config/database/engine.yaml:176`) rises above `start_rpm` while
every engine is stopped. It ends when every engine has read below
`start_rpm` for 10 s. `R` and the run gap reset to 0 when a run ends, so `R`
holds everything burned since the previous run ended: priming, any failed
start, the start and the run. `start_rpm` is a config value (default 500),
not a safety threshold: it only has to sit between cranking and idle.

- **Why the tach, not the flow, marks the run.** Flow appears during
  priming and boost-pump checks with the engine stopped, so it would start
  a run that never happened. Worse, a transducer reads 0 below its minimum
  flow, which some installs reach at idle in a descent. A flow-based run
  would end there in flight and reset `R`, and a later `@START` load would
  then read high, the unsafe direction. The tach reads 0 in flight only if
  the engine has stopped.
- **Why `R` counts from the previous stop, not the start instant.** Fuel
  burned in priming and in a failed start left the tanks. Where the
  transducer sees it, anchoring at the moment of start would leave it out
  and read high.
- **A twin.** A run begins at the first engine's start and ends when the
  last engine stops. Shutting one engine down in flight does not end it,
  and restarting that engine does not begin a new one. "As of engine start"
  on a twin therefore means the first start of the run, and `R` holds both
  engines' burn.
- **Only fresh tach readings count.** `TACHe` reads 0 with `old` or `fail`
  set when it has never been written or has failed (`initial: 0`, `tol`
  2000, `src/fixgw/config/database/engine.yaml:176-183`). An engine counts as stopped
  only on a fresh reading below `start_rpm`, meaning not `old`, `bad` or
  `fail`, which is the integrator's rule for the flow. A non-fresh `TACHe`
  neither begins nor ends a run, and the run state holds. So a tach failing
  in flight cannot end the run and reset `R`. A tach that stays failed
  across a shutdown holds the run open, so `R` spans flights and a later
  `@START` reads low or is refused (`BURN > LOAD`). That is the safe
  direction.
- **No tach, or the run undecided.** `@START` is refused while the run state
  is undecided: on an install where `TACHe` is never written, before the
  first fresh `TACHe` after boot, and while any configured engine's `TACHe`
  is not fresh when the command arrives. `FUELMSG` says which. The run is
  never inferred from the flow.

**Persistence.** The state is `{used, load, status, run_burn, run_gap,
running, wall_time, last_flow}`
in `{CONFIG}/fuel_state.json`. It is written atomically every 10 s while
`FUELFT > 0`, on every accepted command, and at shutdown. A power cut
therefore loses at most 10 s of burn: 0.03 gal at 10 gal/hr. The figure of
10 s is a write-rate choice, not a safety threshold, and the build row can
tune it.

**On restore**, the plugin publishes the stored `FUELUSED` and `FUELREM`,
and sets `FUELSTAT` RESTORED, so `FUELREM` goes `bad` until the pilot
confirms it. The pilot confirms with `SAME`, or by entering a new load. If
the first flow sample after boot shows the engine running, the plugin also
sets GAP, because fuel burned while the gateway was down is unknown.
The first fresh `TACHe` reading after boot decides the run. If an engine is
running, `R` is restored and the run gap is set, for the same reason. If
every engine is stopped, the previous run has ended, so `R` and the run gap
reset to 0.

**It does not estimate the outage burn from the wall clock.** A Pi without a
battery-backed RTC has no reliable clock across a power cut. That is exactly
the case in which an estimate would matter, and it would be wrong in an
unknown direction. The gateway cannot tell a restart in flight from the next
morning's power-up, so it always asks. One press after an in-flight restart
is the price of never carrying yesterday's number forward unseen.

**Redundant nodes.** Every node integrates. Only the quorum leader
publishes, with the same `require_leader` semantics as `compute`. The flow
and the tach arrive over CAN, so every node's accumulators saw the same
burn, and a handover is safe for `FUELUSED` and `R`. A node that booted
mid-run has its run gap set, and keeps it after it becomes leader.

**The load is different.** `FUELCMD` is a gateway-only key. It reaches
another node only by netfix, and the quorum plugin shares nothing but
`QVOTEn` (`plugins/quorum/__init__.py:14-17`). netfix also coalesces: it
queues a changed key once and sends the value current at send time, every
0.2 s (`plugins/netfix/__init__.py:546-566`). A follower therefore sees the
latest `FUELCMD`, not every one, and replaying commands on each node cannot
keep the loads equal. So followers do not replay commands. They copy the
leader's state:

- **Only the leader acts on `FUELCMD`,** and only it writes `FUELCMDACK`
  and `FUELMSG`. A panel connected to a follower reaches the leader through
  netfix. A command lost to coalescing gets no ack, and the panel shows that
  through its ack match (FUELC4).
- **The leader's state is relayed, not re-derived.** Node-to-node
  forwarding is install config, the netfix `outputs` list. FUELC3 ships those
  lines in its install documentation: `FUELUSED`, `FUELREM` and `FUELSTAT`,
  plus `FUELCMD` and `FUELCMDACK` for a panel on a follower. The register
  needs nothing, because a follower's copy relays the leader's one writer.
  The leader writes these three keys on its own 1 s tick, not only when they
  change, so a stopped engine does not age the copy. Each follower keeps the
  last relayed values, when each arrived, and its own accumulator reading at
  that moment. The copy's age is that of the oldest of the three arrivals,
  because netfix sends each key on its own.
- **On becoming leader**, a node resumes from that state. Its load is the
  relayed `FUELREM` plus the relayed `FUELUSED`. Its `FUELUSED` is the
  relayed value plus its own burn since the values arrived. Its `FUELSTAT`
  is the relayed one.
- **It resumes as RESTORED instead, so `FUELREM` reads `bad`,** in any of
  these cases. First, it has received no relayed state since its own boot.
  Second, the relayed state is more than 2 s older than the last `QVOTEn`
  it had from the old leader, so the state link was down while the leader
  was still alive. Third, the last relayed `FUELSTAT` carried RESTORED.
  netfix does not forward a flagged value (`netfix/__init__.py:559-563`), so
  a `bad` `FUELREM` never reaches a follower, and its copy may be older than
  the leader's. `FUELMSG` says which case applied. The same commands clear
  it as after a restart: `SAME`, or a new absolute load (`FULL`, `TABS`,
  `SET`, `TANKS`). `ADD` is refused while RESTORED is set (section 3),
  because it would build on the load in doubt.

The FUELC3 handover tests, with forwarding on: two commands sent to the
leader inside one forwarding cycle, then a handover, and the new leader
publishes the second command's load. The relay cut, a command sent, then a
handover, and the new leader publishes `bad` with RESTORED.

## 3. Setting the starting quantity

**Recommendation: the pilot sets it. The tank sensors are a command the
pilot can choose, never a default.** FAA-H-8083-25C, p. 7-26 (PDF p. 186):
"Do not depend solely on the accuracy of the fuel quantity gauges. Always
visually check the fuel level in each tank during the preflight inspection."
Of all the readings involved, the pilot's dipstick or the fuel receipt is the
most reliable at engine start.

The verbs, on `FUELCMD`:

| Verb | Sets the load to | Refused when |
|---|---|---|
| `FULL` | The sum of `FUELQn.Max`, n = 1..t (usable capacity, FUEL1 D2) | Any tank's `Max` aux is unset |
| `TABS` | The `tabs_gal` value in the plugin's config | `tabs_gal` is not configured |
| `SET <gal>` | `<gal>` | `<gal>` is below 0 or above `FULL` |
| `ADD <gal>` | The current load + `<gal>` (a partial fill), with `FUELUSED` unchanged | No load is set, RESTORED is set, `@START` is given, or `FUELREM` + `<gal>` is above `FULL` (the bound is on what is in the tanks, not on the load) |
| `TANKS` | `FUELQT` now | `FUELQT` is old, bad, failed or unwritten, or `@START` is given |
| `SAME` | Unchanged. It clears RESTORED (and GAP) | No load is set |

`FULL`, `TABS`, `SET` and `TANKS` start a new fuel load. Each sets SET,
clears RESTORED and GAP, and resets `FUELUSED` to 0. Before the reset, the
outgoing `FUELUSED` is written to the calibration log (section 4). `ADD`
tops up the current load. It changes neither `FUELUSED` nor the status bits,
so no burn is discarded, and it is right whenever it is pressed.

**Applying a load as of engine start (`@START`).** The pilot forgot to
press FULL after refuelling and notices an hour out. A plain `FULL` now
would reset `FUELUSED` to 0, discard that hour's burn, and read high. A
`FULL @START` applies the load as it stood when the engine run began
(section 2):

- `FUELUSED` becomes `R`, the burn since the run began, and keeps counting.
  `FUELREM` becomes the load minus `R`.
- `@START` is a modifier on `FULL`, `TABS` and `SET <gal>`, the three verbs
  that state an absolute load, as in `"14 FULL @START"`. A modifier rather
  than three new verbs, because the load source and its refusal rules are
  the same, and only the time it applies from changes. It is refused on
  `TANKS`, because the sensors read now, and on `ADD`, which needs no time.
- It is refused with no tach or an undecided run (section 2), or when `R` is larger than the
  load (`FUELMSG` `BURN > LOAD`).
- It sets SET and clears RESTORED, like any new load. **GAP becomes the run
  gap.** A gap since the run began is still burn missing from `R`, so the
  load does not hide it. A gap from before the run is cleared, as with a
  plain load.
- The calibration log records `FUELUSED - R`, the burn up to the start of
  the run, because the fill came before it. If that is negative (an earlier
  load fell inside this run), the entry is marked unusable for calibration.
- Pressed with every engine stopped, `R` holds only the burn since the last
  run ended, so `@START` and a plain load agree to within the priming.

**Parsing.** `FUELCMD` is refused, with `FUELMSG` `PARSE`, on any token the
verb does not consume, and on a modifier the verb does not take. So
`"14 FULL 30"` and `"14 SAME @START"` are refused, never applied without
the extra token. The `FPLCMD` parser is not the template here. It keeps the
first three tokens and drops the rest (`src/fixgw/plugins/flightplan/engine.py:1326-1336`),
and copied, it would turn `"14 SET 30 @START"` into a plain `SET 30` with a
positive ack, which reads high. The same rule keeps a future modifier safe:
a gateway that does not know it refuses the command.

What the panel offers is FUELC4's design, and Bill's call. I recommend
that while an engine runs, the load control offers the `@START` form by
default. In flight, a plain absolute load is almost always the forgotten
reset, and pressed then it reads high.

**Tabs, and why it is not in the tank model.** FUEL1's profile carries
capacity and unusable fuel per tank, and no tab level. This brief does not
reopen that model. `tabs_gal` is a single number in the plugin's config. A
per-tank tab field in the profile is a candidate for a FUEL1 follow-on, if
builders ask for one.

**Before a load is set**, `FUELREM`, `ENDUR`, `FUELDIFF`, `FUELRNG` and
`FUELDEST` are `fail`. pyEfis already draws `fail` as its failed-sensor
state, with `xxx` as the value text, and FUEL1 D3 took that look for an
unbound tank gauge. This brief chooses no new look. `FUELUSED` is valid from
power-up, because "used since the gateway started" is true without a load.
How the panel prompts for a load at start-up is the pyEfis row's design, and
how it looks is Bill's call.

## 4. Several engines, and transducer calibration

**Summing.** `FUELFT` is the sum of `FUELF1..FUELF<e>`, computed inside the
`fuel` plugin, and it fails while any engine's flow has never been written.
**The stock `sum` is the wrong tool here.** It leaves out an input that was
never written (`compute.py:288-299`). That is right for `FUELQT`, where a
missing tank makes the total read *low*. For flow, a twin whose engine-2
transducer is unmapped would integrate half the burn and read `FUELREM`
*high*, which is the unsafe direction. A written engine's `old`, `bad` and
`fail` flags pass to `FUELFT`, as `sum`'s do. An engine shut down in flight
reads 0 gal/hr and is summed as 0.

Integrating the total once, rather than each engine separately, gives the
same fuel used with one gap rule. **Fuel used per engine is a named
follow-on** (FUELC-ENG, below). It only becomes useful once the tank-to-engine
feed graph reaches the device, and FUEL1 section 4 keeps that graph
undelivered until something reads it.

**K-factor and calibration. Recommendation: correct the flow at its source,
never in the integrator.** The K-factor (pulses per gallon) is applied where
the pulses are counted, in the EMS or the CAN node. `FUELFe` reaches the
gateway already in gal/hr. A correction applied only in the integrator would
make the fuel-flow gauge and fuel used disagree with each other, and the
pilot would have no way to tell which one is right. Once the flow is
corrected at its source, the gauge, fuel used and endurance all move
together.

What the gateway contributes is the measurement. At every fuel load the
plugin appends `{time, FUELUSED, the new load, verb}` to
`{CONFIG}/fuel_log.jsonl`. After a fill to a known level, the pilot or
builder compares the gallons pumped with `FUELUSED` since the last fill to
that same level. The ratio is the K-factor correction to enter in the EMS or
node. The calibration row (FUELC7) adds a report of that ratio over the last
N fills, and the procedure in the docs. Where a source cannot be calibrated
(a sealed EMS), a per-source `flow_scale` belongs in *that source plugin's*
config, which keeps the flow key and its gauge consistent. A return-line
injection system that needs two transducers is the source's affair too: the
gateway sees the net flow.

## 5. When the integrated remaining disagrees with the tanks

**Recommendation: publish the difference, act on it never, and leave the
question of when it matters to the instrument-verification process.**

- `FUELDIFF = FUELREM - FUELQT` is a key, so no display has to compute it.
- **The gateway never moves `FUELREM` toward the tanks** (frozen decision
  (c)). The only path from the sensors into the integrator is the pilot's
  `TANKS` command, which the pilot chooses and sees.
- **Why neither number is treated as the truth:** the integrator drifts with
  K-factor error and misses whatever burned during a GAP. Tank senders read
  differently in pitch, in turbulence and during transfers, and many
  aircraft placard them for level flight only (FAA-H-8083-25C, Figure 7-31,
  p. 7-26). The AFH also warns that "fuel gauges can be inaccurate"
  (FAA-H-8083-3C, PDF p. 200). Both disagree with the truth in normal
  operation, so a silent correction would hide one error inside the other.
- **The tank gauges stay required.** 14 CFR 91.205(b)(9) requires a "Fuel
  gauge indicating the quantity of fuel in each tank" (2025 edition, vol. 2,
  PDF p. 739). The fuel computer is supplemental. No row removes or replaces
  a `FUELQn` gauge.

How large a `FUELDIFF` deserves the pilot's attention, and whether and how
it is annunciated, are alert and threshold questions. They go to the named
follow-on FUELC-ALRT.

FUELMM4 (fix-gateway#586) adds the annunciation without choosing the
threshold: CAS `FUEL DISAGREE` and `FUEL LOAD > TANKS`, off until the
installer sets the magnitude and time (`doc/plugins/fuel.md`, "The
disagreement with the tanks"). How far a sender can be trusted in flight
is still FUELC-ALRT's question.

## 6. Range and fuel at destination (stage 2)

**Recommendation: build it after the integrator, and on a new
flight-plan-engine key rather than on `FPLREMETE`.**

- **`FPLREMETE` runs to the end of the plan, missed approach included.** The
  engine sums every slot from the active leg to `self.count`
  (`plugins/flightplan/engine.py:2422-2428`), and a loaded approach brings
  its missed-approach segment with it (segment kind 5,
  `database/flightplan.yaml:323`). Fuel at the destination computed from
  `FPLREMETE` would therefore charge the missed approach to every arrival.
  Trimming that inside the fuel plugin would be a second copy of the engine's
  segment logic, which the governing rule forbids. The engine should publish
  `FPLDESTDIS` / `FPLDESTETE` itself (FUELC5).
- **Amended by FUELRING2: the projections use a settled basis, not this
  instant's flow and groundspeed.** As first built, `FUELDEST` charged a
  climb's fuel per mile to every mile left. It read 9.8 gal low on a 72 nm
  X-Plane leg that burned 7.5 gal, and in a model 150 nm trip 29 gal low one
  minute after takeoff. It also read high in the descent, the unsafe
  direction. The basis is the mean flow over the mean groundspeed of the
  last 2 minutes of settled flight: level, steady flow, steady track. It is
  held through climbs, descents and turns. Before the first settle it is the
  configured cruise flow over the cruise TAS plus this instant's wind
  component. With no cruise numbers there is no figure (`FUELEST` NO
  BASIS). The rules and their tuning values are in `doc/plugins/fuel.md`,
  "The basis of the projections".
- **`FUELRNG` uses `GS`**, so it is the range at the current wind and flow.
  (As ratified. Since FUELRING2 it uses the groundspeed the basis was taken
  at.)
  That is the number the FS-450 shows. A still-air range from `TAS` is a
  different fact. It can be added later if a builder asks.
- **Flags carry through.** The engine marks `FPLREMETE` `bad` below 30 kt GS
  (`engine.py:2419`, `flightplan/__init__.py:575`), and `FPLDESTETE` takes the
  same rule. With no active plan, or in `VECTORS` (where the engine zeroes its
  distances, `doc/flightplan_keys.md`, `FPLPHASE`), `FUELDEST` is `fail`, not
  a number computed from a zero.
- **Reserves are planning rules and are not computed here.** 14 CFR 91.151(a)
  says that "No person may begin a flight" under VFR without fuel to the
  first point of intended landing plus 30 minutes by day or 45 minutes at
  night (2025 edition, vol. 2, PDF p. 723). 91.167(a) requires the
  destination, then the alternate when one is required, plus 45 minutes, for
  IFR (PDF p. 726). `FUELDEST` is an in-flight aid for checking that plan.
  Any reserve figure compared with it, and anything shown when it falls
  below one, is a threshold. That goes to FUELC-ALRT.

## 7. % power: left out, as a named follow-on

**PWR1, % power.** It is not part of this item, because it needs an engine
model and the bus does not carry one. Percent power is read from the engine
maker's power charts, which give power from MAP, RPM and density altitude
(or OAT), and every engine model has its own chart. A shortcut from fuel
flow (a constant BSFC) holds only lean of peak. The work is a per-engine
data table, its provenance, and its own validation against the charts. It
reuses `MAPe`, `TACHe` and `DALT`, adds a `PWRe` key with a design-record
block of its own, and is at least M.

## 8. Alerts and thresholds: none proposed

This brief proposes no low-fuel, low-endurance, reserve or disagreement
alert, and no threshold or colour. They are all routed to one named
follow-on:

**FUELC-ALRT.** A run of `makerplane/processes/instrument_verification.md`
for the fuel computer readouts. Stage 0 scopes the widgets, and stage 1
grounds them in the FAA corpus. It decides, with Bill: whether to annunciate
low fuel or low endurance and at what level, a reserve setting (91.151 /
91.167), whether to annunciate `FUELDIFF`, and how RESTORED and GAP look. AC
23.1311-1C governs the presentation: section 18, annunciation (PDF p. 45);
section 22, colour (PDF p. 47); and section 9.4, digital readouts (PDF p.
28). Section 9.4 calls digital readouts "most valuable when integrated with an
analog display", and says they should not replace analog formats "where
trend or rate-of-change information is important for safety". That supports
keeping the tank bars beside the new numbers.

## 9. FAA material this brief touches, and what was searched

| Source (edition) | Where | Used for |
|---|---|---|
| 14 CFR 91.151 (1-1-25 edition) | vol. 2, PDF p. 723 | VFR reserve: a pre-flight planning rule (section 6) |
| 14 CFR 91.167 (1-1-25 edition) | vol. 2, PDF p. 726 | IFR reserve and alternate (section 6) |
| 14 CFR 91.205(b)(9) (1-1-25 edition) | vol. 2, PDF p. 739 | Tank gauges stay required; the computer is supplemental (section 5) |
| 14 CFR 23.1337(b)(1) (pre-Amendment 64) | via FUEL1 D2 | The usable-fuel convention for `FUELQn`, reused (section 1) |
| AC 23.1311-1C (11/17/2011) | sections 9.4, 18, 22; PDF pp. 28, 45, 47 | Presentation, routed to FUELC-ALRT (section 8) |
| FAA-H-8083-25C | p. 7-26 (PDF p. 186) | Do not rely solely on the tank gauges (sections 3, 5) |
| FAA-H-8083-3C (AFH, 2021) | PDF p. 200 | "Fuel gauges can be inaccurate" (section 5) |

The corpus has no criterion for a fuel totalizer. A search of every file in
`reference/faa_text/` (the AIM of 2026-07-09; ACs 00-6B, 20-115D, 20-138D
Chg 2, 20-175, 20-27G, 23.1309-1E, 23.1311-1C, 25-11B, 90-105A and 90-89C;
14 CFR vols. 1 and 2, 2025; FAA-H-8083-2A, -3C, -15B, -16B and -25C; Orders
7130.3A and 8260.3G; the Chart User's Guide; the MOSAIC final rule) for
"totaliz", "fuel computer" and "fuel flow indicat" found only turbine
fuel-flow gauges (AFH chapter 15), a fuel-flow line in an example MEL
(FAA-H-8083-16B, PDF p. 275) and Part 38 test-flight instrumentation.
Nothing in the corpus sets a requirement on the design in this brief.

This brief makes no certification claim and implies none. The fuel computer
is supplemental information on an experimental installation.

## 10. The build, as rows

Each row is one repo and one PR. They are listed in dependency order, and
none starts before Bill and Architecture ratify the section 1 block.

| Row | Size | Repo | What | Depends on |
|---|---|---|---|---|
| FUELC2 | S | fix-gateway | Mint the section 1 keys (stage 1 and the stage 2 `FUEL*`) in a new `database/fuel.yaml` in the stock include. Add `writers.yaml` rows, each with `no_writer` naming the row that adds its writer (FUELC3 for the stage 1 `fuel` keys, FUELC6 for `FUELRNG` and `FUELDEST`, FUELC4 for the panel's `FUELCMD`, FUELC8 for `FUELREMX`), plus the `FUELCMD` grant and reader cell. Add `doc/fuel_keys.md`. A test that the keys load and the writer check passes. | Ratification |
| FUELC3 | M | fix-gateway | One shared atomic state-file helper (temp file, then `os.replace`), used by the plugin. The `fuel` plugin: `FUELFT`, the integrator with the gap rule, the state file and restore, the leader-state relay and takeover (section 2), the verbs and ack, `FUELDIFF`, `FUELSTAT`, and the calibration log, off by default in the stock config. The tests: twin with engine 2 unwritten fails `FUELFT`; a 5 s flow silence sets GAP and adds nothing; a restart restores RESTORED with `FUELREM` bad; `FULL` is refused with a `Max` unset; `TANKS` is refused on an old `FUELQT`; the two handover tests of section 2; `FULL @START` an hour into a run reads `FULL` minus the run's burn; a gap inside the run stays set after `@START`; idle flow at 0 in a descent does not end the run; a twin with one engine shut down stays in one run; `@START` is refused with `TACHe` unwritten or not fresh; on a fresh boot with every engine stopped, `@START` equals a plain load; `TACHe` `fail` for 15 s mid-run does not end the run; after burning 20 of a 50 gal `FULL`, `ADD 15` is accepted and `FUELREM` reads 45; `FUELCMD` with a token the verb does not consume, and with `@START` on `TANKS`, `ADD` or `SAME`, is refused `PARSE`. It adds `fuel` as the writer of the stage 1 keys in the register and removes their `no_writer`. Sim-bench evidence: `FUELUSED` against X-Plane's own fuel burned over one session. | FUELC2 |
| FUELC4 | M | pyEfis | Fuel computer readouts on an EMS page, bound by key, and a fuel-load control writing `FUELCMD` (FULL, TABS, SET, ADD, TANKS, SAME) and the `@START` modifier, with the ack and `FUELMSG` shown. It reads the keys only and reconstructs nothing. The look on the glass is Bill's call. The fix-gateway register's `FUELCMD` row drops `no_writer` when this lands. | FUELC3 |
| FUELC5 | S | fix-gateway | Flight plan engine: `FPLDESTDIS` / `FPLDESTETE` to the last slot before a missed segment. A test, failing on `dev`, that a plan with a loaded missed approach reads less than `FPLREMDIS`. | FUELC2 |
| FUELC6 | S | fix-gateway | `FUELRNG` and `FUELDEST` in the `fuel` plugin (stage 2), with flag propagation, and `fail` with no plan and in `VECTORS`. It removes their `no_writer`. | FUELC3, FUELC5 |
| FUELC7 | S | fix-gateway | Calibration report from `fuel_log.jsonl` (the ratio of fills to `FUELUSED`), plus the K-factor procedure in the docs. | FUELC3 |
| FUELC8 | S | fix-gateway | Shadin: write the FC-10's `ZR` remaining to `FUELREMX`, not `FUELQT`. Drop `FUELQT: [compute, shadin]` from the writer baseline. Add `shadin` as the `FUELREMX` writer in the register and remove its `no_writer`. **Release order:** a pyEfis release carrying FUELC9's `FUELREMX` reader reaches a tier before this row does. On a Shadin install with no tank senders written, the `FUELQT` gauge goes from the FC-10's figure to `xxx` (`compute.py:306-307`), and before FUELC9 no panel reads `FUELREMX`. | FUELC2, FUELC9 |
| FUELC9 | S | pyEfis | A `FUELREMX` readout for a Shadin install, beside the fuel bar that reads `FUELQT` today. It is split from FUELC4 so the Shadin fix does not wait for the `fuel` plugin. The look on the glass is Bill's call. | FUELC2 |

Architecture lines:

- FUELC2. `Architecture:` extends the engine and tank keys (`FUELFe`,
  `FUELQt`) with one writer per key. `FUELCMD` reuses the `FPLCMD` command
  grammar and its class (c) `seq` rule. It adds no bus format. The grant the
  checker enforces: `FUELCMD: (PANEL,)` in `COMMAND_KEYS`
  (`tools/check_key_writers.py`), `kind: command` on its `writers.yaml` row
  as for `FPLCMD` (`writers.yaml:1731`), and a `readers: {fuel: requires}`
  cell. The grant is closed, as for `FPLCMD`: a Tessera fuel page needs its
  own ruling. Every row is minted with `no_writer` naming the row that adds
  its writer, because the checker fails a listed writer it cannot find
  (`tools/check_key_writers.py:1552-1556`) and fails a `no_writer` beside a
  found writer (`:1561`).
- FUELC3. `Architecture:` a source-style gateway plugin that owns its state
  file, on the flight plan plugin's model (restore at boot, command and ack).
  It adds one shared atomic state-file helper and uses it, rather than a
  fourth hand-rolled copy of the pattern in `state_persist`, `flightplan`
  and `audio`. Moving those three onto the helper is Architecture's register
  row, not this one. It reads `FUELFe`, `TACHe`, `FUELQn.Max`, `FUELQT`,
  `QVOTEn` and the leader's relayed `FUELUSED`, `FUELREM` and `FUELSTAT`. It
  writes only `FUEL*` (not `FUELREMX`) and `ENDUR`.
- FUELC4. `Architecture:` reads engine state from the bus under section 9's
  governing rule. It uses the existing numeric widget and the `FUELCMD`
  channel, and adds no display-side computation.
- FUELC5. `Architecture:` extends the flight plan engine's distance and time
  outputs, using the segment kinds the engine already holds (RS1). It adds
  no consumer-side segment logic.
- FUELC6. `Architecture:` extends the FUELC3 plugin, reading `GS` and
  `FPLDESTETE`. It adds no new writer.
- FUELC7. `Architecture:` reads FUELC3's log and touches no key.
- FUELC9. `Architecture:` reads `FUELREMX` under section 9's governing rule,
  with the existing numeric widget, and adds no display-side computation.
- FUELC8. `Architecture:` removes one multi-writer baseline exception
  (`FUELQT`) by moving an external fuel computer's output onto a key of its
  own, `FUELREMX`. `FUELREM` keeps one writer, and no exception is added.
  Its pyEfis reader (FUELC9) ships first.

Named follow-ons, not drafted here:

- **FUELC-ALRT.** The `instrument_verification.md` run of section 8.
- **PWR1.** % power from an engine model (section 7).
- **FUELC-ENG.** Fuel used per engine, once the feed graph reaches the device
  (section 4).

## 11. Decisions for Bill

Bill ruled on all four on 2026-12-10 (AER-7686): D1, D3 and D4 as written
below, and D2 as revised.

- **D1: ratify the section 1 keys and frozen decisions.** I recommend
  ratifying them as written, because every number the panel shows then has
  one writer and the display computes nothing. This includes `FUELREMX`: a
  Shadin FC-10's remaining gets its own readout instead of sitting in the
  tank total.
- **D2: the pilot sets the fuel load, at start or later as of engine start,
  and the tank sensors are one command (`TANKS`), not the default.**
  Revised for Bill's ruling of 2026-12-10, modelled on his EDM-830. A load
  forgotten at start can be applied in flight with `@START`: `FUELREM` then
  reads the load minus the burn since the engine run began, and a gap inside
  the run stays flagged. The run is marked by the tach, never by the flow,
  so a transducer dropping out at idle cannot end it in flight. I recommend
  this because a plain load pressed in flight discards the burn so far and
  reads high, and the handbook says not to rely on the gauges alone.
- **D3: after every gateway restart, `FUELREM` reads `bad` until the pilot
  confirms it with `SAME`.** The alternative is to estimate the outage from
  the clock. I recommend asking, because the gateway cannot tell an in-flight
  restart from the next day's power-up, and the Pi has no reliable clock
  across a power cut.
- **D4: correct the K-factor at the flow source, not in the integrator.** I
  recommend this, because the flow gauge and fuel used then never disagree
  with each other.
