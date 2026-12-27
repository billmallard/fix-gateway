# Fuel plugin (the fuel computer)

`fixgw.plugins.fuel` integrates the fuel flow already on the bus into fuel
used, and subtracts that from a fuel load the pilot sets. It also publishes
remaining fuel, endurance and the difference from the tank gauges, and in
stage 2 the range and the fuel at the destination. The design is
the FUELC1 brief, `doc/fuel_computer.md`, ratified by Bill on AER-7686
(2026-12-10). The keys are FUELC2's (`database/fuel.yaml`,
`doc/fuel_keys.md`). This is FUELC3 (fix-gateway#479, AER-8045), with stage
2 from FUELC6 (fix-gateway#481, AER-8131) and its basis from FUELRING2
(fix-gateway#680, AER-8913; pyEfis `docs/fuel_range_rings.md`).

The tank gauges (`FUELQt`, `FUELQT`) are unchanged. The plugin never writes a
tank key, never moves `FUELREM` toward the tanks, and does not read or write
`FUELREMX`. Only the pilot's `TANKS` command takes the tank reading.

It ships off (`FUEL: false` in `preferences.yaml`). To turn it on, set
`FUEL: true` in `preferences.yaml.custom`, and set the `Max` aux of every
tank (`FUELQ1.Max` .. `FUELQt.Max`, usable gallons) so that `FULL` works.

## Configuration

`connections/fuel.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `state_file` | `{CONFIG}/fuel_state.json` | The persisted state |
| `log_file` | `{CONFIG}/fuel_log.jsonl` | The calibration log, one line per fuel load |
| `start_rpm` | 500 | An engine run begins above it and ends when every engine has been below it for 10 s. Anything between cranking and idle |
| `tabs_gal` | unset | The load `TABS` sets. Without it `TABS` is refused |
| `disagree_gal` | unset | FUELMM4: the gallons `FUELDIFF` may read, either way, before CAS says `FUEL DISAGREE`, and the gallons a new load may read above the tanks before CAS says `FUEL LOAD > TANKS`. Unset, both are off |
| `disagree_s` | unset | FUELMM4: the seconds `FUELDIFF` must stay beyond `disagree_gal` to raise `FUEL DISAGREE`, and within it to clear it. Needed with `disagree_gal`. A pair that is missing, not a number, or not above 0 (including `disagree_s: 0`, which would defeat the turbulence filter) is logged, and both stay off |
| `cruise_ff_gph` | unset | The planned cruise fuel flow, gal/hr. With `cruise_tas_kt`, the PLANNED basis before the flight first settles (FUELRING2) |
| `cruise_tas_kt` | unset | The planned cruise true airspeed, kt. Set both or neither: one alone, or either at 0 or below, is logged as an error and ignored |

The number of engines is `e` and the number of tanks `t`, both in
`database/variables.yaml`.

## What it writes

Only on the quorum leader (see "Two or more gateways"), once a second, and
again after every accepted command:

| Key | Value | Flags |
|---|---|---|
| `FUELFT` | `FUELF1` + .. + `FUELFe` | `fail` while any engine's flow has never been written; otherwise the engines' `old`, `bad` and `fail` |
| `FUELUSED` | The trapezoid integral of the flow since the last load | None. Counts from 0 at power-up until the first load |
| `FUELREM` | Load - `FUELUSED`, at least 0 | `fail` with no load; `bad` while `FUELSTAT` has RESTORED or GAP |
| `ENDUR` | `FUELREM / FUELFT` x 3600, s, at most 86400 | `FUELREM`'s and `FUELFT`'s flags; `bad` while `FUELFT` is 0 |
| `FUELDIFF` | `FUELREM - FUELQT` | `fail` when either is failed or `FUELQT` was never written; otherwise both inputs' flags |
| `FUELSTAT` | `0x01` SET, `0x02` RESTORED, `0x04` GAP | None |
| `FUELEST` | The basis (below): `0x01` SETTLED, `0x02` HELD, `0x04` PLANNED, `0x08` NO BASIS, one bit at a time (FUELRING2) | None |
| `FUELRNG` | `FUELREM` / the basis's gal per nm, nm, at most 9999.9 (FUELC6, FUELRING2) | `FUELREM`'s and `FUELFT`'s flags, and on a PLANNED basis `GS`'s and `TAS`'s; `fail` with NO BASIS |
| `FUELDEST` | `FUELREM` - `FPLDESTDIS` x the basis's gal per nm, gal, signed (FUELC6, FUELRING2) | `FUELRNG`'s, and `FPLDESTDIS`'s; `fail` with NO BASIS, while `FPLDESTDIS` was never written, with no active plan (`FPLSTATE` 0) and in `VECTORS` (`FPLPHASE`) |
| `FUELCMDACK`, `FUELMSG` | The answer to each `FUELCMD` (below) | |
| `FUELDISAG` | `FUELDIFF` beyond `disagree_gal`, either way, for `disagree_s` (FUELMM4, below) | `FUELDIFF`'s, and false while it has any; `fail` while off |
| `FUELLOADHI` | True for 1 s after a load that reads above the tanks (FUELMM4, below) | None |
| `FUELNOLOAD` | No load set once an engine run has begun since the gateway started (FUELMM7, below) | None |

`FUELFT` is also written on every flow sample, so the flow gauge follows
the source's rate.

## The integrator

Each write of `FUELFe` is a sample. A step between two samples is integrated
only when both ends are fresh (every engine's flow written and not `old`,
`bad` or `fail`) and no more than the flow key's `tol` (2 s) apart. A longer
silence is never bridged: the plugin's own 1 s clock sets GAP as soon as the
flow has been missing for longer than `tol`, and the log says how long the gap
lasted when the flow returns. The K-factor is corrected at the flow source,
never here (brief D4).

**The engine run** is marked by the tach, never by the flow. A run begins when
any engine's `TACHe` reads fresh above `start_rpm` while every engine is
stopped. It ends when every engine has read fresh below `start_rpm` for 10 s.
A reading that is old, bad, failed or never written neither begins nor ends a
run, so a tach that fails in flight holds the run open. Beside `FUELUSED`, the
plugin keeps R, the burn since the previous run ended, and the run gap, set by
any gap since then. Both reset when a run ends.

## The basis of the projections

`FUELRNG` and `FUELDEST` charge each mile at a fuel per nm from the last
settled stretch of flight, never at this instant's `FUELFT / GS`: that
charged a climb's fuel per mile to every mile left and read up to 29 gal low
one minute after takeoff (pyEfis `docs/fuel_range_rings.md` section 1). The
rules are in `plugins/fuel/basis.py`.

- **Settled**: over the last 120 s, sampled on the 1 s clock, every sample
  fresh (`FUELFT`, `GS`, `VS`, `TRACK`), every `|VS|` under 300 fpm, every
  flow within 10 % of the window's mean, every track within 30 deg of its
  mean, and a mean `GS` of at least 40 kt (so a run-up or a straight taxi
  never settles). While settled the basis is the window's mean flow over its
  mean groundspeed: `FUELEST` SETTLED.
- **Held**: once a basis exists, a window that is not settled (a climb, a
  descent, a turn, a power change, a stale input) keeps the last one:
  `FUELEST` HELD. `FUELREM` stays live, so the figures still fall.
- **Planned**: before the first settle, with `cruise_ff_gph` and
  `cruise_tas_kt` set, `cruise_ff_gph / (cruise_tas_kt + GS - TAS)`, the
  plan's speed with this instant's wind component: `FUELEST` PLANNED. It needs
  `GS` and `TAS` written and not failed, and carries their `old` and `bad`.
- **No basis** otherwise: `FUELRNG` and `FUELDEST` `fail`.

The thresholds are tuning values, checked on the FUELRING1 X-Plane recording
(`tests/plugins/fuel/test_fuelring_replay.py`). Every node keeps its own
basis, so a new leader has one. The end of the engine run clears it, and a
gateway restart starts without one: PLANNED or NO BASIS until the next
settle.

## Commands

`FUELCMD` is `"<seq> VERB [arg] [@START]"`. The plugin acks with `seq` on
`FUELCMDACK`, or `-seq` on a refusal (`-1` when the seq itself does not
parse), and writes `FUELMSG` first.

| Verb | Sets the load to | Refused (`FUELMSG`) |
|---|---|---|
| `FULL` | The sum of `FUELQ1.Max` .. `FUELQt.Max` | Any `Max` unset (`TANK MAX UNSET`) |
| `TABS` | `tabs_gal` | Not configured (`TABS NOT CONFIGURED`) |
| `SET <gal>` | `<gal>` | Below 0, or above FULL (`RANGE`) |
| `ADD <gal>` | Load + `<gal>`; `FUELUSED` and the status are unchanged | No load (`NO LOAD`); RESTORED set (`RESTORED: SAME OR NEW LOAD`); `<gal>` not above 0 (`RANGE`); `FUELREM` + `<gal>` above FULL (`OVER CAPACITY`) |
| `TANKS` | `FUELQT` now | `FUELQT` old, bad, failed or never written (`TANKS INVALID`) |
| `SAME` | Unchanged; clears RESTORED and GAP | No load (`NO LOAD`) |

`FULL`, `TABS`, `SET` and `TANKS` start a new load: SET is set, RESTORED and
GAP are cleared, and `FUELUSED` goes to 0.

**`@START`**, on `FULL`, `TABS` and `SET` only, applies the load as of the
start of the engine run. `FUELUSED` becomes R and keeps counting, and GAP
becomes the run gap. It is refused with no tach written (`NO TACH`), with any
engine's tach not fresh (`TACH INVALID`), before the first fresh tach reading
has decided the run (`RUN UNKNOWN`), and when R is more than the load
(`BURN > LOAD`).

**Parsing.** A token the verb does not consume, a modifier on a verb that
does not take it, or a number that does not parse is refused `PARSE`, never
applied without it: `"14 FULL 30"`, `"14 SET 30 31"`, `"14 SAME @START"`.
An unknown verb is `UNKNOWN VERB`. Verbs and the modifier are read in any
case.

Examples, with `FUELQ1..3.Max` set to 16, over netfix (default port 3490):

```python
from fixgw.netfix import Client

c = Client("127.0.0.1", 3490)
c.connect()
c.writeValue("FUELCMD", "1 FULL")           # FUELREM 48.0
c.writeValue("FUELCMD", "2 ADD 5")          # after a top-up
c.writeValue("FUELCMD", "3 FULL @START")    # forgot FULL before start
c.writeValue("FUELCMD", "4 SAME")           # after a restart: confirm
print(c.read("FUELCMDACK"), c.read("FUELMSG"))
```

## The calibration log

Every load (the four absolute verbs and `ADD`) appends one JSON line to
`log_file`:

```
{"verb": "FULL", "start": false, "used": 9.612, "load": 48.0, "usable": true, "time": "2026-12-13T18:02:11+00:00"}
```

`used` is the outgoing `FUELUSED`, the burn since the previous load. For a
load applied `@START` it is the burn up to the start of the run, and
`usable` is false when that is negative (an earlier load fell inside the
run). After a fill to a known level, the gallons pumped divided by `used`
since the last fill to the same level is the K-factor correction to enter at
the flow source. `fixgw.tools.fuel_report` reads the log and prints that
ratio (next section).

## Calibrating the flow (the K-factor)

The K-factor (pulses per gallon, or per litre) is set where the pulses are
counted, in the EMS or the CAN node, never in this plugin (brief D4). The flow
gauge, `FUELUSED` and `ENDUR` then move together. The gateway's part is the
measurement: the calibration log, and a report of the fuel actually burned
against `FUELUSED`.

1. **Fill to a level you can return to exactly.** Full to the filler neck,
   or to the tabs, with the aircraft parked in the same spot and attitude
   each time. Load it on the panel with the matching verb: `FULL`, `TABS`, or
   `SET <gal>` for another level you can repeat. `FULL @START` and the other
   `@START` loads count as well.
2. **Fly as usual.** A partial fill on the way (`ADD <gal>`, with the gallons
   the pump showed) is allowed; the report counts it. Another absolute load at
   a different level, or a `TANKS` load, starts the interval again.
   **Leave out any interval in which `FUELREM` read bad** for GAP, or for
   RESTORED after a gateway restart. Burn during a gap is not in `FUELUSED`,
   and the log does not record gaps.
3. **Fill back to the same level, note the gallons pumped** from the pump or
   the receipt, and load the same verb again (`FULL` after `FULL`). That
   load closes the interval.
4. **Run the report** on the gateway, against the log in the config
   directory:

   ```
   python3 -m fixgw.tools.fuel_report ~/makerplane/fixgw/config/fuel_log.jsonl
   ```

   It numbers each fill-to-the-same-level interval and shows the `FUELUSED`
   the gateway counted. It also shows the gallons the closing fill should
   take if the flow were exact (`expect pump`: `FUELUSED` less any `ADD`).
   Give the gallons actually pumped, by interval number, and the source's
   current K-factor:

   ```
   python3 -m fixgw.tools.fuel_report fuel_log.jsonl --pumped 3=9.8 --pumped 4=10.4 --k-factor 68000
   ```

   The ratio is (pumped + added) / `FUELUSED`, summed over the intervals
   given, so a long interval counts for more than a short one. Above 1 the
   flow reads low and `FUELREM` reads high.
5. **Repeat over three or more fills** before you change anything. A pump
   read to 0.1 gal is a 1% error on a 10 gal interval, and the fill level
   varies too. Longer intervals give a better ratio.
6. **Correct the source.** A K-factor in pulses per unit of fuel becomes
   K / ratio; the report prints it with `--k-factor`. An EMS that takes a
   percentage correction instead is scaled by the ratio itself. Then
   calibrate afresh: summarise only the intervals after the change with
   `--since <time of the change>`, or `--last N`.

A flow source that cannot be calibrated (a sealed EMS) needs a per-source
`flow_scale` in that source plugin's config (brief section 4). No source
plugin has one yet. The `fuel` plugin will not take one, because the flow
gauge would then disagree with `FUELUSED`.

Example output, from the test fixture
(`tests/tools/fixtures/fuel_log.jsonl`):

```
  #  closed (UTC)               level       FUELUSED   added expect pump   pumped    ratio
  1  2026-12-02T18:02:11+00:00  FULL 48.0      9.612   0.000       9.612     9.90   1.0300
  2  2026-12-04T19:15:30+00:00  FULL 48.0     20.400  10.000      10.400    10.80   1.0196
  3  2026-12-07T15:20:00+00:00  FULL 48.0     -1.200   0.000      -1.200        -        -  not usable: @START load fell inside an earlier run
  4  2026-12-09T17:45:00+00:00  TABS 30.0     11.000   0.000      11.000    11.30   1.0273

Ratio (pumped + added) / FUELUSED over 3 intervals (1, 2, 4): 1.0241
  The flow reads low: the engine burned 2.4% more than FUELUSED, so FUELREM reads high.
  K-factor (pulses per unit of fuel): 68000 -> 66400  (K / ratio)
```

The report reads the log only. It writes no key and no config.

## The disagreement with the tanks (FUELMM4)

Exhaustion often follows a belief that the tanks hold more than they do: a
gauge reading high, or a partial fill taken for full (NTSB SA-067). A fuel
computer adds its own version, `FULL` pressed after a partial fill, which
reads high in the unsafe direction. Two CAS lines, off until the installer
sets both `disagree_gal` and `disagree_s`:

- **`FUEL DISAGREE`, a caution:** `FUELDISAG`. `FUELDIFF` has read beyond
  `disagree_gal`, either way, for `disagree_s`. It clears once `FUELDIFF`
  has read within it as long, so a sender sloshing in turbulence or reading
  off in a climb neither raises the line nor flaps it. While `FUELDIFF` is
  old, bad or failed (no load, a RESTORED or GAP load, the tanks failed or
  never written) the line is down at once: neither number is then a
  disagreement.
- **`FUEL LOAD > TANKS`, an advisory:** `FUELLOADHI`. Right after the ack
  of a load (`FULL`, `TABS`, `SET`, `ADD` or `TANKS`, with or without
  `@START`), `FUELDIFF` reads above `disagree_gal`, both inputs valid. The
  key is true for 1 s; CAS latches the line until acknowledged. `SAME`
  confirms a load and is not one.

Neither refuses or changes the load, and nothing moves `FUELREM` toward the
tanks (frozen decision (c)): the pilot decides, with `TANKS` or a new load.
Set the magnitude for how far these tank senders read off in flight; the
time for how long they stay off in turbulence and a climb.

## No load once the engine runs (FUELMM7)

With no load, `FUELREM`, `ENDUR`, `FUELRNG` and `FUELDEST` read `fail`, and
after a restart `FUELREM` reads `bad` until the pilot confirms it. Both show
as a failed number on the EMS page, which a pilot on the PFD may not look
at. Two CAS advisories, on whenever the plugin is:

- **`FUEL LOAD NOT SET`:** `FUELNOLOAD`. No load (`FUELSTAT` SET clear), and
  an engine run has been in progress since the gateway started, by the run
  rule above (a fresh `TACHe` above `start_rpm`). Not on the ramp before
  the start, where the load is normally set. A load clears it; a run that
  ends without one does not. With no tach on the bus no run begins, and the
  line never shows.
- **`FUEL LOAD UNVERIFIED`:** CAS reads `FUELSTAT & 3 == 3`, a restored load
  (SET and RESTORED) not yet confirmed, engine running or not. `SAME` or a
  new load clears it. A restored state with no load in it never raises this
  line; it raises `FUEL LOAD NOT SET` once the engine runs.

## Restart

The state (`used`, `load`, `status`, R, the run gap, the run, the wall time
and the last flow) is written atomically (`fixgw.statefile`) every 10 s while
fuel flows, on every accepted command, and at shutdown. At start it comes back
with RESTORED set, so `FUELREM` reads `bad` until the pilot sends `SAME` or a
new absolute load (brief D3). If the first flow sample shows fuel flowing,
GAP is set as well. The first fresh tach reading decides the run. If an engine
is running, R carries on, with the run gap set. If every engine is stopped,
the stored R is dropped. The outage is never estimated from the clock.

A state file that cannot be read is logged, and the plugin starts with no
load.

## Two or more gateways

Every node integrates, from the same flow and tach on CAN. Only the quorum
leader publishes and acts on `FUELCMD`, the same rule as `compute`'s
`require_leader`. No node publishes until the quorum plugin has voted once
(`LEADER` written): until then every node believes it leads.

A follower copies the leader's state rather than replaying commands, because
netfix coalesces. Forwarding is install config, the netfix `outputs` list. On
each node, add:

```yaml
netfix:
  ...
  outputs:
    - FUELUSED
    - FUELREM
    - FUELSTAT
    # For a panel connected to a follower:
    - FUELCMD
    - FUELCMDACK
```

On becoming the leader, a node takes the relayed `FUELUSED` and `FUELSTAT`,
and the load from the relayed `FUELREM` plus `FUELUSED`. It carries them
forward by its own burn since each value arrived. `FUELMSG` reads `TOOK OVER`.
It resumes RESTORED instead, so `FUELREM` reads `bad`, when:

| `FUELMSG` | Why |
|---|---|
| `NO RELAYED STATE` | Nothing has been relayed since this node started |
| `NO RELAYED FUELREM` | The leader's `FUELREM` was flagged the whole time, and netfix does not forward a flagged value |
| `RELAY STALE` | The copy is more than 2 s older than the old leader's last vote: the state link was down while the leader was alive |
| `LEADER WAS RESTORED` | The relayed `FUELSTAT` carried RESTORED |

If this node's own flow had a gap after the copy arrived, GAP is set too.

## Choices this row made

The brief leaves these open. Each is a one-line change:

- **`SET` and `ADD` with no tank capacity configured** are bounded by
  `FUELREM`'s range (999.9 gal) rather than refused. `FULL` is still refused.
- **`ENDUR` takes `FUELFT`'s flags as well as `FUELREM`'s.** An endurance
  is only as good as the flow it divides by.
- **`FUELRNG` does not divide by this instant's flow** (FUELRING2): it is
  `FUELREM` over the basis, so an idle engine leaves it valid.
- **No plan and `VECTORS` are read from `FPLSTATE` and `FPLPHASE`**, the
  engine's own state keys: in both the engine writes `FPLDESTDIS` 0 and
  unflagged, and `FUELDEST` reads `fail` rather than `FUELREM`. `FUELRNG` and
  `FUELDEST` read 0 whenever they are `fail`.
- **`ADD` is logged** in the calibration log with its verb, so the report can
  use or skip it.
- **RESTORED is set on every restore**, with or without a load. With no
  load `FUELREM` is `fail` anyway, and a new load clears it.
- **A gap is any silence longer than `tol`**, even with the engine stopped:
  the gateway cannot tell an EMS switched off from a lost link.
