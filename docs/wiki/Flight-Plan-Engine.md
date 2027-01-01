# Flight Plan Engine

The `flightplan` plugin is FIX-Gateway's GPS navigator. It reads a route from
the database, works out where the aircraft is against it, and writes the
guidance a display or autopilot flies: desired track, cross-track, CDI
deflection and scale, TO/FROM, the active waypoint, distance and time to go. It
reads keys and writes keys like any other plugin, and talks to no other plugin
directly.

It is on in the shipped config (`FLIGHTPLAN: true` in `preferences.yaml`).
Key-by-key reference:
[`doc/flightplan_keys.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/flightplan_keys.md).
Plugin reference:
[`doc/plugins/flightplan.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/flightplan.md).

```
 route editor ──FPL1..100, FPLCOUNT, FPLSEQ──▶ ┌────────────┐ ──FPLCRS, FPLXTK, FPLCDI,──▶ compute select
 (pyEfis)     ──FPLCMD, DTO*─────────────────▶ │ flightplan │    FPLTF, CDISCALE, WP*      (GPSSRC = 0)
 GPS source   ──LAT, LONG, GS, MAGVAR────────▶ └────────────┘ ──FPLMSG, FPLCMDACK───────▶ the editor
```

## Settings

`connections/flightplan.yaml`. The shipped values are the code defaults.

| Option | Default | Meaning |
|---|---|---|
| `state_file` | `flightplan_state.json` in the config directory | where the active plan is saved; `{CONFIG}` expands to the config directory |
| `restore_delay` | `2.0` s | delay before the saved plan is restored at start |
| `rate_hz` | `5` | cap on position-driven guidance updates; `0` or less means no cap |
| `turn_bank_deg` | `15.0` | bank angle that sizes fly-by turns |
| `roll_rate_dps` | the top-level preference `roll_rate_dps`, else `5` | roll-in rate, deg/s, that a fly-by turn's start leads by (see *Fly-by turns*); `0` is no lead. Set it as the preference, which the `guidance` plugin reads too; a value here wins and is logged when it differs |
| `turn_rate_deg_s` | `3.0` | turn rate for hold turns (capped at 25 deg of bank) |
| `terminal_nm` | `30` | ENR/TERM boundary: distance from the departure or destination airport, and the approach arming distance to the MAP |
| `approach_ramp_nm` | `2.0` | the CDI scale ramps from 1.0 to 0.3 nm over this distance before the FAF |
| `alert_s` | `10` | waypoint alert lead time (or 1 nm, whichever is longer) |
| `integrity_key` | `GPS_PROTECTION_HORIZ` | horizontal protection level key, in feet, checked against the HAL; `""` turns it off. An accuracy key named here is read as `stand_in_key` instead, with a warning |
| `stand_in_key` | `GPS_ACCURACY_HORIZ` | horizontal accuracy key, in feet, checked against the HAL while no protection level has been written; `""` turns it off |
| `hal_nm` | `{enr: 2.0, term: 1.0, lnav: 0.3}` | horizontal alert limit per phase |
| `altitude_key` | `ALT` | altitude, in feet, that ends CA, FA and HA legs; `""` means those legs never end |
| `vertical_levels` | `[LNAV/VNAV, LNAV+V]` | the vertical levels the engine may offer (see *Vertical guidance*); `[]` is lateral only |
| `vertical_altitude_key` | `TALT` | geometric MSL altitude, in feet, the vertical path is measured against |
| `vpl_key` | `GPS_PROTECTION_VERT` | vertical protection level key, in feet |
| `procedures_pack` | `""`: `<data root>/procedures/current/procedures.sqlite` | makerplane-data procedures pack the coded vertical path is read from |
| `raim` | see below | RAIM prediction: `pack` (default the updater's `<data root>/gnss/current/gnss.json`), `window_min` (`15`, either side of the ETA), `max_age_days` (`90`), `plan_speed_kt` (`120`, used below 30 kt of groundspeed), `mask_deg` (`5.0`), `baro` (`false`) |

## The route

A route is up to 100 slots. Each slot `FPL<n>` (n = 1..100) is a set of keys,
not one string:

| Key | Type | Meaning |
|---|---|---|
| `FPL<n>ID` | str | waypoint ident |
| `FPL<n>LAT`, `FPL<n>LON` | float | position, degrees |
| `FPL<n>TYPE` | int 0..6 | unknown, airport, VOR, NDB, fix, user, map point |
| `FPL<n>PT` | str | path terminator (leg type), default `TF` |
| `FPL<n>CRS` | float | published course, degrees magnetic (CF, CA, holds, PI) |
| `FPL<n>DST` | float | arc radius or hold/PI leg length, nm |
| `FPL<n>ALT` | str | altitude constraint: `+N` at or above, `-N` at or below, `@N` at, `BLo,Hi` between |
| `FPL<n>SPD` | int | speed constraint, kt |
| `FPL<n>SGI` | int | segment index (see below) |
| `FPL<n>FLAGS` | int | bits: 1 fly-over, 2 IAF, 4 FAF, 8 MAP, 16 MAHP, 32 from a coded procedure |
| `FPL<n>CTRLAT`, `FPL<n>CTRLON` | float | arc centre (RF, AF) |
| `FPL<n>TURN` | str | `L`, `R` or `""`: arc, hold or PI turn direction |
| `FPL<n>TA` | float | written by the engine, not the editor: the fly-by turn distance `d` at this fix, nm (see *Fly-by turns*), so a map can draw the arc; 0 where there is no arc |

`FPLCOUNT` is the number of slots in use and `FPLNAME` the plan's name. A
segment table (`FPLSEGCNT`, then `FPLS<n>KIND`, `ID`, `ENT`, `EXT`, `FIRST`,
`LAST`) groups slots into airways and procedures. A procedure row also
carries its coded ident, transition and runway (`PID`, `TRN`, `RWY`); the
engine keeps and republishes them, and does not fly them.

**The engine reads the route only when `FPLSEQ` changes.** An editor writes
every slot, then increments `FPLSEQ` to commit. The engine checks the whole
route; if it is valid, it loads it and echoes the number in `FPLLDSEQ`. If not,
it keeps the plan it had and writes the reason to `FPLMSG`, for example
`UNSUPP PI KAUS` or `BADRADIUS RF FIX12`.

**An edit keeps the active leg.** If the new route still has the leg being
flown (the same TO fix, after the same FROM fix, on the same path), it stays
active at its new slot, mid-hold included. Inserting a waypoint, an airway,
an approach or a hold ahead of the aircraft does not lose guidance. If the
edit removes or changes that leg, nothing is active until the pilot
activates a leg again, and `FPLMSG` says why: `ACTIVE LEG REMOVED`,
`ACTIVE LEG CHANGED` or `ACTIVE LEG AMBIGUOUS`. A course reversal (a hold or
procedure turn) at the fix ahead can be coded away before its circuit
starts, as pyEfis's Cleared Straight In does, and the leg is kept: the
aircraft reaches the fix on the same line either way.

### Leg types

| Path terminators | How they are flown |
|---|---|
| `IF`, `TF`, `DF` | great circle from the previous point |
| `DF` with `TURN` `L`/`R` | a standard-rate turn that way from where the leg begins, then the great circle to the fix; `FPLTURN` shows the direction during the turn. Flown when the `DF` is sequenced into, or started by `ACT` (from the aircraft, on `TRACK`) with the fix on the coded side, or more than 90 deg off the nose on the other side. With the fix within 90 deg of the nose on the other side, with no good `TRACK`, or with the fix inside the turn's circle, `ACT` is refused and the active leg kept. A `DTO` or a `RESUME` off vectors flies the line, the short way |
| `CF` | the published `CRS` into the fix |
| `RF`, `AF` | constant-radius arc about `CTRLAT`/`CTRLON`, radius `DST`, direction `TURN` (`R` is clockwise) |
| `CA` | the published course until `altitude_key` reaches the constraint |
| `FA` | to the fix, then its course until the altitude is reached |
| `HM`, `HF`, `HA` | holding pattern at the fix: `HM` until the pilot exits, `HF` one circuit, `HA` until the altitude is reached |
| `PI` | procedure turn: 45 degrees off the reciprocal of `CRS` for `DST`, then back inbound |
| `VA`, `VM`, `FM`, `VI` | not flown: the engine suspends and shows phase `VECTORS` |

Any other path terminator rejects the route. An arc needs a turn direction, a
radius above zero and a centre; a hold or PI needs a direction and a leg length;
CA, FA and HA need a readable altitude.

### A plan from an EFB

The `fpl_exchange` plugin (off by default, see [[Plugins]]) takes a Garmin
`.fpl` uploaded from a tablet and posts it as a **pending plan**. It is never
flown and never touches the route slots. It writes up to 100 points
(`FPLIMP<n>ID`, `LAT`, `LON`, `TYPE`), then `FPLIMPCOUNT` and `FPLIMPNAME`,
and increments `FPLIMPSEQ` last. A plan is pending while `FPLIMPSEQ` is above 0
and differs from `FPLIMPDONE`. The editor shows it; on Accept it writes the
points into the route and commits with `FPLSEQ` like any edit, and either way it
writes `FPLIMPDONE` = `FPLIMPSEQ`. The pending plan is not saved across a
restart.

The same page also takes a pasted route string (`KSBA FLOUT5.VTU V485 OHIGH`,
as cleared or as the EFB shows it), unless `route: false`. The gateway parses
none of it: it upper-cases the text, folds white space to single spaces, and
refuses an empty route, a character outside `A-Z`, `0-9`, space, `.` and `/`,
or more than 200 characters. It writes the text to `FPLRTE`, then increments
`FPLRTESEQ`. A route is pending while `FPLRTESEQ` is above 0 and differs from
`FPLRTEDONE`. The editor expands it from its own navdata, so airways and
procedures survive, and on Accept commits it like any edit; either way it
writes `FPLRTEDONE` = `FPLRTESEQ`. A route string never goes on the `FPLIMP*`
keys.

## Commands

The editor drives the engine through `FPLCMD`, a string of the form
`<seq> VERB [arg]`. The verb is case-insensitive. The engine writes `FPLMSG`,
then acknowledges in `FPLCMDACK`: `seq` if the command was accepted, `-seq` if
it was rejected, `-1` if it could not be parsed.

| Command | Effect | Rejected with |
|---|---|---|
| `ACT <k>` | make the leg into slot k active; for k = 1 the leg starts at the present position | `NO PLAN`, `BAD SLOT`, `NO POSITION`; onto a `DF` with a coded turn, `ACT N/A TURNED`, `ACT N/A NO TRACK`, `ACT N/A TOO CLOSE` (see *Leg types*) |
| `DTO <k>` | direct to slot k from the present position | `NO PLAN`, `BAD SLOT`, `NO POSITION` |
| `DTO` | direct to the target staged in `DTOID`, `DTOLAT`, `DTOLON`, `DTOTYPE`. If it matches a slot (same ident, within 0.001 deg) the plan continues from there; otherwise the engine flies direct off-route and keeps the plan loaded | `NO POSITION` |
| `DTOX` | cancel Direct-To and rejoin the plan on the leg nearest the aircraft | `NO PLAN`, `NO POSITION` |
| `SUSP` | stop sequencing and hold the current TO waypoint; cancels a turn in progress | `NO PLAN` |
| `RESUME` | in order: start the missed approach after the MAP; leave a vector leg for the next slot, from the present position (a `TF` or `DF` is flown direct to its fix, a `CF` is intercepted on its coded course; with no next slot it stays suspended and says `NO NEXT LEG`); arm the exit from an `HM` hold (an `HM` in the last slot arms nothing, says `NO NEXT LEG` and keeps holding); otherwise stop suspending | `NO PLAN`; `NO POSITION` off a vector leg |
| `SCALE 0.3`, `1.0`, `2.0`, `AUTO` | set a manual ceiling on the CDI scale, or clear it | `PARSE` |
| `OBS <deg>` | GPS OBS mode: fly this magnetic course to or from the TO waypoint, with no sequencing; again to change the course | `OBS N/A NO WPT`, `NO POSITION`, `FINAL APPROACH`, `HOLD`, `PROC TURN`, `VECTORS`, `NO FIX`, `DATABASE` (an installed `database/flightplan.yaml` from before OBS2); `PARSE` |
| `OBS OFF` | leave OBS: past the fix, go on to the next leg; short of it, keep the OBS course into the fix and sequence there | `NOT IN OBS` |
| `RAIM [<ident> [<utc>]]` | predict RAIM (fault detection) at a waypoint, by default the plan's destination at its ETA; the answer is in `RAIMPRED` (see *RAIM prediction*). Changes nothing flown | `RAIM N/A NO WPT`, `BAD TIME`, `DATABASE` (an installed `database/flightplan.yaml` from before RAIM3) |
| `RULES VFR`, `IFR` | the plan's flight rules, for the fuel reserve (`FPLRULES`). Changes nothing flown | `PARSE` |
| `ALTN <ident> <lat> <lon>`, `ALTN` | the plan's alternate, with the position the panel looked up (the engine has no nav data); a bare `ALTN` removes it. Changes nothing flown | `PARSE`, for a missing or unreadable field or a position off the globe |

In OBS the engine keeps the TO waypoint after passing it, and the TO/FROM flag
works like a VOR's. OBS ends only when the pilot cancels it, or on `ACT`,
`DTO`, `DTOX` or an edit that drops the active leg. `SUSP` and `RESUME` are refused in OBS (`IN OBS`).

## Sequencing

A leg ends when the aircraft passes abeam its fix, or, in a fly-by turn, when it
crosses the bisector of the turn. On each change the engine writes
`SEQ <from> -> <to>` to `FPLMSG`.

The engine never sequences past the last slot or past a slot flagged MAP. When
the aircraft passes the MAP the engine suspends (`FPLSTATE` = 3,
`FPLSUSPMAP` = 1) and waits for `RESUME` to fly the missed approach. A hold in
the last slot keeps circling.

Hold entries follow AIM 5-3-8: teardrop, parallel or direct by the arrival
track, with a 60-second entry leg. The entry is on the bus before the fix:
`FPLHOLDENT` predicts it from the planned track into the fix, and
`FPLHOLDCOMMIT` turns true when the fix is reached. Hold turns use `turn_rate_deg_s`, but never
more than 25 degrees of bank, so the radius grows at higher ground speed.

## Fly-by turns

At a fly-by waypoint the engine starts the turn early, so the aircraft rolls out
on the next leg instead of overshooting it.

- Turn radius `R = GS² / (g · tan(turn_bank_deg))`.
- The arc starts `d = R · tan(Δ/2)` before the fix, where Δ is the course
  change, capped at 5 nm.
- The turn starts earlier by the roll-in lead, `GS · turn_bank_deg /
  (2 · roll_rate_dps)` (0.054 nm at 130 kt, 15 deg and 5 deg/s), never more
  than `d`; until the arc starts the cross-track is still the leg's.
- From the turn start, the desired track and cross-track come from the arc
  joining the two legs, and switch to the next leg at the end of the arc.

There is no anticipation, and the engine sequences abeam the fix instead, when
the waypoint is flagged fly-over, the turn is more than 120 degrees, there is no
next leg, or either leg is an arc, CA/FA, hold or PI. Where the only reason is a
turn of more than 120 degrees, an aircraft that turns back short of the fix never gets abeam it, so
the leg also ends once the distance to the fix has opened 0.05 nm past its
closest approach, if that closest approach was within `d` for the full course
change.

`FPLALERT` goes true before each waypoint: within the turn distance plus
`alert_s` seconds of flight (at least 1 nm).

## Flight phase and CDI scale

`CDISCALE` is the CDI full-scale deflection in nm. `FPLCDI` is
`-FPLXTK / CDISCALE`, clamped to -1..+1, and `FPLXTK` is positive right of
track.

| `FPLPHASE` | When | `CDISCALE` |
|---|---|---|
| `ENR` | en route | 2.0 nm |
| `TERM` | within `terminal_nm` of the departure or destination airport | 1.0 nm |
| `TERM`, approach armed (`FPLAPR` = 1) | an approach is loaded (FAF before MAP), within `terminal_nm` of the MAP, at or before the FAF leg | 1.0 nm |
| `LNAV`, approach active (`FPLAPR` = 2) | on the FAF leg, within `approach_ramp_nm` of the FAF | ramps 1.0 to 0.3 nm |
| `LNAV`, approach active | after the FAF, up to the MAP | 0.3 nm |
| missed approach (`FPLAPR` = 3) | after `RESUME` at the MAP | 2.0 or 1.0 nm, as ENR or TERM |
| `HOLD`, `PTURN`, `VECTORS` | in a hold, a procedure turn, or on a vector leg | — |

A Direct-To to a slot between the FAF and the MAP does not activate approach
scaling. A manual `SCALE` can only tighten the scale, never widen it.

## Integrity and loss of position

Guidance fails, and its outputs are flagged `fail`, when:

- there has never been a position, or `LAT`/`LONG` are more than 2 s old (there
  is no dead reckoning);
- `GPS_FIX_TYPE` is below 3 or flagged fail, or has gone stale after being
  written. A source that never writes it is not checked;
- no leg is active. The course, cross-track, CDI, TO/FROM and the distances
  are then placeholders, flagged `fail`, so the HSI shows its flag and not a
  000 course.

When the `integrity_key` value exceeds the phase's `hal_nm`, `FPLINTEG` goes
false, `FPLPHASE` reads `LOI`, the guidance is flagged `bad`, and an active
approach drops back to armed at 1.0 nm. The key is `GPS_PROTECTION_HORIZ`, the
receiver's horizontal protection level; a written one that is flagged or stops
also fails the gate.
With no protection level, `FPLINTMON` reads false (integrity unmonitored) and
the gate uses the accuracy stand-in, `GPS_ACCURACY_HORIZ`. When that is
missing, stale or turned off too, `FPLINTEG` stays true and `FPLMSG` reads
`NO INTEGRITY DATA` once per activation. The X-Plane plugin writes neither.

## Vertical guidance

On an approach the engine writes an approach service level, and at LNAV/VNAV
or LNAV+V a vertical deviation from the approach's coded vertical angle, read
from the procedures pack (`procedures_pack`).

- `FPLAPRLVL` is `LNAV` on an RNAV (GPS) approach. It is `LNAV/VNAV` where the
  approach authorizes it and the vertical protection level (`vpl_key`) is
  within 50 m, or else `LNAV+V`, advisory, on the coded path. Either needs a
  protection level that has been written and is good, lateral integrity, a
  3-D fix and a good `vertical_altitude_key`, and a level in
  `vertical_levels`. While the approach is armed it shows the best level
  available; it is latched when the approach goes active and held until the
  missed approach or a reload. **No shipped plugin writes
  `GPS_PROTECTION_VERT`, so as shipped an RNAV approach reads `LNAV` and has
  no glidepath.**
- At a vertical level `FPLVMODE` is `GP`, and `FPLVDEV` is the altitude above
  the path. `FPLVDEVFS`, the deviation at full scale, is +/-0.25 x the
  glidepath angle about the glidepath intercept point, clamped between 148 ft
  and 492 ft. `FPLGSI` = `-FPLVDEV / FPLVDEVFS`, clamped to -1..+1.
- After activation a lost input never drops the level: `FPLVFLGC` names the
  cause (1 no 3-D fix, 2 lateral integrity lost, 3 no VPL, 4 VPL over the
  alert limit, 5 altitude input lost, 6 other) and `FPLVDEVV` and `FPLGSV` go
  to 0.

Details: [`doc/vertical_guidance_keys.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/vertical_guidance_keys.md).

## RAIM prediction

The engine predicts whether GPS fault detection (RAIM) will be available,
from the almanac and the satellite outage notices (NANUs) in the `gnss` data
pack. It predicts automatically when a plan is activated, whenever the route
is changed, and when an approach arms: at the destination around its ETA, at
the FAF around its ETA when an approach is loaded, and along the route, where
only a loss of more than 5 minutes counts. If it predicts a loss, `RAIMAUTO`
reads 3 and `FPLMSG` says where: `RAIM NOT AVAILABLE AT FAF ETA`,
`... AT DEST ETA` or `... EN ROUTE >5 MIN`. A prediction is advice only. It
never stops an approach arming or going active; only the live integrity
check does that. Without a pack, or with an almanac more than 90 days old,
the answer is "no data", never "available". Details:
`doc/flightplan_keys.md`, "RAIM prediction (RAIM3)".

## Outputs

| Key | Meaning |
|---|---|
| `FPLSTATE` | 0..4: no plan active, on a leg, direct-to, suspended, OBS |
| `FPLACTLEG`, `FPLACTSEG` | active slot and segment |
| `FPLPHASE`, `FPLAPR`, `FPLINTEG`, `FPLINTMON`, `CDISCALE` | phase, approach state, integrity, integrity monitored (a protection level is read), CDI scale |
| `FPLCRS` | desired track, degrees magnetic |
| `FPLXTK` | cross-track, nm, positive right |
| `FPLCDI` | CDI deflection, -1..+1 |
| `FPLTF` | TO/FROM |
| `WPNAME`, `WPLAT`, `WPLON`, `WPFROM`, `WPNEXT` | TO, FROM and next waypoints |
| `WPDIS`, `WPETE` | distance (nm) and time (s) to the TO waypoint; `WPETE` is bad below 30 kt |
| `FPLREMDIS`, `FPLREMETE`, `FPLSEGREM` | distance and time to the end of the plan, distance to the end of the segment |
| `FPLDESTDIS`, `FPLDESTETE` | distance and time to the destination: the end of the plan, less a loaded missed approach; failed while the missed approach is flown |
| `FPLDESTIDX` | the slot `FPLDESTDIS` measures to; failed with no plan, off-route direct-to, vector leg or missed approach |
| `FPLRULES` | the plan's flight rules: 0 unset, 1 VFR, 2 IFR |
| `FPLALTN`, `FPLALTNLAT`, `FPLALTNLON`, `FPLALTNDIS` | the alternate, its position, and its great-circle distance from the destination slot; `""` and failed with none |
| `FPLALERT` | waypoint alert |
| `FPLTURN` | `L`/`R` while flying the coded turn that opens a `DF` |
| `FPLHOLDSLOT`, `FPLHOLDENT`, `FPLHOLDCOMMIT` | the next hold's slot and its entry (`DIRECT`/`TEARDROP`/`PARALLEL`), predicted before the fix, committed (true) once flown |
| `FPLMSG`, `FPLCMDACK`, `FPLLDSEQ` | messages, command acknowledgement, loaded route number |
| `RAIMPRED`, `RAIMPREDID`, `RAIMPREDT`, `RAIMPREDOUT` | the requested RAIM prediction (0 none, 1 computing, 2 available, 3 unavailable, 4 no data), its waypoint and time, and its first outage |
| `FPLAPRLVL`, `FPLVMODE`, `FPLVDEV`, `FPLVDEVFS`, `FPLVDEVV`, `FPLVFLGC` | approach service level, vertical mode, vertical deviation (ft, positive above the path), its full scale, its validity and the vertical flag cause (see *Vertical guidance*) |
| `FPLGSI`, `FPLGSV` | the internal plan's glidepath deviation (-1..+1, positive below) and its validity, for the `GPSSRC` select |
| `RAIMAUTO`, `RAIMDATAAGE` | the automatic RAIM prediction for the plan, and the age of the almanac it uses in days (failed with no pack) |

## Internal plan or external navigator

`GPSSRC` chooses where GPS guidance comes from: `0` the internal plan, `1` an
external navigator (the [[Navigator Adapter]], the `garmin_gnx375` plugin, or
the X-Plane GPS on the bench). The shipped `compute` config selects:

| Output | `GPSSRC` = 0 | `GPSSRC` = 1 |
|---|---|---|
| `GPSCRS` | `FPLCRS` | `EXTCRS` |
| `GPSCDI` | `FPLCDI` | `EXTCDI` |
| `GPSTF` | `FPLTF` | `EXTTF` |
| `XTRACK` | `FPLXTK` | `EXTXTK` |
| `GPSGSI` | `FPLGSI` | `EXTGSI` |
| `GPSGSV` | `FPLGSV` | `EXTGSV` (`EXTGSF` inverted) |

An external navigator has no active leg while its TO/FROM is off: with
`GPSSRC` = 1, `GPSCRS`, `GPSCDI` and `XTRACK` are failed while `EXTTF` is 0
or failed.

`NAVSRC` = 2 then routes the GPS keys into `COURSE`, `CDI`, `TOFROM`, `GSI`
and `GSV`, which the HSI reads. With `GPSSRC` = 0 the HSI shows a glidepath
only while the engine flies an approach at LNAV/VNAV or LNAV+V (see *Vertical
guidance*); otherwise `FPLGSV` is 0 and it shows none. `GPSBRG`, the GPS bearing pointer, always points at the internal
plan's `WPLAT`/`WPLON`. `state_persist` saves `GPSSRC` across restarts.

## Persistence

The engine saves the plan and its state (active leg, Direct-To, suspend,
manual scale, approach, hold and turn state) to `state_file` whenever they
change, and restores them `restore_delay` seconds after start. A saved plan that
no longer passes the route checks is not loaded; the reason goes to `FPLMSG`.
A route commit, or an `ACT`, `DTO` or `DTOX`, that the engine accepts before
then is newer than the saved plan: the saved plan is not restored and the file is rewritten with what
is flying. A refused commit does not count, and the saved plan is restored.
