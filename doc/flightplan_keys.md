# Flight plan FIX keys (FP1, PA3, PA4, PA13, RS1, TURN3, HOLDENT1, OBS2, EFB4, FPLX4, FPLX6, RAIM3, FUELRING4, VNAV2b, CRSVAR2)

Spec: [fix-gateway#22](https://github.com/billmallard/fix-gateway/issues/22)
(FP1), [fix-gateway#27](https://github.com/billmallard/fix-gateway/issues/27)
(PA3, the leg model), [fix-gateway#28](https://github.com/billmallard/fix-gateway/issues/28)
(PA4, Tier-1 leg types), [fix-gateway#29](https://github.com/billmallard/fix-gateway/issues/29)
(PA13, Tier-2 leg types), [fix-gateway#39](https://github.com/billmallard/fix-gateway/issues/39)
(RS1, the route segment table); `makerplane/briefs/procedures_and_airways_plan.md`
section 3.2 (the maos-workspace repo) -- Bill's decision 1, 2026-09-18 --
and `makerplane/briefs/route_segments_plan.md` sections 3 and 5 -- Bill's
ruling of 2026-10-24 on AER-2091 that airway and procedure segments are
first-class on the bus. PA3
landed the key contract only; PA4 is the first item that actually flies
anything other than an implicit `TF` leg, and the guardrail-1 rejection gate
that this key contract enables. PA13 adds the leg types the brief phased
out of PA4 -- arcs, altitude-terminated legs, holds and procedure turns.
RS1 adds the segment table: which slots are "V27 from GVO to AVOLS", which
are the departure, and so on, so no display has to guess.

One key, one writer, with two documented exceptions. First, after a gateway
restart the engine (FP2) republishes the route block and writes `FPLSEQ`
itself, mirroring `state_persist` restoring `NAVSRC`. It republishes the seq
stored with the route, not a new one, so `FPLSEQ` and `FPLLDSEQ` come back
at the values they held before the restart. Second, `FPLCMD` has two pyEfis
writers, the flight plan editor and the HSI, arbitrated by `seq` (Bill, card
`bc9865d2` on AER-6518, 2026-11-25; see "Command channel").

## Route block

The route crosses the bus as an indexed key block (`f: 100` in
`database/variables.yaml`), the idiom the database already expands (`EGTec`,
`BTNb`). The editor (pyEfis) writes every slot, then `FPLCOUNT`, then bumps
`FPLSEQ` last. Consumers act only on `FPLSEQ` change -- netfix processes one
connection's writes in order, so the block is complete when the counter
lands. `tol: 0` (no staleness auto-flag; these are edited, not streamed).

**PA3 widened the slot from a point to a leg** (a SID/STAR/approach is a
sequence of legs, not a flat list of points): `FPLfROLE` is gone, replaced by
`FPLfFLAGS` plus six new fields. This is a breaking rewrite of FP1's key
spellings, not an addition to them -- Bill lifted the compatibility
constraint (decision 1, 2026-09-18; guardrail 6 struck) because the feature
has no consumers outside dev yet. An ordinary point-to-point route is still
just every slot's `FPLfPT = "TF"` (the default) with the other leg fields at
their zero value -- nothing changes for that case.

| Key | Type | Range | Writer | Meaning |
|---|---|---|---|---|
| `FPL1..100 ID` | str | <=6 chars, uppercase, `""` = empty | editor | Slot ident |
| `FPL1..100 LAT` / `LON` | float | +-90 / +-180 deg | editor | Slot position |
| `FPL1..100 TYPE` | int | 0..6 (0 unknown, 1 airport, 2 VOR, 3 NDB, 4 fix, 5 user, 6 map point) | editor | Slot type |
| `FPL1..100 PT` | str | ARINC 424 2-char path terminator (`TF`/`IF`/`CF`/`DF`/`CA`/`RF`/`AF`/`HM`/...); `"TF"` initial | editor | Path terminator -- geometry this leg flies |
| `FPL1..100 CRS` | float | 0..359.9 deg magnetic | editor | Leg course (`CF`/`CA`/`FC`/`VA`/`VM`/`VI`, and (PA13) the inbound course to the fix for `HM`/`HF`/`HA`. For `PI` (PTURN1) the outbound course of the procedure turn's 45 deg leg, as ARINC 424 codes it: 106 for a charted 106/286) |
| `FPL1..100 DST` | float | 0..999.9 nm | editor | Leg distance. Tier 1: unused by the great-circle terminators. PA13: an `RF`/`AF` arc's radius, a hold's outbound leg length, or (PTURN1) a procedure turn's "remain within" distance from the fix -- all required, never defaulted |
| `FPL1..100 ALT` | str | packed, guide notation: `""` none, `"+3500"` at-or-above, `"-3500"` at-or-below, `"B2900,4000"` between, `"@3500"` at | editor | Altitude constraint. PA13: also the termination test for `CA`/`FA`/`HA` |
| `FPL1..100 SPD` | int | 0..400 kt, 0 = none | editor | Speed constraint |
| `FPL1..100 SGI` | int | 1..`FPLSEGCNT` for a slot in use (0 only past `FPLCOUNT`); database range 0..100 | editor | Index of the segment this slot belongs to (RS1, replaces PA3's `FPLfSEG`) |
| `FPL1..100 FLAGS` | int | bitfield: `0x01` fly-over, `0x02` IAF, `0x04` FAF, `0x08` MAP, `0x10` MAHP, `0x20` from a coded procedure | editor | Leg flags (replaces FP1's `FPLfROLE`) |
| `FPL1..100 CTRLAT` / `CTRLON` | float | +-90 / +-180 deg | editor | Arc center point (PA13, `RF`/`AF` only) |
| `FPL1..100 TURN` | str | `"L"`/`"R"`/`""` | editor | Turn direction (PA13, required for `RF`/`AF`/`HM`/`HF`/`HA`/`PI`). Optional on a `DF` (AER-4541): `L`/`R` is the way the turn onto it is flown; `""`, or `"E"` (ARINC "either"), the short way; any other value is `BADTURN` |
| `FPL1..100 CRSVAR` | str | `""` none, else a decimal in -180..180 deg, positive west like `MAGVAR` (`"6.0"`, `"-15.0"`, `"0.0"`) | editor | The magnetic variation `FPLfCRS` was charted in (CRSVAR2, below). `""`: the course is made true with the live `MAGVAR`, as before the key. Any other text is `BADVAR` |
| `FPL1..100 TA` | float | 0..5 nm | **engine** | Fly-by turn anticipation at this slot's fix (TURN3, below). 0 = no arc |
| `FPLCOUNT` | int | 0..100 | editor | Slots in use |
| `FPLNAME` | str | <=32 chars, no `;` | editor | Route name |
| `FPLSEQ` | int | >=0 | editor (engine on restore) | Commit counter, written last |
| `FPLLDSEQ` | int | >=0, 0 = none loaded | engine | `FPLSEQ` of the route the engine has loaded (PA8). Follows `FPLSEQ` on every accepted commit and on restore; a rejected commit leaves it where it was |

All of the above, and the segment table below, are `tol: 0`, written by the
editor, and republished by the engine on restore -- except `FPLLDSEQ` and
`FPLfTA`, which only the engine writes.

**`FPLfTA`, the fly-by turns (TURN3, AER-5418).** The one engine-written
field of the slot block, so the map can draw the path the needle is
measured from (`makerplane/briefs/flight_plan_plan.md` section 3.3.1, row
2). For each slot it is `d_ta`, the distance before the fix at which the
engine starts the fly-by turn there; the turn's arc is tangent to the leg
into the fix `d_ta` before it and to the leg out `d_ta` past it, so its
radius is `d_ta / tan(delta / 2)` (`engine._fly_by_arc`). The leg in is
measured from the active leg's FROM anchor (`FPLFRLAT`/`LON`) at the
active fix, from the coded course for a `CF`, and from the slot before
otherwise; the leg out runs toward the next slot. The engine decides every
case and a display only draws it:

- **The turn in progress**, from turn start to the arc's end (across the
  bisector, when `FPLACTLEG` has already moved on): the `d_ta` the arc was
  fixed with at turn start, the arc `FPLXTK` is measured from.
- **The active fix before turn start, and every fix ahead**: the `d_ta` at
  the current groundspeed. A prediction; each is fixed when its turn starts.
- **0** for a fix already passed, and wherever the engine does not anticipate
  the turn: a coded fly-over fix, a turn over 120 deg (TURN2), into or out of
  a Tier-2 or vector leg, the last slot and the MAP (which never
  auto-sequence), a course change under 0.5 deg, the active fix while
  suspended, and with no plan leg active (no plan, or an off-route
  direct-to). Also 0 at a groundspeed of 0: on the ground the map shows
  square corners.

Written only where the value moved by 0.01 nm. Because a fix ahead follows
the groundspeed, those rewrites are paced to one a second; a turn appearing
or going away, and a new active leg, are written at once. `tol: 0` like the
rest of the block: it is not rewritten while steady, so a timeout would only
flag a good value old. A display that finds no `FPLfTA` (an older gateway)
draws every turn square, as before the key.

**A rejected commit leaves the refused route on the bus.** The editor's
slots stay where it wrote them while the engine keeps flying the route it
had, so the slot block alone cannot tell a display which route is flown.
`FPLLDSEQ` can: when it differs from `FPLSEQ`, the slots hold a route the
engine refused, and a display draws none of it (procedures brief guardrail
1 on the map, pyEfis #239). A display that finds no `FPLLDSEQ` (an older
gateway) treats the slots as loaded, as before the key existed.

**An accepted commit keeps the active leg if it still has it** (HOLDFIX0,
AER-6165): the same TO fix, after the same FROM fix, on the same path (a
hold or procedure turn not yet begun is on the same path as its plain fix:
NOPT1). The
leg moves to its new slot with its phase and hold state, and `FPLACTLEG`
follows in the same callback. A commit without it drops the activation and
posts `ACTIVE LEG REMOVED`, `ACTIVE LEG CHANGED` or `ACTIVE LEG AMBIGUOUS` to
`FPLMSG`, after `FPLLDSEQ`. The rules are in `doc/plugins/flightplan.md`.

The rare fields a real procedure database carries (`theta`/`rho`/`rnp`/
recommended navaid) are **not** on the wire -- resolved to geometry at load
time by the editor, which has the procedures database open (PA5), rather
than shipped down a ~1 KB netfix frame a hundred times over. PA13 promoted
the arc center and turn direction off that list once Tier 2 needed real
geometry for them, not raw theta/rho.

**PA4 flew four path terminators (plus vectors); PA13 adds the rest of the
recognized set.** `IF`/`TF`/`CF`/`DF` (Tier 1 -- 70% of approach legs, 91% of
SID/STAR legs), `VA`/`VM`/`FM`/`VI` (vector legs -- a SID/STAR problem, never
flown by the box, guardrail 4), and now (PA13, `engine.PT_TIER2`) `RF`/`AF`
arcs, `CA`/`FA` altitude-terminated legs, and `HM`/`HF`/`HA`/`PI` holds and
procedure turns are the complete supported set (`engine.PT_SUPPORTED`).
`IF`/`TF`/`DF` fly the prior slot to this one, the same great circle the
engine has always flown, except a `DF` with a coded turn direction
(AER-4541, below); `CF` and (PA13) `CA` fly the leg's published
`FPLfCRS`, not a bearing derived from the previous slot. `RF`/`AF` fly a real
circular arc around `FPLfCTRLAT`/`CTRLON` at radius `FPLfDST`. `HM`/`HF`/`HA`
fly an AIM entry (direct, teardrop or parallel) and then the racetrack:
two standard-rate half circles and the outbound and inbound legs, the
outbound leg ending at `FPLfDST` along-track from the fix
(fix-gateway#45); `PI` flies the charted 45/180 procedure turn (PTURN1)
inside `FPLfDST` of the fix (both inbound legs use the same course-anchor trick as
`CF`); `FA` flies to its fix
like `DF`, then continues on `FPLfCRS` past it like `CA`. Loading a route
with any other path terminator (still unsupported after PA13: `FC`, the `V`
records other than the four vector types, and a handful more) rejects the
**whole** route: the engine keeps whatever was previously loaded, and
`FPLMSG` gets a reason (see the command channel section below for the exact
format) -- never a silent coercion to `TF`, never a partial load
(guardrail 1). **Guardrail 1 also covers a *recognized* Tier-2 type with
incomplete data** -- an `RF` with no turn direction, an `HM` with no leg
length, a `CA` with no altitude constraint -- rejecting the whole route the
same way (`BADTURN`/`BADRADIUS`/`BADCENTER`/`BADALT`/`BADLEGLEN`) rather than
inventing a value the coded data never carried.

**A coded course is made true with the variation it was charted in
(CRSVAR2, fix-gateway#898).** `FPLfCRS` is magnetic, in the variation the
procedure was charted with, and the live `MAGVAR` at the airplane differs
from it, by more than 2 deg on 609 of the 2,272 CIFP 2613 finals
(makerplane-data#534). On the KHKY ILS RWY 24 the coded 241.0 was charted at
6.0 W. Made true with the live 7.8 W, the final ran 0.11 nm off the line
from TAWBA to the runway. So the editor stages `FPLfCRSVAR`, the charted
variation, on each coded slot. For a leg with a recommended navaid in the
pack, it is that navaid's station declination (`legs.recd_navaid_variation`),
otherwise the airport's (`airport_variation`). The value belongs to the
slot, not to the procedure: a VOR final follows the VOR's declination, not
the airport's (makerplane-data `docs/course_variation.md`). The engine makes
every coded course true with it: a `CF`/`CA`/`FA` course, a hold's inbound
course (the racetrack and the entry it picks), and a `PI` procedure turn's
45 deg leg and the inbound course it comes back on (the `CF` it reads that
course from brings that `CF`'s variation). With `""` it uses the live
`MAGVAR`, exactly as before the key. An older editor, an older pack, a
pilot-built hold and the OBS course all fall in this case: they are in the
live variation. `0.0` is a value, not none: the agonic line's airports are
coded `E0000`. Text that is not a number in -180..180 rejects the whole commit
as `BADVAR <PT> <ident>` (guardrail 1). A commit that gives the active leg
another variation changes its path, as a new course would (HOLDFIX0).

**The HSI may then read a degree or two off the charted course, and that is
right.** The engine's outputs (`FPLCRS` and the keys that follow it, `GPSCRS`
through the `GPSSRC` select) stay true plus the live `MAGVAR`. The guidance
computer and an autopilot take the live `MAGVAR` off again to fly them, so
putting out the charted number would turn the course flown by the
difference and bring the error back. On the KHKY final the HSI reads 242.8
where the chart says 241. The FPL page and the leg line show `FPLfCRS`, the
charted number.

**A `DF`'s coded turn direction (AER-4541).** A `DF` whose `FPLfTURN` is
`L` or `R` starts with a turn that way, from where the leg begins: a circle
tangent to the track the aircraft arrived on (the desired track of the leg
just flown), of a hold turn's radius (standard rate, or 25 deg of bank if
wider) at the groundspeed then, until the tangent from the circle points at
the fix. The rest of the leg is the great circle from that tangent point.
This is the path FAA Order 8260.58D appendix C checks a DF against. While
the turn is flown `FPLCRS` follows the circle's tangent round the coded
side, `FPLXTK`/`FPLCDI` are measured from the circle, `FPLTURN` reads the
direction, and nothing sequences. The fix before such a `DF` gets no fly-by
turn (`FPLfTA` 0): it sequences abeam, and the `DF`'s turn starts there.
The turn starts where the engine knows the arrival track: sequencing into the
`DF` from the leg before it, and `RESUME` at the MAP into a missed approach
that opens with one. `ACT` on a `DF` means the leg before it is done, so it
flies the coded turn too, from the aircraft's position and `TRACK` (the true
ground track) when the command arrives. `ACT` on any `DF` starts it from the
aircraft, never from the slot before it: a `DF` has no FROM fix (FAA-H-8083-16B
p.6-7, "an unspecified track starting from an undefined position"), and after a
`CA` that slot is only a stand-in for where the climb ends. `ACT` flies the
coded turn only when the fix is more than 90 deg off the nose, on the side away
from the coded turn; on the coded side the coded turn is the short way, and is
flown too. Within 90 deg on the away side the aircraft has already turned
toward the fix, and the coded turn would be most of a circle (355 deg with the
fix 5 deg off the nose), so `ACT` is refused with `ACT N/A TURNED`, pointing
the pilot to `DTO`. It is refused the same way with `TRACK` old, bad or absent
(`ACT N/A NO TRACK`), and with the fix inside the turn's circle
(`ACT N/A TOO CLOSE`). A refused `ACT` changes nothing: the leg already active
keeps its guidance, so a coupled autopilot keeps flying it (Bill, AER-6294).
The 90 deg comes from no source; it is his ruling. An `ACT` onto a `DF` with
no turn coded flies the line from the aircraft. The turn's radius comes from
the `GS` of the last update, also when nothing was active.

A `DTO` to a `DF` and a `RESUME` off a vector leg fly the line, the short way,
even with `TRACK` known. Each is a fresh "proceed direct": the line from
present position, as every pilot's guide describes a direct-to, and on vectors
ATC owns the turn. No public source settles which way an off-sequence `DF`
turns; this split is Bill's ruling (AER-6294). A `DF` whose fix lies inside
the turn's circle, where no tangent reaches it, also flies the line; 8260.58D
C-3.a requires a published DF's fix outside it.

## Route segment table (RS1)

A route is an ordered list of segments, and each segment owns a contiguous
run of slots. The legs stay what the engine flies: one leg block, one
sequencer. The segment says where the legs came from and what they are
called. PA3's `FPLfSEG` said a slot belonged to *a* departure but not
*which* segment or where it started and ended, so the FPL page had to keep
airway membership in a display-only tag and re-attach it after every sync
by guessing. That tag was lost on restart, on a second display and on
invert, and the map never had it at all. With the table on the bus, every
reader sees the same segments.

| Key | Type | Range | Tol | Writer | Meaning |
|---|---|---|---|---|---|
| `FPLS1..100 KIND` | int | 0 waypoint, 1 airway, 2 departure, 3 arrival, 4 approach, 5 missed | 0 | editor (engine on restore) | What the segment is |
| `FPLS1..100 ID` | str | <=24 chars, no `;`. `""` for a waypoint row, required for an airway | 0 | editor (engine on restore) | `V27`, `HYDRR6.RW33L`, `RNAV33L.HENER` |
| `FPLS1..100 ENT` | str | equals `FPLfID` of slot `FIRST` | 0 | editor (engine on restore) | Entry fix ident |
| `FPLS1..100 EXT` | str | equals `FPLfID` of slot `LAST` | 0 | editor (engine on restore) | Exit fix ident |
| `FPLS1..100 FIRST` / `LAST` | int | 1..100, `FIRST <= LAST`; `FIRST == LAST` for a waypoint row | 0 | editor (engine on restore) | First and last slot of the segment. Redundant with `FPLfSGI`, so a reader never scans 100 slots, and checked against it |
| `FPLS1..100 PID` | str | `""` unless a procedure row | 0 | editor (engine on restore) | Coded procedure ident (FPLX7): `R30`, `S29`, `FLOUT5` |
| `FPLS1..100 TRN` | str | `""` for none or vectors | 0 | editor (engine on restore) | Coded en-route transition ident (FPLX7): `GVO` |
| `FPLS1..100 RWY` | str | `""` for none | 0 | editor (engine on restore) | Runway (FPLX7): a SID's departure runway, a STAR's runway transition, a straight-in approach's runway, `RW30` |
| `FPLSEGCNT` | int | 0 for an empty route, else 1..`FPLCOUNT` | 0 | editor (engine on restore) | Segments in use |

**Coded procedure idents (FPLX7).** `ID` is a display name, and it cannot
always be turned back into the ident the navdata codes. Approach prefixes
`D` and `S` both read `VORDME`, and names are cut at 24 characters. So on a
departure, arrival, approach or missed row the editor also writes `PID`,
`TRN` and `RWY`, as the navdata codes them. A missed row repeats its
approach's three. Empty means not known: a reader never guesses the code
back from `ID`. The engine reads them on procedure rows only, so a waypoint
or airway row has none, whatever is on the bus. It checks none of them. It
keeps them with the route, persists them, and republishes them on restore.
A database from before FPLX7 has no such keys, and every reader and writer
of them treats that as all three empty. The X-Plane crossfill (below) is
their reader: it sends procedures by these codes, and leaves out a procedure
row without a `PID`.

An editor from before FPLX7 writes six fields a row and leaves these three
alone. Its procedure rows then carry whatever is on the bus: empty after a
start, or the codes of an earlier commit (a downgraded pyEfis, or two heads
on different versions). The crossfill bounds that: it reads the codes on
procedure rows only, and its leg-for-leg check rolls back a procedure whose
legs are not the plan's (`XP NO APP R30`, `XP APP R30 DIFFERS`), so a wrong
procedure never reaches the sim. Release fix-gateway first, then the pyEfis
that writes them.

**Kind 0 is "waypoint", not Direct-To.** It is one waypoint the pilot
entered, flown as a straight leg from the slot before it, exactly as every
slot always has been. A Direct-To is the `DTO` command (below) and never
touches this table. The brief called kind 0 "direct". It was renamed so
nobody reads it as Direct-To; the wire value is unchanged.

**One row per entered waypoint, and the table is as long as the slot block**
(Bill, 2026-10-26). A waypoint row holds exactly one slot. Airways and
procedures are one row per run. A route therefore never needs more rows
than it has slots, so the table is indexed by the slot block's own variable
`f` (`FPLSfKIND` and so on, `database/variables.yaml` `f: 100`). The two
always have the same length by construction: the segment table can never be
the limit, only the slot count can. `tests/test_database.py`
(`test_segment_table_is_exactly_as_long_as_the_slot_block`) fails if the
row counts, or any range that counts slots or segments (`FPLCOUNT`,
`FPLSEGCNT`, `FPLACTLEG`, `FPLACTSEG`, `FPLfSGI`, `FIRST`/`LAST`), stop
agreeing. The slot limit itself stays at 100, the GNX's limit. Raising it is
a separate decision, because a longer route could not be sent to a
certified GNX.

**Writer order.** The editor writes the slots and the table (any order),
then `FPLSEGCNT` and `FPLCOUNT`, then `FPLSEQ` last, as before. Rows past
`FPLSEGCNT` and slots past `FPLCOUNT` are ignored and may hold stale
values. The database clamps an out-of-range write (101 becomes 100) rather
than refusing it, so an out-of-range write produces a clamped value, which
then fails the checks below instead of loading.

**Integrity, checked by the engine on every `FPLSEQ` commit** (and on
restore from its state file), after the leg checks pass. Any failure
rejects the whole commit: the previously loaded plan stays loaded and
active, and `FPLMSG` gets the first failure, in this order:

| `FPLMSG` | Rule |
|---|---|
| `SEGCNT <n>` | `FPLSEGCNT` is 0 for an empty route and 1..`FPLCOUNT` otherwise |
| `SEGSGI <slot> <ident> <sgi>` | Every slot's `FPLfSGI` is 1..`FPLSEGCNT` |
| `SEGNONCONTIG S<k> <ident>` | A segment's slots are one contiguous run (named at the first slot of its second run) |
| `SEGORDER S<k> <ident>` / `SEGORDER S<k> UNUSED` | Segments appear in table order with none skipped: slot 1 is in segment 1, each slot is in the same segment as the one before it or the next one, and the last slot is in segment `FPLSEGCNT` |
| `SEGKIND S<k> <kind>` | `KIND` is 0..5 |
| `SEGRANGE S<k> <first>-<last>` | `FIRST`/`LAST` are exactly the first and last slot whose `FPLfSGI` is k |
| `SEGENT S<k> <ent>` / `SEGEXT S<k> <ext>` | `ENT`/`EXT` equal the `FPLfID` of slot `FIRST`/`LAST` |
| `SEGLEN S<k> <id> <n>` | A waypoint row is exactly 1 slot (`<id>` reads `-`). An airway spans at least 2 slots, its entry and exit fixes |
| `SEGID S<k> <id>` | `ID` is at most 24 chars, empty for a waypoint row, present for an airway |

The entry and exit rule applies to every kind, so a segment's `ENT` is its
own first slot's ident. For a missed approach that is the first missed leg,
not the MAP: the MAP is the last slot of the approach segment, and every
slot belongs to exactly one segment. A slot with an empty ident (a `CA` leg
with no fix) makes a matching `""` entry or exit.

**Example**, the route `KSBA RZS GVO V27 AVOLS KSMX`, where RZS is a
waypoint the pilot entered and V27 is expanded to five fixes (`GVO`, three
en-route fixes, `AVOLS`):

| Slots | `FPLfSGI` | Segment row |
|---|---|---|
| 1 `KSBA` | 1 | `FPLS1`: KIND 0, ID `""`, ENT/EXT `KSBA`, FIRST/LAST 1 |
| 2 `RZS` | 2 | `FPLS2`: KIND 0, ID `""`, ENT/EXT `RZS`, FIRST/LAST 2 |
| 3..7 `GVO` .. `AVOLS` | 3 | `FPLS3`: KIND 1, ID `V27`, ENT `GVO`, EXT `AVOLS`, FIRST 3, LAST 7 |
| 8 `KSMX` | 4 | `FPLS4`: KIND 0, ID `""`, ENT/EXT `KSMX`, FIRST/LAST 8 |

`FPLSEGCNT = 4`. The airway's entry fix is its first slot, so the leg
*into* `GVO` belongs to the airway segment. That is what `FPLACTSEG`
reports while flying it (below).

**Frame budget.** Every key is still one scalar per netfix line. The
largest legal commit (100 slots, each its own waypoint row, every slot
string at its limit) is 2,006 lines and 43.9 KB, of which the segment table
is 600 lines and 11.5 KB. The longest line is 46 bytes, against the
1024-byte receive buffer both netfix ends use. Bill measured the cost of the
100-row table on an x86 workstation with this branch's `database.py` and
netfix server: about 2,000 keys and 1.1 MB, with a full commit over netfix
taking 12 ms. That compares with 1,580 keys, 0.9 MB and 9 ms for a 30-row
table. The Pi 5 is expected to be a few times slower; it hasn't been
measured. FPL keys are not mapped to CAN-FIX, so CAN identifier space is
not a constraint. `tests/plugins/flightplan/test_full_commit_netfix.py`
sends exactly that commit through a real netfix server and checks that the
engine loads all of it. FPLX7's `PID`/`TRN`/`RWY` add at most 300 lines and
6.4 KB to that commit (100 rows, at ARINC 424's 6-character procedure and
5-character transition and runway idents), and no line longer than an `ID`
line. Only procedure rows carry them in practice, and a route holds at most
four.

## Loaded-procedure provenance (block level)

One fact per plan, not copied onto every slot. The procedure idents PA3
also kept here (`FPLDPID`, `FPLSTARID`, `FPLAPRID`) moved into the segment
table in RS1, where each one sits on the segment it names.

| Key | Type | Writer | Meaning |
|---|---|---|---|
| `FPLAPRTYPE` | str | editor | Loaded approach type (ILS/LOC/RNAV/VOR/NDB/GPS...) |
| `FPLDBCYC` | str | editor | Nav database AIRAC cycle the loaded procedure(s) came from, e.g. `"2609"` -- PA9 annunciates when it has expired (guardrail 3: annunciate, never refuse the load) |

## Pending import (EFB4)

A plan received from an EFB as a Garmin `.fpl` (`fpl_exchange`,
`doc/plugins/fpl_exchange.md`), waiting for the pilot. It is never flown and
is never a route slot: the editor shows it, and Accept commits it through
the route block above, as any edit. `tol: 0`, not persisted.

| Key | Type | Range | Writer | Meaning |
|---|---|---|---|---|
| `FPLIMP1..100 ID` | str | `[A-Z0-9]`, 1..12 chars | fpl_exchange | Point ident (a Garmin identifier, which may be longer than `FPLfID`'s 6) |
| `FPLIMP1..100 LAT` / `LON` | float | +-90 / +-180 deg | fpl_exchange | Point position |
| `FPLIMP1..100 TYPE` | int | 1 airport, 2 VOR, 3 NDB, 4 fix, 5 user (as `FPLfTYPE`) | fpl_exchange | Point type |
| `FPLIMPCOUNT` | int | 0..100 | fpl_exchange | Points in use |
| `FPLIMPNAME` | str | `[A-Z0-9 /]`, <=25 chars | fpl_exchange | Route name from the file |
| `FPLIMPSEQ` | int | >=0, 0 = nothing received since start | fpl_exchange | Counter, written last after every point, `FPLIMPCOUNT` and `FPLIMPNAME` |
| `FPLIMPDONE` | int | >=0 | editor | The `FPLIMPSEQ` the pilot has accepted or rejected |

A plan is pending while `FPLIMPSEQ > 0` and `FPLIMPDONE` differs from it. The
editor acts on `FPLIMPSEQ` changing; on Accept it writes the points into the
route block (TF legs, one segment) and commits with `FPLSEQ`, and either way
it then writes `FPLIMPDONE = FPLIMPSEQ`. A newer upload replaces an older
pending plan. Altitudes, speeds, airways and procedures do not cross: the
format carries none of them (`doc/plugins/fpl_exchange.md`, "What crosses").

## Pending route text (RTE2)

An ATC route string pasted on `fpl_exchange`'s page, waiting for the pilot
(`doc/plugins/fpl_exchange.md`, "A route string"). It is text only. The
gateway reads no navdata, so the display expands the string from its own
packs, exactly as a route typed on the FPL page (pyEfis RTE1b), and offers
the result to accept. The pending import above stays points only (ARCH1 2.5):
a route string is never flattened into `FPLIMP*`. `tol: 0`, not persisted.

| Key | Type | Range | Writer | Meaning |
|---|---|---|---|---|
| `FPLRTE` | str | `[A-Z0-9 ./]`, single spaces, 1..200 chars | fpl_exchange | The route as pasted, upper-cased, white space folded to single spaces |
| `FPLRTESEQ` | int | >=0, 0 = nothing received since start | fpl_exchange | Counter, written after `FPLRTE` |
| `FPLRTEDONE` | int | >=0 | editor | The `FPLRTESEQ` the pilot has accepted or rejected |

A route is pending while `FPLRTESEQ > 0` and `FPLRTEDONE` differs from it.
The editor acts on `FPLRTESEQ` changing. It expands `FPLRTE` when the pilot
asks to review it, asks for anything the string leaves open (a runway for a
SID or STAR, one of two places under one ident), and offers the plan. On
Accept it commits the plan through the route block, as any edit; on Reject
it does not. Either way it then writes `FPLRTEDONE = FPLRTESEQ`. Pasting the
same text again bumps the counter, so it is offered again. 200 characters
is the FPL page's own route-entry limit. The character set is what the
route grammar uses, and holds no `;`, which ends a netfix value.

Why a key pair of its own, not `FPLIMPSEQ`: a display that predates RTE2
acts on `FPLIMPSEQ` by reading the `FPLIMP` points, which would still hold
the last `.fpl`, and would offer that stale plan as new.

## Direct-To staging

| Key | Type | Writer | Meaning |
|---|---|---|---|
| `DTOID` | str | editor | Staged target ident |
| `DTOLAT` / `DTOLON` | float | editor | Staged target position |
| `DTOTYPE` | int | editor | Staged target type (same 0..6 as `FPLfTYPE`) |

## Command channel

`FPLCMD` grammar: `"<seq> VERB [arg]"` (Appendix C). `seq` is a positive
integer, and every writer takes it from the bus: one past the highest seq in
the last `FPLCMD` or `FPLCMDACK`. A repeated identical command is still a new
event, and the seq gives its writer an ack to match.

**Two writers (Bill, card `bc9865d2` on AER-6518, 2026-11-25).** `FPLCMD` is
a command channel, not a value: each write is an event and there is no source
for a `select` to choose. pyEfis has two writers, the flight plan editor
(`FixBridge.command`) and the HSI (`_send_fpl_command`, which sends `OBS`
from the CRS knob). Both use the bus rule above and match their ack by seq.
Within one pyEfis process, where reads and writes are serialised, that keeps
`seq` strictly increasing across both writers. Two displays on one gateway
are not covered: each reads and then writes, so both can send the same seq.
A third writer, or a second display commanding the same gateway, needs its
own ruling. The writer check counts pyEfis's modules as one writer, the
panel (roadmap 9.1, ARCHG3b), so `tests/arch/test_key_writers.py` fails when a
fix-gateway module writes `FPLCMD`. It cannot see a third pyEfis writer, nor a
second display, which runs the same modules.
The engine does not check seq order; it acks whatever seq it is sent.
Verbs: `ACT <slot>`, `DTO` (no arg: use the staged `DTO*` keys; with a slot
arg, direct-to that plan waypoint), `DTOX`, `SUSP`, `RESUME`,
`SCALE <0.3|1.0|2.0|AUTO>`, `OBS <deg>`, `OBS OFF` (OBS2), `RAIM [<ident> [<utc>]]`
(RAIM3, the RAIM prediction section below), `RULES VFR|IFR` and
`ALTN [<ident> <lat> <lon>]` (FUELRING4, the flight rules section below). PA3 reserves `PROC`, `PROCX` and `AWY` for
procedure/airway loading (section 3.2) -- this engine does not dispatch them
yet; unknown verbs are rejected (`PARSE`), never ignored.

**`DTOX` with no plan loaded** cancels a bare `DTO` flown with no plan
(state `DIRECT`): there is no leg to rejoin, so navigation drops to `NONE`
and the command is acked. With nothing active it is rejected `NO PLAN`.

**`RESUME` off a vector leg (PA4)** is not the MAP's "sequence to the
MAHP" -- there is no track to rejoin, since the box never flew one. It
activates the *next* slot direct from wherever the aircraft actually is at
the moment of the command (like a `DTO`), posting `"RESUME NAV -> <ident>"`.
With no next slot to join, it posts `"NO NEXT LEG"` and stays suspended --
unlike the MAP's no-MAHP case, there is no extended course to keep flying.

**`RESUME` on a flying `HM` hold (PA13)** means "exit at the next fix
passage", not "un-suspend" -- the hold is actively flown, with live
course/cross-track guidance the whole time (`FPLSTATE` stays `LEG`, not
`SUSP`), so there is nothing to resume into. It posts `"HOLD EXIT ARMED"`
and the aircraft completes the current circuit before sequencing onward.
An `HM` coded as the plan's last slot has nothing to sequence onto: there
`RESUME` posts `"NO NEXT LEG"`, as off a vector leg, arms no exit, and the
hold goes on. A later commit that adds a leg after the hold lets `RESUME` arm
as normal (HOLDFIX4).
`HF` and `PI` never need this -- they exit automatically after one
circuit/turn; `HA` exits automatically once the coded altitude is reached,
to within 20 ft (CALEG1, as `CA`/`FA`; see `doc/plugins/flightplan.md`).

**`OBS <deg>` (OBS2, AER-6084)** enters GPS OBS mode on the TO waypoint
with this magnetic course (0..360, decimals allowed, 360 read as 0), or
changes the course while in OBS. It posts `"OBS <deg>"`. In OBS
(`FPLSTATE = 4`) `FPLCRS` is the course as set, `FPLXTK`/`FPLCDI` measure
from the course line through the TO waypoint, `FPLTF` is TO short of the
line at right angles through the fix and FROM past it, and nothing
sequences: the waypoint is kept past the fix. `WPFROM` reads empty, and
`FPLFRLAT`/`FPLFRLON` are a point on the course line 50 nm behind the fix,
as for a `CF`. The approach does not go active in OBS (normal mode is
required for the final approach course, GNS 430W p.198), so an OBS course
to the FAF stays armed at `TERM` scaling. OBS lasts until `OBS OFF` or any
`ACT`/`DTO`/`DTOX`, or a commit that drops the active leg (HOLDFIX0); it survives a restart. Garmin's
rule (Bill, 2026-11-20, packet AER-6048): Avidyne's automatic exit at the
fix is not built.

It is refused with the reason on `FPLMSG`: `OBS N/A NO WPT` with nothing
active, `OBS N/A NO POSITION`, `OBS N/A FINAL APPROACH` on a leg after the
FAF up to the MAP or on any MAP (the auto-suspend included), `OBS N/A HOLD`
on an `HM`/`HF`/`HA`, `OBS N/A PROC TURN` on a `PI`, `OBS N/A VECTORS` on a
vector leg, and `OBS N/A NO FIX` on a `CA` or an `FA` past its fix. A bad
course is `PARSE`. `SUSP` and `RESUME` are refused in OBS with `IN OBS`.
`OBS N/A DATABASE` (AER-6144) refuses it on every leg when the installed
`database/flightplan.yaml` declares an `FPLSTATE` range that cannot carry 4,
as a file from before OBS2 (`max: 3`) does: the database would clamp 4 to 3
and the display would show SUSP. The engine logs the mismatch at startup,
reports it in its status, and does not restore a saved OBS course onto it.

**`OBS OFF`** leaves OBS (`NOT IN OBS` when not in it). Past the fix
(FROM) it sequences to the next leg at once and posts the `SEQ` trace. Short
of the fix (TO) it keeps the TO waypoint and posts `"OBS OFF"`: the FROM
point stays on the OBS course line, so a `TF` or `DF` flies that course
into the fix and sequences there as usual, while a `CF` returns to its coded
course. At the last waypoint or an off-route Direct-To there is nothing to
sequence to, and the box stays on the fix.

| Key | Type | Writer | Meaning |
|---|---|---|---|
| `FPLCMD` | str | editor, HSI (seq-arbitrated, card `bc9865d2`) | The command string |
| `FPLCMDACK` | int | engine | `= seq` on success, `-seq` on rejection |
| `FPLMSG` | str | engine | Last message / rejection reason. Commands: `NO PLAN`, `BAD SLOT`, `NO POSITION`, `PARSE`, a sequence trace like `SEQ GVO -> RZS` (or, PA13, `SEQ ALT -> <ident>` when a `CA`/`FA` leg terminates on altitude with no fix of its own), or (PA4, off a vector leg) `RESUME NAV -> <ident>` / `NO NEXT LEG`, or (PA13, on a flying `HM` hold) `HOLD EXIT ARMED`, or `NO NEXT LEG` when that hold is the last slot, or (OBS2) `OBS <deg>` / `OBS OFF` / `NOT IN OBS` / `IN OBS` and the `OBS N/A ...` refusals above, or (AER-6294) `ACT N/A TURNED` / `ACT N/A NO TRACK` / `ACT N/A TOO CLOSE` for an `ACT` onto a coded `DF` whose turn cannot be flown as ruled (the `DF` section), or (RAIM3) `RAIM N/A NO WPT` / `RAIM N/A BAD TIME` / `RAIM N/A DATABASE`, and the automatic prediction's advisories `RAIM NOT AVAILABLE AT FAF ETA` / `... AT DEST ETA` / `... EN ROUTE >5 MIN` (the RAIM prediction section). An accepted commit that drops the active leg (HOLDFIX0): `ACTIVE LEG REMOVED` / `ACTIVE LEG CHANGED` / `ACTIVE LEG AMBIGUOUS`, written after `FPLLDSEQ`. Route loads (PA4/PA13, guardrail 1): `"UNSUPP <PT> <ident>"` for an unrecognized terminator, or `"BADTURN <PT> <ident>"` / `"BADRADIUS <PT> <ident>"` / `"BADCENTER <PT> <ident>"` / `"BADALT <PT> <ident>"` / `"BADLEGLEN <PT> <ident>"` for a recognized Tier-2 type missing the fields its geometry needs, or (CRSVAR2) `"BADVAR <PT> <ident>"` for an `FPLfCRSVAR` that is not a number in -180..180, or (RS1) one of the `SEG...` reasons in the segment table section -- either way the whole route is rejected, not just that leg. A new code needs plain words in pyEfis (`pyefis/flightplan/refusal.py`) first: CI runs pyEfis's `test_refusal.py` against this engine and fails on a code with none (AER-6212) |

## Engine outputs (FP2 writes; `tol: 5000`)

| Key | Type | Range | Meaning |
|---|---|---|---|
| `FPLSTATE` | int | 0 NONE, 1 LEG, 2 DIRECT, 3 SUSP, 4 OBS | Engine state. 4 (OBS2): GPS OBS mode, a pilot course through the TO waypoint (command channel above). An older gateway never writes 4. A new value needs its pyEfis display entry first: CI runs pyEfis's `test_engine_enums.py` against this engine (AER-6293) |
| `FPLSUSPMAP` | int | 0/1 | Suspended at the MAP (G49): 1 only while `FPLSTATE = 3` is the MAP auto-suspend, where `FPLCMD RESUME` flies the missed approach (`FPLAPR` -> 3). 0 for any other state, including a pilot `SUSP` past the MAP (held from before the MAP, or after a missed with no MAHP leg), where RESUME only un-suspends. A display shows "Fly the missed" on 1 and "Resume" otherwise; with the key absent (older gateway) it shows "Resume". The guidance computer's NAV flies the suspend on 1 (GOMISS3). The plugin writes it before `FPLSTATE` as it goes to 1 and after `FPLTF` as it goes to 0 |
| `FPLACTLEG` | int | 0..100 | Slot of the TO waypoint, 0 = none |
| `FPLPHASE` | str | `ENR` / `TERM` / `LNAV` / `LOI` / `VECTORS` / `HOLD` / `PTURN` / `0.30 NM` / `1.00 NM` / `""` | Flight-phase annunciation. `VECTORS` (PA4, guardrail 4) wins over everything else while the active leg is `VA`/`VM`/`FM`/`VI` -- `FPLSTATE` is also forced to `SUSP` and `FPLCRS`/`FPLXTK`/`FPLCDI`/`WPDIS`/`WPETE`/`FPLREMDIS`/`FPLREMETE` all read 0 (the box invents no heading, and no distance to one either). `HOLD` (PA13) shows while flying a published `HM`/`HF`/`HA` circuit, `PTURN` while flying a `PI` procedure turn -- both keep live course/cross-track guidance, unlike `VECTORS`. `HEADING` (MISSHDG1) shows on a coded heading leg in a missed approach, a `VI` or `VA` followed by a `CF` (`doc/plugins/flightplan.md`, "Heading legs"): `FPLSTATE` stays `LEG`, `FPLCRS` is the coded heading, magnetic, and stays good, and `FPLXTK`/`FPLCDI`/`FPLTF`, the distances and the waypoint and FROM positions are flagged `fail` (there is no path, and the slot's position is not a fix). A heading that will not meet its course turns the leg `VECTORS`. The engine writes `FPLTURN` before `FPLPHASE` rises to `HEADING`, and lets it leave `HEADING` only after the next course and cross-track are written; with no `FPLTURN` in the database every heading leg stays `VECTORS` |
| `FPLAPR` | int | 0 none, 1 armed, 2 active, 3 missed | Approach state. A new value needs its pyEfis display entry first: CI runs pyEfis's `test_engine_enums.py` against this engine (AER-6293) |
| `FPLINTEG` | bool | | Integrity gate satisfied for the current phase |
| `FPLINTMON` | bool | | Integrity monitored: the gate reads a protection level (`GPS_PROTECTION_HORIZ`). False while there is none and the gate runs on the accuracy stand-in or on nothing; it restricts nothing (HPL1) |
| `CDISCALE` | float | 0.3..2.0 nm | Full-scale deflection (ramps 1.0 -> 0.3 nm over the 2 nm before the FAF) |
| `FPLCRS` | float | 0..359.9 deg magnetic | Desired track (DTK) |
| `FPLXTK` | float | +-100 nm, positive = right of track | Cross-track error, same sign convention as `XTRACK`. In a fly-by turn, from turn start to the end of the turn's arc, it is measured from that arc (AER-4715) |
| `FPLCDI` | float | -1..+1 | `-FPLXTK / CDISCALE`, clamped -- the sign convention `fixgw.nmea_fix.cdi_from_cross_track` uses for `EXTCDI`, so the HSI needle behaves identically for the internal plan and an external navigator |
| `FPLTF` | int | 0/1/2 | TO/FROM. A `CA`, or an `FA` past its fix, reads TO until its altitude ends it (CATF1) |
| `FPLFRLAT` / `FPLFRLON` | float | deg | FROM point of the active leg (previous waypoint, or the direct-to activation point). Flagged `fail` whenever there is no FROM point (NULLWP1): no plan active, and during failed guidance, where the engine blanks it to 0.0 |
| `WPFROM` / `WPNEXT` | str | <=6 chars | FROM and NEXT waypoint idents |
| `WPDIS` | float | nm | Distance to the TO waypoint |
| `WPETE` | int | s, `bad` when GS < 30 kt | Time to the TO waypoint |
| `FPLREMDIS` / `FPLREMETE` | float / int | nm / s | Remaining distance/time to the end of the plan |
| `FPLDESTDIS` / `FPLDESTETE` | float / int | nm / s | Distance/time to the destination (FUELC5): to the last slot before the first missed-approach segment (`FPLSkKIND` 5) still ahead of the TO slot, or to the end of the plan when there is none. While the TO slot is inside a missed segment the destination is behind, and both keys read 0 flagged `fail` (Bill, AER-8050); they are valid again once the plan points at a destination (the approach re-activated, or a new destination). Otherwise the same flags as `FPLREMDIS` / `FPLREMETE`, `FPLDESTETE` `bad` when GS < 30 kt, and 0 on a vector leg and during failed guidance. One writer, the engine; with the keys absent (a database edited before FUELC5, which the engine logs once) they are not written |
| `FPLACTSEG` | int | 0..100 | Active segment (RS1): `FPLfSGI` of the active TO slot `FPLACTLEG`. 0 with no plan active or on an off-route direct-to. Kept during failed guidance (it is identification, like `FPLACTLEG`). A `DTO` to a fix inside an airway keeps the airway: the engine never rewrites the table, and the remaining slots are still that segment |
| `FPLSEGREM` | float | 0..9999.9 nm | Distance remaining in the active segment (RS1): to the TO fix, then along the plan to the segment's `LAST` slot. 0 with no active segment, on a vector leg, and during failed guidance (flagged `fail`/`bad` with the other distance outputs) |
| `FPLALERT` | bool | | Waypoint sequencing alert (10 s or 1 nm before turn start, whichever is longer; at a fly-by fix the waypoint itself sequences later, at the turn bisector) |
| `FPLTURN` | str | `"L"` / `"R"` / `""` | Commanded turn direction (AER-4541): the coded direction while the engine flies the turn that opens a `DF`, or (MISSHDG1) while a heading leg's coded turn to its heading is owed, `""` otherwise and during failed guidance. On a heading leg it is written before `FPLPHASE` rises to `HEADING`, and the guidance computer requires it there. One writer, the engine. A display annunciates it and never derives it from `FPLfTURN` and the track; with the key absent (older gateway, or a database edited before AER-4541, which the engine logs once) it shows nothing |
| `FPLHOLDSLOT` | int | 0..100 | Slot of the hold `FPLHOLDENT` describes (HOLDENT1): the active slot if it is a hold, else the first hold after it, or the first hold in the plan when none is active (plan loaded but not activated, or an off-route direct-to). 0 = no hold. One writer, the engine |
| `FPLHOLDENT` | str | `"DIRECT"` / `"TEARDROP"` / `"PARALLEL"` / `""` | AIM 5-3-8 entry for the hold at `FPLHOLDSLOT` (HOLDENT1). From the fix on (`FPLHOLDCOMMIT` true) it is the entry the engine is flying. Before the fix it is predicted with the same `hold_entry` call, from the same arrival track the engine will take on reaching the fix: the great circle into the fix of the leg that reaches it (for `TF X` then `HM X`, the `TF`'s leg, from the slot before it; for a hold with its own leg, from the slot before the hold; from a direct-to's activation point). Where that leg's start is not known until the aircraft is there (after a `CA`/`FA` or vector leg, at slot 1, or a `DF` whose coded turn is not yet flown), the line from the aircraft to the fix stands in until it is. `""` with no hold, or with the aircraft over the fix and no planned leg to predict from. Kept through failed guidance, like `FPLACTSEG`. One writer, the engine. A display shows it and never derives an entry from the plan and the track; with the key absent (older gateway, or a database edited before HOLDENT1, which the engine logs once) it shows no entry. A new value needs its pyEfis display entry first: CI runs pyEfis's `test_engine_enums.py` against this engine (AER-6293) |
| `FPLHOLDCOMMIT` | bool | | `FPLHOLDENT` is the entry being flown (HOLDENT1): true from reaching the hold fix until the hold is left (or the plan reloads, or a new activation starts the leg again), false while it is a prediction. A restart mid-hold restores it with the entry from the state file |

`WPLAT`/`WPLON`/`WPNAME` (`database/mavlink.yaml`) are pre-existing keys; the
engine becomes their writer when the `flightplan` plugin is enabled (FP2).
`ifly`/`navigator_adapter`/`mavlink` must stay disabled alongside it -- one
key, one writer. This item only fixes `WPLON`'s range: it was clamped to
+-90 (a latent bug for longitudes past 90 deg), now +-180, matching
longitude's actual domain.

`WPLAT`/`WPLON` are flagged `fail` whenever there is no active TO waypoint
(NULLWP1): no plan active, a vector leg with no TO point, and during failed
guidance, where the engine blanks them to 0.0. The flag says whether there
IS a waypoint; it is not the ownship-position `fail` the distance outputs
carry, since a fix's location does not depend on the GPS. With no plan the
published 0.0/0.0 is a placeholder, and before this flag the compute chain
(`bearing` -> `GPSBRGT` -> `GPSBRG` -> `BRG1`) turned it into a valid bearing
to 0N 0E. `WPNAME`/`WPFROM`/`WPNEXT` read `""` with no waypoint and carry no
flag. Value and flags land in one database write, so a subscriber never sees
the placeholder under the previous cycle's valid flag.

## Vertical guidance (VNAV2b, VNAV2c)

The keys are VNAV2a's, ratified by Bill on 2026-12-23
([`vertical_guidance_keys.md`](vertical_guidance_keys.md), roadmap 9.1
"Vertical guidance outputs"); that document holds their meanings, the
full-scale rule and the flag causes. VNAV2b (fix-gateway#663) builds the two
levels that need only the approach's coded vertical angle, LNAV/VNAV and the
advisory LNAV+V, in `plugins/flightplan/vertical.py`. VNAV2c (fix-gateway#664)
adds LP and LPV from the approach's FAS data block (below, "LP and LPV").

| Key | Type | VNAV2b and VNAV2c write |
|---|---|---|
| `FPLAPRLVL` | str | `LPV`, `LP`, `LNAV/VNAV`, `LNAV+V`, `LNAV` or `""` (never `LP+V`: not built) |
| `FPLVMODE` | str | `GP` on a vertical level while `FPLAPR` is 1 or 2, else `""` |
| `FPLVDEV` | float ft | TALT less the path's altitude at the aircraft's distance along the plan to the MAP; on LPV, the aircraft's height above the FAS glidepath in 3-D, from `GPS_ELLIPSOID_ALT`; positive above |
| `FPLVDEVFS` | float ft | `d tan(0.25 x angle)`, clamped 147.64 (LPV 49.21) to 492.13 ft |
| `FPLVDEVV` | float 0/1 | 1 while `GP` and no cause holds |
| `FPLVFLGC` | int | the first cause that holds, only on a held level |
| `FPLGSI` / `FPLGSV` | float | `-FPLVDEV/FPLVDEVFS` clamped, and `FPLVDEVV`, while `GP`; 0 otherwise |

**Where the path comes from.** The engine reads makerplane-data's
procedures pack itself (CAP-213 section 6), at
`<data root>/procedures/current/procedures.sqlite` or the `procedures_pack`
setting, on every accepted commit and on restore. The route on the bus names
no airport, so the approach is found by the approach segment's `FPLSfPID`,
the plan's `FPLDBCYC`, and the MAP slot's ident and position (within
0.05 nm). The pack's legs from the FAF to the MAP must then equal the slots
one for one. The path is the vertical angle coded on the leg into the MAP,
through the altitude coded at the MAP, which must be a runway fix (its coded
altitude is the threshold plus the threshold crossing height). The levels the
approach authorizes come from the pack's `service_levels` table (CIFP's SBAS
level-of-service continuation). Anything that does not match exactly, a
pack without those columns, or a MAP that is not a runway gives no path, and
`get_status()` names why under "Vertical". A path is never guessed.

**The full scale** (`FPLVDEVFS`) is angular about the GPIP, `d x tan(0.25 x
GPA)` clamped 492.13 ft outer and 147.64 ft inner
([vertical_guidance_keys.md](vertical_guidance_keys.md) section 4), with `d`
measured to the GPIP, `TCH / tan(GPA)` beyond the threshold (AER-9165). The
TCH is the altitude coded at the MAP less the runway leg's
`threshold_elev_ft` (ARINC 424 5.68, makerplane-data AER-9164): 40 ft at
KSSF RW28, which puts its GPIP 763 ft beyond the threshold. A TCH outside
10 to 75 ft, the range a designer may publish (Order 8260.58D para
1-3-1.f(2)(b) and table 1-3-1), is a coding error and is not used; CIFP 2613
has at least four. `get_status()` shows the TCH under "Vertical", or "no TCH: full
scale to the threshold".

**The level.**

- *Offered while armed:* `LNAV/VNAV` when the approach authorizes it, the VPL
  (`GPS_PROTECTION_VERT`) is live and at most 164.04 ft (50 m, AIM 1-1-18.d.1),
  `FPLINTEG` holds, the fix is 3-D and TALT is live. Otherwise `LNAV+V`, on
  an approach with LNAV minima, a coded path and a live VPL of any size.
  Otherwise `LNAV` on an RNAV or GPS approach, `""` on any other.
- *A source with no vertical integrity data gets the lateral level only.* No
  shipped writer has a VPL yet (VNAV4 adds the sim sources), so on every
  bench today `FPLAPRLVL` reads `LNAV` and `FPLVMODE` `""`.
- *Latched* on the first cycle with `FPLAPR` = 2. *Held* while the approach
  stays active, and through a lateral integrity loss on the final segment,
  which drops `FPLAPR` back to 1 (the vertical flag rises with it, cause 2).
  A failed cycle (no position, no 3-D fix) neither latches nor releases.
  *Released* at the missed approach, with no approach armed, when the
  approach is armed for another reason (the pilot re-arms it), or when a
  commit loads a different approach. A restart keeps it (`vlevel_held` in
  the state file).
- `vertical_levels` in `connections/flightplan.yaml` caps the levels offered;
  `[]` is lateral only. The shipped list is `[LPV, LP, LNAV/VNAV, LNAV+V]`;
  an installed copy edited before VNAV2c keeps its own list, so it offers no
  LP or LPV until `LPV` and `LP` are added (the `.dist` beside it has them).

**Not covered.** With no TCH (a pack built before AER-9164, a blank
threshold elevation, or a TCH outside 10 to 75 ft) the full scale measures
`d` to the threshold, as before AER-9165: inside 6.2 nm and outside the
inner clamp the needle is then up to `TCH / tan(GPA) / d` more sensitive
than DO-229's (6.8% at 1.86 nm for a 40 ft TCH on 3.00 deg). The first
packs with the column are those built after makerplane-data AER-9164
reaches `main`. The TCH comes from the coded MAP altitude, not the FAS
block's `tch`, because the path the deviation is measured from runs through
that altitude; LP and LPV, which fly the FAS block, are VNAV2c's. A MAP
that is not at the runway threshold gets no vertical path.

### LP and LPV (VNAV2c)

**The block.** The same lookup that finds the coded path reads the
approach's row in the pack's `fas_blocks` table (makerplane-data AER-5623,
`docs/fas_blocks.md`). It is taken only when exactly one block belongs to
the approach, its runway is the MAP slot's, its LTP lies within 0.05 nm of
the MAP, it is a straight-in LP or LPV block with a plausible angle and
alert limits, and the approach's level-of-service record authorizes its
level. **Its CRC is re-checked on every load** (`plugins/flightplan/fas.py`):
the engine encodes the 288-bit block from the decoded columns it flies, not
from the record's text, and compares the CRC-32Q with the one the FAA
published. A block that fails is refused, named in `get_status()` under
"Vertical" and logged as a warning; the approach then offers what its coded
path offers. makerplane-data checks the same CRC at build, so a failure here
means the pack's columns changed or were decoded at the wrong scale. The
three FAA blocks in makerplane-data's fixture (KSSF R28, PAMR R08-Y with its
off-grid LTP longitude, PAMR R08-Z) re-compute from their columns.

**The gate, while armed.** `LPV` is offered on an LPV block when the HPL
(`GPS_PROTECTION_HORIZ`, live and valid) is at most the block's HAL, the VPL
(`GPS_PROTECTION_VERT`) at most its VAL, `FPLINTEG` holds, the fix is 3-D
and `GPS_ELLIPSOID_ALT` is live. `LP` is offered on an LP block on the HPL
alone. An accuracy stand-in (`GPS_ACCURACY_HORIZ`, `FPLINTMON` false) is
never a protection level, so **a source with no protection level gets no LP
or LPV**. Short of the gate, an LPV approach offers LNAV/VNAV, LNAV+V or LNAV
as before; an LP approach never offers LP below its HAL, and LP is never a
step down from LPV (AIM 5-4-5.m).

**After activation** the level is held, as for the other levels. On a held
LP or LPV level the engine's lateral gate uses the block's HAL in place of
the LNAV HAL (VNAV2a section 3), so an HPL over 40 m raises LOI, drops
`FPLAPR` to 1 on the final (FP2) and, on LPV, flags cause 2. On LPV, a VPL
over the block's VAL flags cause 4, a VPL lost cause 3, a lost
`GPS_ELLIPSOID_ALT` cause 5, and a block that a restart can no longer find
cause 6. LPV never becomes LP or LNAV on its own.

**The deviation.** The block's glidepath is a straight line in space: from
the GPIP, which lies TCH / tan(GPA) beyond the LTP toward the FPAP in the
LTP's local level plane, rising at the GPA in the vertical plane of the
final approach course (LTP to FPAP). The engine measures the aircraft
against it in Earth-centred coordinates on WGS-84: `d` is the horizontal
distance to the GPIP along the course, and `FPLVDEV` the height above the
line at `d`, in the LTP's vertical. Because the line does not follow the
earth, an aircraft on it is `(d - G)^2 / 2R` higher above the ellipsoid than
a flat "threshold + d tan(GPA)" would put it, 13 ft at 4 nm. The LTP height
is above the ellipsoid, so the aircraft's height is `GPS_ELLIPSOID_ALT`
(`fas_altitude_key`), never MSL and never barometric. The deviation needs no
plan distance: it is measured from the aircraft's own position.

**Not covered.** The lateral half of LP and LPV is unchanged: `FPLCDI`
stays linear on `CDISCALE` (0.3 nm on final), where a WAAS navigator scales
it angularly from the block's course width. `LP+V` is not built. The
straight-line reading of the glidepath is this engine's reading of the
block's definition (LTP, FPAP, GPA, TCH, no curvature term); DO-229, which
defines the deviation, is RTCA's and not public. No shipped source writes
`GPS_PROTECTION_HORIZ`/`_VERT` yet, so every bench reads `LNAV` until VNAV4.

## Flight rules and the alternate (FUELRING4)

Spec: [fix-gateway#681](https://github.com/billmallard/fix-gateway/issues/681);
pyEfis `docs/fuel_range_rings.md` sections 3.2 and 7 (FUELRING1), ratified by
Bill on 2026-12-25 (packet AER-8899: the section 7 keys as written). The
reserve the `fuel` plugin applies depends on the flight's rules, and 14 CFR
91.167(a)(2) adds the alternate, so the plan carries both. Nothing the engine
flies reads them.

**`FPLCMD "<seq> RULES VFR|IFR"`** sets `FPLRULES`. The word is read in any
case; anything else is `PARSE` and leaves the rules as they were. There is no
verb back to unset: only clearing the plan does that.

**`FPLCMD "<seq> ALTN <ident> <lat> <lon>"`** sets the alternate. The engine
has no nav data (a direct-to arrives the same way, as `DTOID`/`DTOLAT`/
`DTOLON`), so the panel looks the ident up and sends the position with it:
decimal degrees, north and east positive. A missing field, a number that does
not read, NaN, or a position past +-90 / +-180 is `PARSE`, and the alternate
already set stays. **A bare `ALTN` removes the alternate** (an addition to the
section 7 block, which names no way to remove one short of clearing the plan).

Both are persisted with the plan in the state file and restored with it: a
file from before FUELRING4 restores them unset. **An empty route commit
(`FPLCOUNT` 0) clears both.** An edit, a new route over the old one, or a
rejected commit keeps them: the engine cannot tell a new flight from an edit,
so the panel sends `RULES` and `ALTN` again when it loads another plan.

`FPLDESTIDX` is the slot `FPLDESTDIS` measures to, so a reader finds the
destination's position and ident in that slot's `FPLfLAT`/`FPLfLON`/`FPLfID`.
It is a fact about the plan, not about the aircraft, so it is published with
the plan loaded and not yet activated, and through failed guidance. It fails
where `FPLDESTDIS` measures to no slot: no plan, an off-route direct-to (its
fix is not in the plan), a vector leg (no distance at all) and while the
missed is flown (the destination is behind). `FPLALTNDIS` is the great
circle from that slot to the alternate, and fails with it.

| Key | Type | Units | Meaning |
|---|---|---|---|
| `FPLRULES` | int | 0..2 | 0 unset, 1 VFR, 2 IFR |
| `FPLALTN` | str | | The alternate's ident as sent, `""` for none (no flag) |
| `FPLALTNLAT` / `FPLALTNLON` | float | deg | Its position as sent; 0.0 flagged `fail` with none |
| `FPLALTNDIS` | float | nm | Great circle from the `FPLDESTIDX` slot to the alternate; 0.0 flagged `fail` with no alternate or no destination slot |
| `FPLDESTIDX` | int | slot | The destination slot; 0 flagged `fail` as above |

All five plus `FPLDESTIDX` are written every engine cycle (`tol: 5000`), one
writer, the engine. A database without them (a `database/flightplan.yaml`
edited before FUELRING4) turns them off with one log line, and `RULES` and
`ALTN` are refused `PARSE`, as an engine from before them refuses them.

## GPS guidance source selection

`GPSSRC` (persisted by `state_persist`, the `NAVSRC`/`BRGnSRC` precedent)
lets the internal flight plan and an external navigator be interchangeable
sources for the canonical `GPSCRS`/`GPSCDI`/`GPSTF` that `NAVSRC` in turn
selects into `COURSE`/`CDI`/`TOFROM` for the HSI:

| Key | Type | Range | Writer | Meaning |
|---|---|---|---|---|
| `GPSSRC` | int | 0 = internal plan, 1 = external navigator | pilot (persisted) | GPS guidance source |
| `EXTCRS` | float | 0..359.9 deg magnetic | external navigator plugin | External navigator course |
| `EXTCDI` | float | -1..+1 | external navigator plugin | External navigator course deviation |
| `EXTTF` | int | 0/1/2 | external navigator plugin | External navigator TO/FROM |
| `EXTXTK` | float | +-100 nm, positive = right of track | external navigator plugin | External navigator cross-track error |
| `EXTSEQ` | int | 0 normal, 1 OBS, 2 suspended | external navigator plugin | External navigator sequencing state (OBS2). Not selected into anything: it is for comparing with `FPLSTATE` (1 with 4, 2 with 3) |
| `EXTOBSCRS` | float | 0..359.9 deg magnetic | external navigator plugin | External navigator OBS course (OBS2), for comparing with `FPLCRS` in OBS |
| `GPSCRS` / `GPSCDI` / `GPSTF` | (existing) | | compute `select` on `GPSSRC` | `{FPLCRS,EXTCRS}`, `{FPLCDI,EXTCDI}`, `{FPLTF,EXTTF}` |
| `XTRACK` | (existing) | | compute `select` on `GPSSRC` | `{FPLXTK,EXTXTK}` |
| `EXTGSI` | float | -1..+1, positive = below the glidepath | external navigator plugin | External navigator vertical deviation |
| `EXTGSF` | float | 0/1, 1 = no valid glidepath | external navigator plugin | External navigator glidepath flag |
| `EXTGSV` | float | 0/1 | compute `remap` of `EXTGSF` | External navigator glidepath valid |
| `GPSGSI` / `GPSGSV` | (existing) | | compute `select` on `GPSSRC` | `{FPLGSI, EXTGSI}`, `{FPLGSV, EXTGSV}` (VNAV2b; the constant 0 before it) |

On the bench, `xplane.yaml`'s nav RREF rows now write `EXTCRS`/`EXTCDI`
(previously `GPSCRS`/`GPSCDI` directly) so X-Plane's FMS is the external
navigator. `garmin_gnx375` and `navigator_adapter` write `EXTCRS` (APB
field 8, the leg's desired track, magnetic), `EXTXTK` (RMB cross-track),
`EXTCDI` (`-EXTXTK / cdi_full_scale_nm`) and `EXTTF` (APB perpendicular
passed) too (AER-4473). `xplane.yaml` writes `EXTSEQ` and `EXTOBSCRS` from
X-Plane 12's `gps_sequencing` and `gps_obs_degm` (OBS2). FlightGear's
`fix_fgfs.xml` writes `EXTOBSCRS` from `/instrumentation/gps/selected-course-deg`
but not `EXTSEQ`: its GPS names its mode only as a string, which the generic
protocol cannot carry. NMEA carries no OBS state. Before that they wrote `COURSE`, `CDI` and `XTRACK` directly,
racing compute's `NAVSRC` selects and `xte` for the same keys, and their
`COURSE` was the bearing from the aircraft to the waypoint, not the desired
track.

`XTRACK` is a `GPSSRC` select of `FPLXTK` and `EXTXTK`, exactly like
`GPSCDI`, so the cross-track always comes from the same source as the needle
(AER-4473, accepted by Bill 2026-11-01). It replaced the `xte` compute, which
measured against `WPLAT`/`WPLON` -- the internal plan's waypoint -- even when
`GPSSRC` = 1, and with `GPSSRC` = 0 was a second computation of what the
engine already publishes as `FPLXTK`. X-Plane's rows map no `EXTXTK`, so on
the bench `XTRACK` reads 0 with `GPSSRC` = 1. `GPSBRGT`/`GPSBRG` still use
`WPLAT`/`WPLON`, so with `GPSSRC` = 1 the GPS bearing pointer aims at the
internal plan's waypoint; that is a noted follow-on.

`GPSGSI`/`GPSGSV`, the GPS glidepath, follow `GPSSRC` too (AER-5145,
fix-gateway#137). The internal plan's slot was the constant 0 until VNAV2b
made it the engine's `FPLGSI`/`FPLGSV` (next section): with `GPSSRC` = 0 the
HSI shows the plan's approach glidepath, or none. Before AER-5145, X-Plane's rows wrote `GPSGSI`/`GPSGSF` directly, and the HSI
drew X-Plane's glidepath diamond under the internal plan as though it were
the plan's. X-Plane and FlightGear now write `EXTGSI`/`EXTGSF`; `GPSGSF` is
deprecated and unwritten. `garmin_gnx375` and `navigator_adapter` write no
glidepath, so with them `GSV` stays 0.

## Integrity key for FP2

`FPLINTEG`'s gate (brief section 3.3) reads `GPS_FIX_TYPE` (below a 3-D fix
-> guidance `fail`) and a horizontal bound (above the phase's horizontal
alert limit -> `FPLINTEG = false`), in **feet**, converted to nm against the
HAL table `{enr: 2.0, term: 1.0, lnav: 0.3}`. While an LP or LPV level is
held on an active approach, the HAL is the FAS block's instead (40 m, 0.0216
nm, for every FAA block; AIM 2026-07-09 1-1-18.d.1), VNAV2c (next section
but one).

**Since HPL1 (fix-gateway#317) the bound is a protection level.** Integrity
is a protection level against the alert limit (AC 20-138D Change 2,
appendix 1, PDF p. 169-170, and appendix 2, PDF p. 174), not an accuracy
figure. `integrity_key` defaults to **`GPS_PROTECTION_HORIZ`** (HPL,
`database/ahrs.yaml`), and `stand_in_key` to **`GPS_ACCURACY_HORIZ`** (HFOM):

| `GPS_PROTECTION_HORIZ` | Bound | `FPLINTMON` |
|---|---|---|
| written, live and valid | the HPL | true |
| written, then flagged `bad` or `fail` (the receiver has no protection level) | none: `LOI` | true |
| written, then gone `old` (the writer stopped) | none: `LOI` | true |
| never written this process | `GPS_ACCURACY_HORIZ` if live, else none | false |

`FPLINTMON` false is the standing "integrity unmonitored" annunciation: it
changes no other output (annunciate, never restrict). No writer on `dev` has a
protection level yet, so every source runs on the stand-in today. An installed
`connections/flightplan.yaml` from before HPL1 names `GPS_ACCURACY_HORIZ` as
`integrity_key`; the plugin reads an accuracy key there as the stand-in and
logs a warning, because config seeding never replaces that file. An installed
database without the new keys turns them off the same way.

Both keys' `max` is 100,000 ft (about 16.5 nm), above every HAL, so a
degraded figure -- or one past the max, which clamps to it -- still raises
LOI. The accuracy key's max was 200 ft (0.033 nm) until fix-gateway#52,
which clamped every value below every HAL.

Plugins confirmed to write the stand-in: `mavlink` (`Mav.py`, mm -> ft) and
`gpsd` (`__init__.py`, m -> ft). **Not written by `xplane`** -- the bench's X-Plane
FMS publishes neither `GPS_ACCURACY_HORIZ` nor `GPS_FIX_TYPE`, so on the
bench `FPLINTEG` stays `true` and `FPLMSG` reads `NO INTEGRITY DATA` once per
plan activation, per the brief's "no-accuracy source" rule -- this is
expected bench behaviour, not a defect.

**Altitude key for PA13.** `CA`/`FA` legs and `HA` holds terminate on a live
altitude reading rather than a distance -- never on a guess: with no data,
they simply never end (the same "no data, no invented output" treatment
`FPLINTEG` already gives an unpublished accuracy key). The default
`altitude_key` is **`ALT`** (`database/ahrs.yaml`, Indicated Altitude, feet
-- no unit conversion needed, unlike `GPS_ACCURACY_HORIZ`). X-Plane's FMS
publishes `ALT` on the bench, so this one has a real bench source where
`integrity_key` does not.

**`GPS_FIX_TYPE` scale across sources.** Every writer now uses the key's
documented 0..5 scale (0-1 no fix, 2 2-D, 3 3-D, 4 3-D+DGPS, 5 3-D+RTK), so
the engine's "3 or more" gate means the same thing for each. `gpsd` and
`mavlink` write it natively. The two NMEA writers (`garmin_gnx375` and the
`navigator_adapter` Garmin parser) used to write the raw GGA quality code
(0/1/2), which failed the gate on every valid GNX fix; since AER-4224 they map
GGA quality plus GSA mode (or the GGA satellite count when no GSA is sent)
through `fixgw.nmea_fix.gps_fix_type`. A WAAS fix reads 4.

## RAIM prediction (RAIM3)

Fault-detection (RAIM) availability, predicted from the almanac and NANUs in
makerplane-data's `gnss` pack (RAIM1, `mp-gnss/1`) by the `fixgw.raim` library
(RAIM2). Brief `makerplane/briefs/flight_plan_plan.md` section 3.3.2. The
engine is the one writer of every key below, and no key here is read by the
gate: **a prediction advises, it never changes `FPLAPR` or `FPLINTEG`**. Only
the live gate (`FPLINTEG`, `FPLINTMON`, the integrity section above) restricts.
The prediction covers fault detection only, for TSO-C129-style receivers; LPV
and LNAV/VNAV availability are WAAS NOTAM questions it does not answer. Until
pyEfis FHA open item O12 closes, the display presents every result as advisory
(Bill's ruling on AER-6756, 2026-12-01).

**Requested: `FPLCMD "<seq> RAIM [<ident> [<utc>]]"`.** With no ident, the
plan's destination: an off-route direct-to's fix, else an airport coded after
the MAP, else the MAP, else the last slot. An ident is looked up in the plan
(the first slot of that name from the active leg on), then in the direct-to
staging keys, so an editor can stage any waypoint with its position. With no
time, the waypoint's ETA along the plan (or straight from the aircraft, off
the plan). A time is whole Unix seconds or `YYYY-MM-DDTHH:MM[:SS]Z`. The check
is the window `window_min` either side of that time, at the LNAV HAL (0.3 nm)
for the plan's FAF or MAP and at the terminal HAL (1.0 nm) anywhere else (AC
90-105A 9.3.2(4), "Terminal or approach RAIM ... at the ETA over each airport
checked"). The ack comes at once with `RAIMPRED` = 1 (computing); the answer
follows when the worker thread has it.

**Automatic: on activation (`ACT`, `DTO`, `DTOX`, a restored active plan), on
every accepted route commit, and when an approach arms** (from no approach;
not when LOI drops an active one back). It checks:

| Where | When | HAL |
|---|---|---|
| the destination | its ETA +- `window_min` | terminal, 1.0 nm |
| the FAF, when an approach is loaded | its ETA +- `window_min` | LNAV, 0.3 nm |
| along the remaining plan, every 60 s | from now to the destination ETA | the phase flown there: 2.0 en route, 1.0 within `terminal_nm` of the departure or destination, 0.3 from FAF to MAP |

Along the plan, only a continuous loss **longer than 5 minutes** counts (AC
90-100A 10.a(5); AC 90-105A 9.3.5). The path is the straight lines between
the remaining fixes, through the MAP (the missed approach is not part of the
trip) and on to an airport coded after it. The ETAs use the groundspeed when
it is at least 30 kt and `plan_speed_kt` otherwise (on the ground), from now.
In the synthetic demo5 flight the FAF ETA planned over the departure
runway, 51 minutes before the flown crossing, was 189 s early
(`tests/sim/test_raim3_flight.py`).

An unavailable result posts one advisory on `FPLMSG`, naming the first place
the pilot reaches: `RAIM NOT AVAILABLE EN ROUTE >5 MIN` for a loss that is over
before the FAF and destination windows open, else `RAIM NOT AVAILABLE AT FAF
ETA`, else `RAIM NOT AVAILABLE AT DEST ETA`, else the en-route one. It is
posted once per route commit and message, and again when the approach arms.
It is not posted when the event that started the prediction wrote its own
`FPLMSG` (a dropped active leg, a `SEQ`): `RAIMAUTO` still answers, and an
unread engine message is never overwritten.

**No data is unknown, never available.** With no pack, a pack that does not
read, or an almanac more than `max_age_days` past its time of applicability
at the last time checked, the answer is 4 (no data). It never falls back to an
assumed constellation. `RAIMDATAAGE` says which: failed with no usable pack,
the age when it is stale.

| Key | Type | Range | Meaning |
|---|---|---|---|
| `RAIMPRED` | int | 0..4 | The requested prediction: 0 none, 1 computing, 2 available, 3 unavailable, 4 no data |
| `RAIMPREDID` | str | | The waypoint it is for |
| `RAIMPREDT` | int | Unix s | The time it is centred on: the request's, else the ETA |
| `RAIMPREDOUT` | str | `hh:mmZ-hh:mmZ` | The first outage window in it, `""` if none |
| `RAIMAUTO` | int | 0..4 | The automatic prediction, values as `RAIMPRED`; 0 with no plan |
| `RAIMDATAAGE` | int | days | Days since the almanac's time of applicability, never negative (NAVCEN's is usually a day or two ahead); `fail` with no usable pack. Recomputed every minute |

All `tol: 0`: each holds its last answer until the next one. An installed
database without them turns RAIM off with one log line, and `FPLCMD RAIM` is
refused with `RAIM N/A DATABASE`.

The pack is `<data root>/gnss/current/gnss.json` (`fixgw.data_root`: `root:`
in the updater's `~/.makerplane/pyefis/data.yaml`, else `~/makerplane-data`),
or the plugin's `raim: pack:`. It is re-read when the file `current` resolves
to changes. The library defaults apply: the DO-208 baseline (sigma 33.3 m,
Pfa 1/15000, Pmd 1e-3), a 5 deg mask, no baro aiding unless `raim: baro:`.

## X-Plane crossfill (FPLX4)

The loaded plan sent to X-Plane's navigator by the `xplane` plugin's crossfill
adapter, through the in-sim plugin `xplane-fpl-bridge`
(`doc/plugins/xplane.rst`, "crossfill"; brief FPLX1,
`makerplane/briefs/xplane_fpl_sync.md` sections 7 and 8). It reads the loaded
plan through `fpl.loaded_plan` (the reader `fpl_exchange` uses, so the same
`FPLLDSEQ == FPLSEQ` rule applies) and sends each new `FPLLDSEQ`.

| Key | Type | Range | Writer | Meaning |
|---|---|---|---|---|
| `XFILL` | int | 0 off, 1 send, 2 both ways; initial 1; persisted by `state_persist` | pilot | The crossfill switch. 2 also takes an edit made in X-Plane into our plan (FPLX6, below) |
| `XFSTAT` | int | 0 no link, 1 in step, 2 syncing, 3 partial, 4 differ; `tol: 3000` | xplane | Rewritten on every heartbeat from the in-sim plugin, so it goes old when X-Plane stops; 0 flagged old once the link is given up |
| `XFMSG` | str | <=32 chars, `""` = nothing to say | xplane | The last crossfill message: `XP SENT 6`, `XP NO APPROACH`, `XP NO FIX BLOSS`, ... |

A crossfill message has its own key rather than `FPLMSG`: `FPLMSG` has one
writer, the engine, and a crossfill message must never overwrite an engine
refusal the pilot has not read.

### X-Plane's plan, for the importer (FPLX6)

With `XFILL` 2, an edit made in X-Plane's navigator crosses back (brief
sections 3.2, 5.5 and 7). The adapter puts X-Plane's plan on the `XFPL`
block, and one pyEfis display, the one configured as the importer, rebuilds
it from its own navdata and commits it through the route block as an ordinary
edit. The route block keeps its one writer, the editor, and the engine sees a
normal commit. The importer answers on `XFACK`.

| Key | Type | Writer | Meaning |
|---|---|---|---|
| `XFfID` | str | xplane | En-route entry *f*: its ident (a user waypoint's whole ident, from X-Plane's entry list; its saved text keeps 5 characters) |
| `XFfTYPE` | int | xplane | Its type, as `FPLfTYPE`: 1 airport, 2 VOR, 3 NDB, 4 fix, 5 user waypoint (an .fms lat/lon entry) |
| `XFfVIA` | str | xplane | The airway it is reached by (`V27`), `""` for direct; the airports have none |
| `XFfLAT`, `XFfLON` | float | xplane | X-Plane's position for it; the importer settles an ident with two places by it |
| `XFDEPRWY`, `XFSID`, `XFSIDTR` | str | xplane | The departure's runway, SID by coded ident, and its transition (`.fms` `DEPRWY`, `SID`, `SIDTRANS`) |
| `XFDESRWY`, `XFSTAR`, `XFSTARTR`, `XFAPP`, `XFAPPTR` | str | xplane | The destination's runway, STAR and its transition, approach and its transition, all by coded ident |
| `XFCYC` | str | xplane | X-Plane's navdata cycle, `""` when its text has none |
| `XFCOUNT` | int | xplane | Entries in the block, the two airports included |
| `XFBASE` | int | xplane | `FPLSEQ` when X-Plane's edit was seen |
| `XFSEQ` | int | xplane | Written last, after every entry, the header, `XFCOUNT` and `XFBASE`; 0 = none since start |
| `XFACK` | int | editor | `XFSEQ` once the importer has committed the plan, `-XFSEQ` when it refuses it (the `FPLCMDACK` idiom). Written after `XFAMSG` |
| `XFAMSG` | str | editor | Why the importer refused (`XP FIX ABCDE NOT IN 2611`), `""` on a commit |

- **What the block holds.** X-Plane's saved `.fms` text names the procedures
  and each entry's airway, and its en-route lines are the plan's own entries;
  a SID's, a STAR's and an approach's legs are not among them (brief 4.7). A
  line after the destination is an off-route direct-to the G1000 appends there,
  not a change of route, and is left out. A text with no en-route lines for a
  plan that has entries (the default 737 FMS saves none) is not offered:
  `XP NO ROUTE IN SAVE`. Not persisted.
- **Not an echo.** An edit is offered only when its content differs from the
  plan we sent: the procedures by name and each en-route entry's ident, type
  and airway (brief 3.3). Positions and procedure legs are each side's own.
- **The whole plan, or none of it.** The importer refuses on any ident it
  cannot find within 0.5 nm of X-Plane's position (1 nm for an airport), any
  airway it does not have between those fixes, and any procedure it cannot
  build by its coded ident. Our plan is unchanged, `XFMSG` repeats the
  importer's reason, and `XFSTAT` reads differ.
- **The glass wins** (brief 3.2). An X-Plane edit that arrives while a commit
  on the glass has not yet reached X-Plane is never offered. One the importer
  finds with `FPLSEQ` past `XFBASE` is refused as `XP EDIT LOST`. Either way
  X-Plane is sent the glass plan (on the ground, FPLX5a), and `XFMSG` keeps
  `XP EDIT LOST` until another plan is sent.
- **At start-up**, on connect or when `XFILL` goes on: a plan our engine has
  loaded is sent; with none, and `XFILL` 2, X-Plane's is offered. The first is
  said either way (`XP SENT 4`, `XP TAKEN 4`).
- **No answer in 15 s** reads `XP NOT TAKEN`: no display is importing. A
  commit the engine then refuses reads `XP EDIT REFUSED`, with the engine's
  reason on `FPLMSG`.

## Divergence from upstream

This fork leads the flight-plan contract (ORG-011, Bill, 2026-10-24:
upstream MakerPlane / CAN-FIX coordination is not a gate). Upstream
`makerplane/FIX-Gateway` has no flight-plan block at all: no
`database/flightplan.yaml`, no `FPL*`/`DTO*`/`GPSSRC`/`EXT*` keys, and no
`f` index variable. Everything in this document is fork-only. The
`WPLAT`/`WPLON`/`WPNAME` keys exist upstream (`database/mavlink.yaml`); the
fork widens `WPLON` to +-180 (above) and makes the engine their writer when
the plugin is enabled.

The specific points a merge with upstream would have to reconcile:

- The `f: 100` index variable in `database/variables.yaml`, which now
  indexes both the slots and the segment table. Upstream could define `f`
  for something else.
- The route block and segment table: `FPLf*` (15 fields, `FPLfTA` the
  engine's), `FPLS1..100` (9 fields, `PID`/`TRN`/`RWY` from FPLX7), `FPLSEGCNT`, `FPLCOUNT`, `FPLNAME`, `FPLSEQ`, `FPLLDSEQ`.
- The pending-import block (EFB4): `FPLIMPf*` (4 fields), `FPLIMPCOUNT`,
  `FPLIMPNAME`, `FPLIMPSEQ`, `FPLIMPDONE`.
- The X-Plane crossfill keys (FPLX4): `XFILL`, `XFSTAT`, `XFMSG`; and
  (FPLX6) the `XFPL` block, `XFf*` (5 fields), its header keys,
  `XFCOUNT`, `XFBASE`, `XFSEQ`, and the importer's `XFACK` and `XFAMSG`.
- The RAIM prediction keys (RAIM3): `RAIMPRED`, `RAIMPREDID`, `RAIMPREDT`,
  `RAIMPREDOUT`, `RAIMAUTO`, `RAIMDATAAGE`, and the `FPLCMD` verb `RAIM`.
- The flight rules and alternate (FUELRING4): `FPLRULES`, `FPLALTN`,
  `FPLALTNLAT`, `FPLALTNLON`, `FPLALTNDIS`, `FPLDESTIDX`, and the `FPLCMD`
  verbs `RULES` and `ALTN`.
- PA3 and RS1 were both breaking changes inside the fork (Bill lifted the
  compatibility constraint, procedures brief section 3.2 and route
  segments brief section 3). There is no upstream version to stay
  compatible with.

Nothing here is relicensed or closed. It is public in the fork under the
existing license and documented in this file.

## Roadmap design record

A "Flight plan" block for `MAOS-DESIGN/docs/AVIONICS_STACK_ROADMAP.md`
section 9.1 is included in this PR's description per the issue's own
allowance ("PR it to the MAOS workspace repo, or list the block text in the
PR for Bill") -- fix-gateway's write boundary does not include the
maos-workspace ops repo.
