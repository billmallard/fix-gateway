# Traffic source selection (TFCNET4)

Design record: MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 9.1,
"Traffic source slots", under "Source selection for position, then attitude
and air data" (ruled by Bill on 2026-12-23), decision (f): traffic is its own
axis under the same mechanism. Backlog item TFCNET4 (fix-gateway#659,
AER-8848), capability CAP-401. It replaces TFCNET2's one traffic writer by
configuration.

Each traffic source writes its own numbered slot, a whole copy of the `TFC`
block, and one select copies one slot into the `TFC` block, which then has
exactly one writer. A pilot with an ADS-B receiver and internet traffic sees
the receiver's traffic while the receiver is live and the internet's while it
is not, with `TFCSRC` naming what is drawn. The two are never merged or
de-duplicated (`doc/internet_traffic_spike.md` section 6).

## The keys

`database/traffic_slots.yaml`, which the default `database.yaml` includes
after `database/traffic.yaml`.

| Key | Meaning | Writer |
|---|---|---|
| `TFS1_kTGT` ... `TFS2_SRC` | Slot *n*'s copy of each `TFC` block key, in that key's type, range and tol | The one source whose config names slot *n* |
| `TFCSEL` | 0 automatic; 1 or 2 pins that slot | The installation, or a panel when one has a control for it |
| `TFCUSED` | The slot copied to the `TFC` block; 0 until one is chosen | compute's traffic select, on change |
| `TFC...` (the block) | Unchanged meaning: now the selected slot's values, flags copied | compute's traffic select |

A slot key is the `TFC` key with `TFC` dropped and `TFS<n>_` put in front:
`TFC5TGT` is `TFS1_5TGT`, `TFCCOUNT` is `TFS1_COUNT`
(`fixgw.plugins.stratux.traffic.slot_key`). The block keeps its meaning,
units and readers: pyEfis, Tessera and `gdl90_out` read `TFC` as before.
Nothing reads a slot key except the select.

`TFCSRC` keeps its meaning, what is drawn (roadmap 9.1, "Traffic source
kind", decision (b)). The choice is a key of its own, `TFCSEL`. Each source's
slot carries its kind in `TFSn_SRC` (1 receiver, 2 internet), and the select
copies it with the rest, so the glass's `TFC (NET)` label follows the slot in
use.

## The sources

Each source's connection config names its slot with `traffic_slot`, 1 or 2:
`stratux` 1, `demo` 1 and `tfcnet` 2 by default. Every source drives the
same `TrafficWriter` (`plugins/stratux/traffic.py`), which empties every
target slot of its traffic source slot at start.

Two sources on one slot would be two writers of every key in it. The first
source to open the slot holds it for the process
(`fixgw.plugins.stratux.traffic.open_slot`); another logs an error naming the
holder and writes no traffic. The claim is by holder, so a second instance of
the same plugin is refused too: two `stratux` connections both left on slot 1
get one writer. The registry is `fixgw.autopilot`'s, shared with the position
slots. The stratux plugin keeps decoding attitude and
ownship; tfcnet polls nothing; the demo flies without its traffic.

## The select

One compute `select` with a `group` (`connections/compute.yaml`;
`compute.groupSelect`, the position select's mechanism). A group row may be
named with a database variable, `TFCkTGT: [TFS1_kTGT, TFS2_kTGT]`, and compute
expands it to one row per target slot.

- `TFCSEL` 1 or 2 pins that slot, live or not.
- `TFCSEL` 0 is automatic. A slot is **live** while its `COUNT` is written
  and not old, bad or failed: the source's writer fails `COUNT` when the
  receiver's GDL90 Heartbeat or the internet's successful poll has been
  missing past its timeout (3 s; three polls and a second), and `COUNT` goes
  old 3 s after a source stops writing at all. Automatic takes the first live
  slot in `priority` order (shipped: 1, the receiver, then 2), moves off the
  slot in use as soon as it is not live, and returns to a better slot only
  after it has stayed live for `settle` seconds (shipped: 10).
- With no slot live it holds the slot in use, whose own flags say so
  (`TFCCOUNT` failed: `TFC FAIL` or `NO NET TFC` on the glass).
- A receiver that is live with no traffic in range stays drawn: an empty
  sky from a working receiver is a true picture, and the internet is not
  swapped in for it.
- On a change of slot, every `TFCkTGT` is first written -1 (empty), then
  every key is copied from the new slot, each target's fields before its
  `TFCkTGT` and the block counters last. So no target pairs one source's
  identity with the other's fields, the slot commit rule of pyEfis
  `docs/fix_dynamic_list_spec.md` 2.6. While a slot is in use each write is
  copied as it comes, in the writer's own order.

A database without the slot keys turns the select off with an error that
names them, and each source refuses its slot the same way. A compute config
with no traffic select is a start-up error too: an installation that edited
`compute.yaml` before this change keeps its own file (the gateway writes the
new one beside it as `compute.yaml.dist`). Its sources would then fill slots
that nothing copies. compute names the missing select, `TFCUSED`, and
`POSUSED` likewise for position.

## What the pilot sees

The traffic picture changes source and the label changes with it: a `TFC
(NET)` legend box at the map's bottom right while the internet is drawn, and
none for a receiver (pyEfis TFCNET3, pyEfis#978).
There is no CAS message for the change. The label is the annunciation, as the
TFCNET1 brief proposed ("the pilot sees which one is drawn"). A CAS line
would be one entry in `connections/cas.yaml` on `changed: TFCUSED`, as
`POSCHG` is for position, if Bill wants one.

## The writer register

The slot keys are `kind: slot` in `src/fixgw/database/writers.yaml`: one
writer per slot, by configuration, granted to `TRAFFIC_WRITERS` (`stratux`,
`tfcnet`; `demo` the sim writer) in `tools/check_key_writers.py`, the grant
Elon ruled for the `TFC` block (TFCREG1), carried to the slots. The `TFC`
block's keys have one writer, compute, and a selector, `TFCSEL`.
