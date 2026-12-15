# Fuel plugin (the fuel computer)

`fixgw.plugins.fuel` integrates the fuel flow already on the bus into fuel
used, and subtracts that from a fuel load the pilot sets. It also publishes
remaining fuel, endurance and the difference from the tank gauges, and in
stage 2 the range and the fuel at the destination. The design is
the FUELC1 brief, `doc/fuel_computer.md`, ratified by Bill on AER-7686
(2026-12-10). The keys are FUELC2's (`database/fuel.yaml`,
`doc/fuel_keys.md`). This is FUELC3 (fix-gateway#479, AER-8045), with stage
2 from FUELC6 (fix-gateway#481, AER-8131).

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
| `FUELRNG` | `ENDUR` / 3600 x `GS`, nm, at most 9999.9 (FUELC6) | `ENDUR`'s flags (so `FUELREM`'s and `FUELFT`'s, and `bad` while `FUELFT` is 0) and `GS`'s; `fail` while `GS` was never written |
| `FUELDEST` | `FUELREM` - `FUELFT` x `FPLDESTETE` / 3600, gal, signed (FUELC6) | `FUELREM`'s, `FUELFT`'s and `FPLDESTETE`'s flags; `fail` while `FPLDESTETE` was never written, with no active plan (`FPLSTATE` 0) and in `VECTORS` (`FPLPHASE`) |
| `FUELCMDACK`, `FUELMSG` | The answer to each `FUELCMD` (below) | |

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
the flow source. The report is FUELC7's.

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
- **`FUELRNG` is `bad` while the flow is 0**, as `ENDUR` is: the range is
  then unbounded, and 0 is not it.
- **No plan and `VECTORS` are read from `FPLSTATE` and `FPLPHASE`**, the
  engine's own state keys: in both the engine writes `FPLDESTETE` 0 and
  unflagged, and `FUELDEST` reads `fail` rather than `FUELREM`. `FUELRNG` and
  `FUELDEST` read 0 whenever they are `fail`.
- **`ADD` is logged** in the calibration log with its verb, so FUELC7 can
  use or skip it.
- **RESTORED is set on every restore**, with or without a load. With no
  load `FUELREM` is `fail` anyway, and a new load clears it.
- **A gap is any silence longer than `tol`**, even with the engine stopped:
  the gateway cannot tell an EMS switched off from a lost link.
