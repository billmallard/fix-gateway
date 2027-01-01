# Position source selection (SRC5a)

Design record: MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 9.1,
"Source selection for position, then attitude and air data", ruled by Bill on
2026-12-23 (MAOS-DESIGN #52). Backlog item SRC5a (fix-gateway#313, AER-8764),
capabilities CAP-720 and CAP-201. The letters below are that record's frozen
decisions.

Each position source writes its own numbered slot, and one select copies one
whole slot into the canonical keys, which then have exactly one writer. A
fix's position, height, ground speed, track and quality always come from one
receiver (b).

## The keys

`database/position.yaml`, which the default `database.yaml` includes before
`custom.yaml`.

| Key | Meaning | Writer |
|---|---|---|
| `GPS1LAT` ... `GPS3ELLIPSOID_ALT` | Slot *n*'s copy of each group key, in that key's units, datum and flags | The one source whose config names slot *n* |
| `POSSRC` | 0 automatic; 1-3 pins that slot | The panel or the installation; `state_persist` restores it at boot (e) |
| `POSUSED` | The slot copied to the canonical keys; 0 until one is chosen | compute's position select, on change |

A slot key is the canonical key with `GPS_` dropped and `GPS<n>` in front
(`fixgw.position.slot_key`). The group (`fixgw.position.GROUP`) is `LAT`,
`LONG`, `TALT`, `GS`, `TRACK`, `GPS_FIX_TYPE`, `GPS_ACCURACY_HORIZ`,
`GPS_ACCURACY_VERTICAL`, `GPS_ACCURACY_SPEED`, `GPS_SATS_VISIBLE`,
`GPS_SATS_TRACKED`, `GPS_ELLIPSOID_ALT`, `GPS_PROTECTION_HORIZ` and
`GPS_PROTECTION_VERT`: the position keys and every `GPS_*` qualifier a
source writes. The protection levels joined with their first writers, the
simulator sources (VNAV4, fix-gateway#277), which report them as a WAAS
receiver would; no receiver plugin writes them yet.

The canonical keys keep their meaning, units and readers. Nothing in the
gateway or in pyEfis reads a slot key except the select.

## The sources

Each source's connection config names its slot with `position_slot`, 1 to 3,
default 1: `gpsd`, `mavlink` (under `options`), `navigator_adapter`,
`garmin_gnx375`, `avionicsduino` and `demo`. `stratux` names one the same
way, with no default: without it, it writes no slot. The AvionicsDuino mapfile names a
position row with `position: LAT`, written to the configured slot; a `fixid:`
naming a group or slot key is refused at load (AVDPOS1). The sims write a slot through their key maps (d):
the shipped `xplane.yaml` and `fix_fgfs.xml` name `GPS1LAT` and the rest, and
naming `GPS2` keys there puts the sim in slot 2.

A map edited before the slots existed still names `LAT`. The xplane and fgfs
plugins write such a row to slot 1 instead and say so once in the log, so an
install keeps its position until its file is updated.

Two sources on one slot would be two writers of every key in it. The first
source to start takes the slot for the process (`fixgw.position.claim_slot`);
another logs an error naming the holder and writes no position. mavlink,
navigator_adapter and avionicsduino keep writing their other keys; gpsd, which writes nothing
else, stops; demo refuses to start.

`stratux` writes its ownship report to the `STX` block
(`database/stratux.yaml`) always, and to a slot only when its config names
one (STXPOS1, fix-gateway#685). It ships without `position_slot`; the
commented line puts it on slot 3, last in the shipped `priority`, so
automatic takes it only while no other receiver is healthy. A report writes
the slot only with a fix: NIC and NACp both 1 to 11 (GDL90 3.5.1.6 Table 10).
NIC 0 or NACp 0 writes `GPSnFIX_TYPE` 0 alone, which makes the slot
unhealthy. Stratux sends NACp 0 without a GPS fix of its own, including the
report it builds from our own ADS-B Out when its GPS is lost. With a fix it
writes `GPSnLAT`, `GPSnLONG`, `GPSnGS`, `GPSnTRACK` (true track only),
`GPSnFIX_TYPE` 2 (GDL90 does not say 2-D or 3-D) and `GPSnACCURACY_HORIZ`
(the NACp code's EPU bound, `gdl90.NACP_EPU_M`, in feet). The 0x0B height is
above the ellipsoid (GDL90 3.8), so it goes to `GPSnELLIPSOID_ALT`; only a
receiver whose ForeFlight ID message sets the MSL bit gets `GPSnTALT`.
Stratux sends the ellipsoid, so a Stratux slot in use leaves `TALT` failed.
Dynon writes no group key: its height is the same field as its `ALT`, which
needs Dynon's serial spec before Dynon can join (SRC5's context).

## The select

One compute `select` with a `group` (`connections/compute.yaml`;
`compute.groupSelect`, an extension of `selectFunction`, (g)).

- `POSSRC` 1-3 pins that slot, healthy or not: the pilot's choice wins over
  automatic, and no slot is ever locked out (c).
- `POSSRC` 0 is automatic. A slot is **healthy** while its `LAT` and `LONG`
  are written and not old, bad or failed and, where it has written a fix
  type, that fix type is 2-D or better and not old, bad or failed.
  Automatic takes the first healthy slot in `priority` order, moves off the
  slot in use as soon as it is unhealthy, and returns to a better slot only
  after that slot has stayed healthy for `settle` seconds (shipped: 10), so a
  flickering receiver cannot make the selection flap.
- With no slot healthy it holds the slot in use. That slot's own flags,
  copied to the canonical keys, already say why (a lost fix reads old or bad,
  and `GPS_FIX_TYPE` shows 0 or 1), so a single-receiver install behaves as
  it did before the select. Before any slot has been chosen it copies
  nothing, and the canonical keys read as never written.
- On a change of slot every group key is copied from the new slot, value
  and flags. A key the new slot has never written fails its canonical key,
  so another receiver's value is never left showing (b). A canonical key
  that has never been written stays unwritten instead, so a reader's
  "never written" substitute still works (`gdl90_out`'s `TALT` for
  `GPS_ELLIPSOID_ALT` and its assumed accuracy). One that no slot wrote,
  only some other client on the bus (a test feed), goes back to unwritten:
  it reads old, with no flag set, and `written` false (FIXLATCH1,
  fix-gateway#714). The expiry of a slot key no source has written is not
  copied either.

A database without the slot keys turns the select off with an error that
names them, and each source refuses its slot the same way. No source writes
the canonical keys directly any more, so there is no silent fallback (the
record's version-skew note).

## The annunciation

Every change of `POSUSED` raises CAS `POSCHG`, an advisory, "GPS SOURCE
CHANGED", latched until acknowledged (`connections/cas.yaml`; the CAS
condition `changed:`). The first choice after a start is not a change.

## The writer register

The slot keys are `kind: slot` in `src/fixgw/database/writers.yaml`: one
writer per slot, by configuration, granted to `SLOT_WRITERS` in
`tools/check_key_writers.py`. Each source's datum, quality and on-loss cells
are under its slot keys. The canonical keys have one writer, compute, and a
selector. `key_writers_baseline.yaml` no longer lists the group, and
`datum_baseline.yaml` counts a slot family under its canonical key, so
`TRACK`'s entry covers `GPS1TRACK` to `GPS3TRACK`.
