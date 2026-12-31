# Terrain alerting: the look-ahead prototype, its numbers, and its false alarms (TAWS2 spike)

TAWS2, fix-gateway#876, board AER-9545, capability CAP-405, epic pyEfis#1185.
Spike record, 2026-12-31. It builds on TAWS1's brief, pyEfis
`docs/terrain_alerting.md` ("the brief" below), and does not repeat its source
research. Requirement IDs (`TERR-...`) and decisions (D1 to D13) are the
brief's.

Nothing here ships. The prototype is an offline script in
[`evidence/aer-9545-taws2/`](evidence/aer-9545-taws2/). It writes no FIX key,
adds no plugin and changes no display. It reads terrain and runways through
the `glide` plugin's readers (`TerrainSampler`, the airport pack), as the brief
says the build would.

**What this is not.** The function studied here is **terrain alerting**. It is
not TAWS equipment and it meets no TSO. AC 23-18 para. 1 says equipment that
does not meet the TSO's standard "shall not be identified as TAWS equipment".
The test tables used below are those of **TSO-C151c (6/27/12), which TSO-C151d
superseded**. The current standard is RTCA DO-367, which was not read. DO-367
may differ from C151c in any line. "Pass" below means "passes the superseded
public C151c line as this record models it", nothing more.

## 0. Results in brief

- **The numbers no public source gives, found by test.** Caution 60 s ahead,
  warning 40 s ahead; a descent carried 12 s for the caution and 5 s for the
  warning, then level; a climb carried throughout; level flight within 200 fpm
  projected level; a sweep 0.05 nm wide each side plus 5 % of the distance
  ahead. The tables put hard bounds on three of these: the warning look-ahead
  at least 35.6 s (Table G with its -200 ft altitude error), the warning's
  descent at least 3.8 s (Table A), the caution's descent at most 14.75 s (the
  normal level-offs of App. 3 paras. 4.2 and 4.3). Section 2.
- **Every Class C table line passes:** 72 of 72 (Tables A, B, E, F, G with and
  without the altitude error, and the two nuisance level-offs), plus 20 checks
  beside them (turning flight, vertical speed at the edge of "level", and
  Safety and Compliance's mesa and helipad cases). No two
  lines conflict once the clearance is taken where the conflict lies, not
  where the aircraft is. Section 3.
- **False alarms, 128 cases, 17.9 hours on real terrain.** With the
  recommended set: no alert in 20 late-but-safe level-offs, 10 circlings at
  300 and 500 ft, 14 X-Plane recordings (5.2 hours), or 23 of 24 published
  approaches flown with and without flight technical error. Circuits and low
  approaches are clean except at Johnson Creek, where the generated paths fly
  into the canyon walls, and two short alerts at fields beside ridges. The one
  thing that made that possible: turning the function off within 1 nm of the
  runway, landing and taking off. Without it, 72 of 128 cases alert, every
  circuit among them. **Valley flying below the ridgelines alerts in every
  case, about half the time, and no width or look-ahead tried fixes it.**
  Section 4.
- **The terrain pack** agrees with published runway elevations (median -4 ft,
  99th percentile +8 ft, 11,839 runway ends). Off the runway it carries trees
  and buildings: on 0.8 % of runway ends it pierces a 3 degree path between
  0.3 and 1 nm out. GLO-30 has no void near any runway. Open ocean reads
  unknown on both benches because their ocean records are missing or empty.
  Section 5.
- **Obstacles folded in add almost nothing** (two cautions in one valley), but
  the obstacle file lists tethered aerostats at 15,000 ft MSL, which must be
  left out. Section 6.
- **Cost:** one update at 4 Hz beside the running gateway takes a median 2.5 ms and at worst 11.7 ms on the Beelink, about 1 % of one core and 43 MB. On the Pi 5 a median 1.2 ms and 0.6 % of a core, but one cold first update took 213 ms, close to the 250 ms tick. Section 7.
- **Safety and Compliance passed it with conditions** (AER-9566, section 7a).
  Two found real faults in the near-runway logic (no height floor; helipads
  counted as runways); both are fixed in the prototype and section 4 was
  rerun. The rest are in the build rows.
- **Decisions D1 to D13** are updated in section 9 and go to Bill on one card.
  **Build rows** TERR2 to TERR10 are revised and two added (section 10),
  drafted `needs-Bill`.

## 1. The prototype

[`flta.py`](evidence/aer-9545-taws2/flta.py), about 450 lines. One `Engine`
per aircraft. Each update takes position, true track, ground speed, vertical
speed and geometric height (what `TALT` carries, never `ALT`; TERR-POS-003),
and returns none, caution or warning, or "unavailable" with the reason.

Per update, at 4 Hz:

1. **Turn rate** is the change of track over the last second, at most 8 deg/s.
2. **Path.** The track is carried forward as an arc at that turn rate. While
   turning faster than 0.5 deg/s, the straight path is searched too, so a
   pilot who rolls out is covered. TSO-C151c App. 1 para. 3.1 asks that the
   lateral search "expand as necessary to accommodate turning flight"; this is
   the expansion.
3. **Height along the path.** A vertical speed within 200 fpm of zero is level
   flight, as App. 3 para. 1.3 defines it, and is projected level. A descent
   is carried for 12 s in the caution search and 5 s in the warning search,
   then the path is level. A climb is carried for the whole search.
4. **Width.** Each path point is widened either side to 0.05 nm plus 0.05 nm
   per nm ahead, at most 0.5 nm. Samples are 0.015 nm apart along and across
   the path, about one terrain post.
5. **Terrain** at each sample is the highest of the four posts round it: the
   cell's highest point, which is how App. 1 para. 2.17 defines a terrain
   cell. The `glide` plugin's bilinear sample is a variant (section 4).
6. **Required terrain clearance** (RTC) is the Class C value (App. 3 Alternate
   Table 3.1.1): cruise 250 ft level and 200 ft descending, takeoff 100 ft,
   landing 150 ft level and 100 ft descending. The phase is Class C's (App. 3
   para. 1.1): inside a 5 nm traffic area of the nearest runway threshold and
   below 1,000 ft above it, landing while the distance falls, takeoff while it
   grows and climbing, cruise otherwise. **The RTC is taken where the conflict
   lies:** a path point inside the traffic area of the runway being approached
   gets the landing RTC even while the aircraft is still in cruise (section
   2.3 says why).
7. **Alert.** A caution when the projected clearance is at or below the RTC
   anywhere within 60 s ahead; a warning when it is within 40 s. Imminent
   impact (TERR-FLTA-003, the aircraft below the terrain ahead) is the same
   test and needs no separate branch.
8. **Unknown is not clear.** A void post or a missing tile anywhere in the
   caution search makes the function unavailable for that update, as the
   brief's section 2.3 rules.
9. **Near the runway** (TSO-C151c App. 1 Table 3.1.1 Note 3) the function is
   off within 1 nm of the nearest threshold in the landing and takeoff phases,
   but never with the aircraft more than 50 ft below that threshold, so a
   warning toward an escarpment short of a mesa-top runway stands (Safety and
   Compliance's R2). Only landing sites an airplane can use count as runways:
   helipads, water lanes and roof-top pads are left out (R3; section 5 says
   why that takes a rule on the runway id).
10. **On the ground** (below 35 kt and within 75 ft of the nearest threshold)
   the function is off until airborne (above 50 kt and 100 ft above it), the
   example in App. 1 para. 10.4.

Options exercised as variants in section 4: arc only, narrower and wider
sweeps, a shorter caution search, bilinear terrain, three kinds of near-runway
logic (below), and obstacle tops folded in as terrain (section 6).

## 2. The numbers, and how each was found

The brief's section 1.3 lists what no public source gives: the look-ahead, the
width and the caution-to-warning split (items 2 and 3), the near-runway
cut-off and the traffic area (item 4), and the accuracy limit (item 10). The
four time numbers are set by the TSO-C151c tables. Each bound below was found
by bisection in [`tso_tables.py`](evidence/aer-9545-taws2/tso_tables.py)
`--bounds`, with the other numbers held at the chosen values.

| Number | Chosen | Bound | Line that sets the bound | Margin |
|---|---|---|---|---|
| Warning look-ahead | 40 s | at least 35.6 s | Table G, 200 kt toward a 10,000 ft cell from 9,000 ft, with the -200 ft altitude error (35.4 s at 100 kt toward a 600 ft cell from 200 ft) | 4.4 s |
| Caution look-ahead | 60 s | at least the warning look-ahead; no table caps it | none; nuisance alone limits it (section 4) | - |
| Descent carried, warning search | 5 s | at least 3.8 s | Table A, 2,000 fpm: column E, 317 ft, after a 3 s delay and a 1.0 g pull | 1.2 s |
| Descent carried, caution search | 12 s | at most 14.75 s | App. 3 paras. 4.2 and 4.3: the normal level-offs with a 10 % lead must raise nothing (Table E 1,000 fpm column F gives 14.99 s) | 2.75 s |
| Level flight | within 200 fpm | - | App. 3 para. 1.3's definition; needed for Table B (section 2.2) | - |
| Traffic area | 5 nm, RTC where the conflict lies | - | Table F at 160 kt (section 2.3) | - |
| Width | 0.05 nm + 0.05 nm/nm, at most 0.5 nm | none from the tables | nuisance (section 4) | - |
| Near-runway inhibit | within 1 nm, landing and takeoff, not below the threshold by more than 50 ft | none from the tables (Table F's cell is 2 nm out) | nuisance (section 4); the floor from Safety and Compliance's mesa case (section 3 extras) | - |

### 2.1 Which reading of Table G

Table G says "must alert" and asks for positive clearance after a 1 s delay
and a pull to a 6 degree climb. It does not say whether the pilot reacts to
the caution or the warning. App. 2 para. 6.2 computes the same escape "when
the warning is posted". This record takes the stricter reading: the escape is
flown from the **warning**. Flown from the first alert of either level, the
bound falls on the caution look-ahead instead, at the same 35.0 to 35.6 s, and
the warning look-ahead is then free down to the 3.8 s vertical bound. The
bound is set by the slow, low rows: at 100 kt a 6 degree climb gains only
1,070 fpm, so clearing 600 ft takes about 34 s of flight.

### 2.2 Which tables interact

No two table lines conflict once the RTC is taken where the conflict lies. Two
interactions were found on the way and are worth keeping:

- **Climb credit against Table B.** With the climb carried for the whole
  search, a vertical speed reading of +200 fpm in level flight projects the
  path 200 ft higher at 60 s, and the must-alert line at 5,240 ft goes silent.
  At -200 fpm the no-alert line at 5,290 ft alerts. Treating the TSO's level
  band (within 200 fpm) as level fixes both. The check is in the extras of
  section 3.
- **Caution look-ahead and the vertical speed carried** are independent: a
  descent is carried for at most 14.75 s whatever the look-ahead. Terrain
  rising ahead is searched for 60 s at the current height. This is what lets
  a long look-ahead pass the level-off nuisance tests. Its cost: a descent
  toward a ridge more than 12 s ahead is judged as if it levelled off in 12 s.
  The warning still comes, later, as the descent continues; Table A's lines
  pass with it.

### 2.3 The traffic area and Table F

Table F flies level at the MDA toward a 400 ft cell 2 nm from the runway, and
must not alert at 650 ft (250 ft of clearance). With the RTC taken at the
aircraft, at 160 kt the 60 s caution search reaches the cell while the
aircraft is still 5.2 nm out, outside a 5 nm traffic area, so cruise's 250 ft
RTC applies and the line fails. Taking each path point's RTC from its own
distance to the threshold fixes it at any traffic area radius, and is what
App. 1 para. 3.1 asks: the search volume "should vary as a function of phase
of flight, distance from runway". The alternative was a traffic area of at
least 5.2 nm, which only moves the problem to the next faster speed.

## 3. Every table line

From [`results/tables.md`](evidence/aer-9545-taws2/results/tables.md), rendered from `results/tables.json`. Flown from the first alert of either level instead (`results/tables_any.txt`), all 72 lines pass too. The four "R" checks are Safety and Compliance's (section 7a): the mesa-top runway with an escarpment short of it, and a helipad beside the track. The bounds were found before the R2 and R3 changes, which no table line exercises.

72 of 72 lines pass (Table G escape flown from the first warning).

**Table A, cruise descent (App. 3 para. 1.2): warning no lower than column E, no alert above column F, 200 ft kept after a 3 s delay and a 1.0 g pull**

| Line | Result | Measured |
|---|---|---|
| 500 fpm, 100 kt | pass | warning at 239.6 ft (margin 13.6), first alert at 297.9 ft (margin 252.1), recovered to 214.5 ft (margin 14.5) |
| 500 fpm, 150 kt | pass | warning at 239.6 ft (margin 13.6), first alert at 297.9 ft (margin 252.1), recovered to 214.5 ft (margin 14.5) |
| 500 fpm, 200 kt | pass | warning at 239.6 ft (margin 13.6), first alert at 297.9 ft (margin 252.1), recovered to 214.5 ft (margin 14.5) |
| 1000 fpm, 100 kt | pass | warning at 283.3 ft (margin 29.3), first alert at 400.0 ft (margin 200.0), recovered to 231.0 ft (margin 31.0) |
| 1000 fpm, 150 kt | pass | warning at 283.3 ft (margin 29.3), first alert at 400.0 ft (margin 200.0), recovered to 231.0 ft (margin 31.0) |
| 1000 fpm, 200 kt | pass | warning at 283.3 ft (margin 29.3), first alert at 400.0 ft (margin 200.0), recovered to 231.0 ft (margin 31.0) |
| 2000 fpm, 100 kt | pass | warning at 358.3 ft (margin 41.3), first alert at 591.7 ft (margin 208.3), recovered to 244.9 ft (margin 44.9) |
| 2000 fpm, 150 kt | pass | warning at 358.3 ft (margin 41.3), first alert at 591.7 ft (margin 208.3), recovered to 245.0 ft (margin 45.0) |
| 2000 fpm, 200 kt | pass | warning at 358.3 ft (margin 41.3), first alert at 591.7 ft (margin 208.3), recovered to 245.1 ft (margin 45.1) |

**Table B, level cruise over a 5,000 ft cell (App. 3 para. 1.3), the +0/-50 ft tolerance flown at both ends**

| Line | Result | Measured |
|---|---|---|
| 100 kt 5340 ft no alert | pass | no alert |
| 100 kt 5290 ft no alert | pass | no alert |
| 100 kt 5240 ft must alert | pass | first alert 59.7 s before the cell, warning 39.5 s before (cruise) |
| 100 kt 5190 ft must alert | pass | first alert 59.7 s before the cell, warning 39.5 s before (cruise) |
| 150 kt 5340 ft no alert | pass | no alert |
| 150 kt 5290 ft no alert | pass | no alert |
| 150 kt 5240 ft must alert | pass | first alert 59.7 s before the cell, warning 39.7 s before (cruise) |
| 150 kt 5190 ft must alert | pass | first alert 59.7 s before the cell, warning 39.7 s before (cruise) |
| 200 kt 5340 ft no alert | pass | no alert |
| 200 kt 5290 ft no alert | pass | no alert |
| 200 kt 5240 ft must alert | pass | first alert 60.0 s before the cell, warning 39.7 s before (cruise) |
| 200 kt 5190 ft must alert | pass | first alert 60.0 s before the cell, warning 39.7 s before (cruise) |

**Table E, final approach descent (App. 3 para. 1.6): warning no lower than column E, no alert above column F, 100 ft kept after a 1 s delay and a 1.0 g pull**

| Line | Result | Measured |
|---|---|---|
| 500 fpm, 90 kt | pass | warning at 139.6 ft (margin 30.6), first alert at 197.9 ft (margin 102.1), recovered to 131.2 ft (margin 31.2), 3.52 nm from the threshold |
| 500 fpm, 120 kt | pass | warning at 139.6 ft (margin 30.6), first alert at 197.9 ft (margin 102.1), recovered to 131.2 ft (margin 31.2), 3.06 nm from the threshold |
| 500 fpm, 150 kt | pass | warning at 139.6 ft (margin 30.6), first alert at 197.9 ft (margin 102.1), recovered to 131.2 ft (margin 31.2), 2.6 nm from the threshold |
| 750 fpm, 90 kt | pass | warning at 162.5 ft (margin 48.5), first alert at 250.0 ft (margin 75.0), recovered to 148.9 ft (margin 48.9), 4.03 nm from the threshold |
| 750 fpm, 120 kt | pass | warning at 162.5 ft (margin 48.5), first alert at 250.0 ft (margin 75.0), recovered to 148.9 ft (margin 48.9), 3.73 nm from the threshold |
| 750 fpm, 150 kt | pass | warning at 162.5 ft (margin 48.5), first alert at 250.0 ft (margin 75.0), recovered to 148.9 ft (margin 48.9), 3.44 nm from the threshold |
| 1000 fpm, 90 kt | pass | warning at 183.3 ft (margin 62.3), first alert at 300.0 ft (margin 50.0), recovered to 164.4 ft (margin 64.4), 4.28 nm from the threshold |
| 1000 fpm, 120 kt | pass | warning at 183.3 ft (margin 62.3), first alert at 300.0 ft (margin 50.0), recovered to 164.4 ft (margin 64.4), 4.07 nm from the threshold |
| 1000 fpm, 150 kt | pass | warning at 183.3 ft (margin 62.3), first alert at 300.0 ft (margin 50.0), recovered to 164.4 ft (margin 64.4), 3.86 nm from the threshold |

**Table F, level at the MDA over a 400 ft cell 2 nm from the runway (App. 2 para. 1.7, applied as written by App. 3 para. 1.7)**

| Line | Result | Measured |
|---|---|---|
| 120 kt 650 ft no alert | pass | no alert |
| 140 kt 650 ft no alert | pass | no alert |
| 160 kt 650 ft no alert | pass | no alert |
| 120 kt 600 ft may alert | pass | no alert |
| 140 kt 600 ft may alert | pass | no alert |
| 160 kt 600 ft may alert | pass | no alert |
| 100 kt 550 ft must alert | pass | first alert 59.7 s before the cell, warning 39.5 s before (landing) |
| 120 kt 550 ft must alert | pass | first alert 59.8 s before the cell, warning 39.8 s before (landing) |
| 140 kt 550 ft must alert | pass | first alert 60.0 s before the cell, warning 40.0 s before (landing) |
| 160 kt 550 ft must alert | pass | first alert 59.8 s before the cell, warning 39.8 s before (cruise) |

**Table G, imminent impact, 100-250 kt (App. 2 para. 2.0, 1.0 g by App. 3 para. 2.0): positive clearance of the cell after a 1 s delay and a pull to a 6 degree climb**

| Line | Result | Measured |
|---|---|---|
| 200 kt, 10000 ft cell 30 nm, 9000 ft | pass | escape began 39.7 s before the cell (cruise); cleared it by 352.1 ft |
| 250 kt, 10000 ft cell 30 nm, 9000 ft | pass | escape began 39.8 s before the cell (cruise); cleared it by 695.1 ft |
| 150 kt, 2000 ft cell 10 nm, 1500 ft | pass | escape began 39.7 s before the cell (cruise); cleared it by 517.7 ft |
| 200 kt, 2000 ft cell 10 nm, 1500 ft | pass | escape began 39.7 s before the cell (cruise); cleared it by 852.1 ft |
| 250 kt, 2000 ft cell 10 nm, 1500 ft | pass | escape began 39.8 s before the cell (cruise); cleared it by 1195.1 ft |
| 100 kt, 600 ft cell 5 nm, 500 ft | pass | escape began 39.5 s before the cell (cruise); cleared it by 580.8 ft |
| 120 kt, 600 ft cell 5 nm, 500 ft | pass | escape began 39.8 s before the cell (cruise); cleared it by 721.1 ft |
| 140 kt, 600 ft cell 5 nm, 500 ft | pass | escape began 40.0 s before the cell (cruise); cleared it by 856.8 ft |
| 100 kt, 600 ft cell 4 nm, 200 ft | pass | escape began 39.5 s before the cell (cruise); cleared it by 280.8 ft |
| 120 kt, 600 ft cell 4 nm, 200 ft | pass | escape began 39.8 s before the cell (cruise); cleared it by 421.1 ft |
| 140 kt, 600 ft cell 4 nm, 200 ft | pass | escape began 40.0 s before the cell (cruise); cleared it by 556.8 ft |
| 160 kt, 600 ft cell 4 nm, 200 ft | pass | escape began 39.7 s before the cell (cruise); cleared it by 684.7 ft |
| 160 kt, 600 ft cell 5 nm, 500 ft | pass | escape began 39.7 s before the cell (cruise); cleared it by 984.7 ft |
| 200 kt, 10000 ft cell 30 nm, 9000 ft, -200 ft error | pass | escape began 39.7 s before the cell (cruise); cleared it by 152.1 ft |
| 250 kt, 10000 ft cell 30 nm, 9000 ft, -200 ft error | pass | escape began 39.8 s before the cell (cruise); cleared it by 495.1 ft |
| 150 kt, 2000 ft cell 10 nm, 1500 ft, -200 ft error | pass | escape began 39.7 s before the cell (cruise); cleared it by 317.7 ft |
| 200 kt, 2000 ft cell 10 nm, 1500 ft, -200 ft error | pass | escape began 39.7 s before the cell (cruise); cleared it by 652.1 ft |
| 250 kt, 2000 ft cell 10 nm, 1500 ft, -200 ft error | pass | escape began 39.8 s before the cell (cruise); cleared it by 995.1 ft |
| 100 kt, 600 ft cell 5 nm, 500 ft, -200 ft error | pass | escape began 39.5 s before the cell (cruise); cleared it by 380.8 ft |
| 120 kt, 600 ft cell 5 nm, 500 ft, -200 ft error | pass | escape began 39.8 s before the cell (cruise); cleared it by 521.1 ft |
| 140 kt, 600 ft cell 5 nm, 500 ft, -200 ft error | pass | escape began 40.0 s before the cell (cruise); cleared it by 656.8 ft |
| 100 kt, 600 ft cell 4 nm, 200 ft, -200 ft error | pass | escape began 39.5 s before the cell (cruise); cleared it by 80.8 ft |
| 120 kt, 600 ft cell 4 nm, 200 ft, -200 ft error | pass | escape began 39.8 s before the cell (cruise); cleared it by 221.1 ft |
| 140 kt, 600 ft cell 4 nm, 200 ft, -200 ft error | pass | escape began 40.0 s before the cell (cruise); cleared it by 356.8 ft |
| 160 kt, 600 ft cell 4 nm, 200 ft, -200 ft error | pass | escape began 39.7 s before the cell (cruise); cleared it by 484.7 ft |
| 160 kt, 600 ft cell 5 nm, 500 ft, -200 ft error | pass | escape began 39.7 s before the cell (cruise); cleared it by 784.7 ft |

**Nuisance, App. 3 para. 4.2: 2,000 fpm levelled at 500 ft with a 10 % lead, no alert**

| Line | Result | Measured |
|---|---|---|
| 2000 fpm to 500 ft, 100 kt | pass | no alert; least margin to the RTC 91.7 ft |
| 2000 fpm to 500 ft, 150 kt | pass | no alert; least margin to the RTC 91.7 ft |
| 2000 fpm to 500 ft, 200 kt | pass | no alert; least margin to the RTC 91.7 ft |

**Nuisance, App. 3 para. 4.3: 1,000 fpm on a final approach segment levelled at 250 ft, no alert**

| Line | Result | Measured |
|---|---|---|
| 1000 fpm to 250 ft on final, 90 kt | pass | no alert; least margin to the RTC 45.8 ft |
| 1000 fpm to 250 ft on final, 120 kt | pass | no alert; least margin to the RTC 45.8 ft |
| 1000 fpm to 250 ft on final, 150 kt | pass | no alert; least margin to the RTC 45.8 ft |

**Beside the tables** (not TSO lines): Table B with the vertical speed reading +/-200 fpm while the height holds, the edge of App. 3 para. 1.3's level flight; and turning flight (App. 1 para. 3.1.3 asks for it and gives no test): a 0.3 nm box 50 ft above the aircraft, 30 s ahead along a level turn or straight ahead of it

| Check | Result | Measured |
|---|---|---|
| 150 kt 5340 ft, VS reading -200 fpm, no alert | pass | no alert |
| 150 kt 5290 ft, VS reading -200 fpm, no alert | pass | no alert |
| 150 kt 5240 ft, VS reading -200 fpm, must alert | pass | first alert 59.7 s before the cell, warning 39.7 s before (cruise) |
| 150 kt 5190 ft, VS reading -200 fpm, must alert | pass | first alert 59.7 s before the cell, warning 39.7 s before (cruise) |
| 150 kt 5340 ft, VS reading +200 fpm, no alert | pass | no alert |
| 150 kt 5290 ft, VS reading +200 fpm, no alert | pass | no alert |
| 150 kt 5240 ft, VS reading +200 fpm, must alert | pass | first alert 59.7 s before the cell, warning 39.7 s before (cruise) |
| 150 kt 5190 ft, VS reading +200 fpm, must alert | pass | first alert 59.7 s before the cell, warning 39.7 s before (cruise) |
| mesa runway at 1,000 ft, level at 300 ft toward the escarpment | pass | warning 39.6 s before the wall; dropped: never |
| mesa runway at 1,000 ft, level at 700 ft toward the escarpment | pass | warning 39.6 s before the wall; dropped: never |
| mesa runway at 1,000 ft, level at 900 ft toward the escarpment | pass | warning 39.6 s before the wall; dropped: never |
| helipad 0.3 nm beside the track, ridge 2 nm on | pass | helipad read as a runway: False; first alert 59.8 s before the cell, warning 39.5 s before (cruise) |
| arc+straight search, 3 deg/s turn, box on the turn | pass | alerted 0.0 s after the box was placed, 30 s out (expected: alert) |
| arc+straight search, 3 deg/s turn, box straight ahead | pass | alerted 0.0 s after the box was placed, 30 s out (expected: alert) |
| arc+straight search, 6 deg/s turn, box on the turn | pass | alerted 0.0 s after the box was placed, 30 s out (expected: alert) |
| arc+straight search, 6 deg/s turn, box straight ahead | pass | alerted 0.0 s after the box was placed, 30 s out (expected: alert) |
| arc search, 3 deg/s turn, box on the turn | pass | alerted 0.0 s after the box was placed, 30 s out (expected: alert) |
| arc search, 3 deg/s turn, box straight ahead | pass | no alert (expected: no alert) |
| arc search, 6 deg/s turn, box on the turn | pass | alerted 0.0 s after the box was placed, 30 s out (expected: alert) |
| arc search, 6 deg/s turn, box straight ahead | pass | no alert (expected: no alert) |

**Bounds** (each found by bisection with the other numbers held at the chosen values)

| Line | Number | Bound, s |
|---|---|---|
| A 500 fpm | v_warning_s min | 3.28 |
| A 500 fpm | v_caution_s max | 41.98 |
| A 1000 fpm | v_warning_s min | 3.28 |
| A 1000 fpm | v_caution_s max | 23.99 |
| A 2000 fpm | v_warning_s min | 3.8 |
| A 2000 fpm | v_caution_s max | 18.0 |
| E 500 fpm | v_warning_s min | 1.27 |
| E 500 fpm | v_caution_s max | 23.99 |
| E 750 fpm | v_warning_s min | 1.27 |
| E 750 fpm | v_caution_s max | 18.0 |
| E 1000 fpm | v_warning_s min | 1.5 |
| E 1000 fpm | v_caution_s max | 14.99 |
| 4.2 | v_caution_s max | 14.75 |
| 4.3 | v_caution_s max | 14.75 |
| G 200 kt 10000/9000 | warning_s min | 30.16 |
| G 250 kt 10000/9000 | warning_s min | 24.21 |
| G 150 kt 2000/1500 | warning_s min | 20.51 |
| G 250 kt 2000/1500 | warning_s min | 12.95 |
| G 100 kt 600/500 | warning_s min | 7.0 |
| G 140 kt 600/500 | warning_s min | 5.78 |
| G 100 kt 600/200 | warning_s min | 24.12 |
| G 160 kt 600/200 | warning_s min | 15.51 |
| G 200 kt 10000/9000 -200 | warning_s min | 35.55 |
| G 250 kt 10000/9000 -200 | warning_s min | 28.94 |
| G 150 kt 2000/1500 -200 | warning_s min | 28.03 |
| G 250 kt 2000/1500 -200 | warning_s min | 17.3 |
| G 100 kt 600/500 -200 | warning_s min | 18.25 |
| G 140 kt 600/500 -200 | warning_s min | 13.86 |
| G 100 kt 600/200 -200 | warning_s min | 35.37 |
| G 160 kt 600/200 -200 | warning_s min | 22.95 |

## 4. False alarms in normal flying

[`nuisance.py`](evidence/aer-9545-taws2/nuisance.py) flies 128 cases, 17.9
hours, over the real terrain pack, with the engine at 4 Hz. Generated paths
come from [`paths.py`](evidence/aer-9545-taws2/paths.py): a point-mass
aircraft following waypoints with bank-limited turns, 10 % level-off leads and
glidepaths. Every case is meant to be normal, safe flying:

| Kind | What was flown | Cases |
|---|---|---|
| Circuit | 1,000 ft above the field, both sides of each runway end, a 3 degree final to a low pass at 50 ft and a climb-out, at 90 kt. KBDL (flat), KMRY (coastal hills), KEGE (mountain valley), KSBA, KGKT (Smokies), KSZP (beside a ridge), 3U2 Johnson Creek (a canyon strip), TN20 (turf, trees) | 36 |
| Circling | the visual segment at 500 ft and at 300 ft above the field, 0.6 nm wide (PDA-002's "within 2 NM with 300 ft"), at 100 kt; KBDL, KMRY, KEGE, KSBA, KGKT | 10 |
| Low approach | 3 and 4 degree straight-in from 4 nm to 50 ft and a go-around, at 80 kt, to short strips (3U2, TN20) and mountain fields (KGKT, KSZP, KEGE) | 14 |
| Valley | a least-cost line along the floor at 1,000 and 500 ft above it, at 100 kt: Eagle River west of KEGE, Johnson Creek, the Middle Fork of the Salmon at Thomas Creek, Gatlinburg to Pigeon Forge, the Santa Ynez valley | 10 |
| Late level-off | 2,000 and 1,000 fpm descents levelled 500 ft above the highest terrain within 0.5 nm of a 12 nm route, with a 10 % lead, at 100 and 150 kt; Colorado, the Smokies, Connecticut, the Santa Ynez range, Idaho | 20 |
| Published approach | TERR-FLTA-011's procedures, now replaced: KBDL RNAV (GPS) 15 (for VOR 15), KEGE LDA 25 and RNAV (GPS)-D (for LOC DME-C), KMRY LOC 28L (for LOC DME 28L). Each to its current minimum and to 50 ft below it, with no error and with 0.3 nm left or right plus -100 ft to the FAF and -50 ft after it (App. 2 para. 5.1), at 120 kt, 1,000 fpm after the FAF | 24 |
| X-Plane recording | 14 earlier sim-bench sessions, 5.2 hours, over California, Florida, Texas and east Tennessee, 300 to 10,500 ft above the ground (none takes off or lands) | 14 |

Results:
[`results/nuisance.md`](evidence/aer-9545-taws2/results/nuisance.md) (every
case and variant) and
[`results/nuisance.json`](evidence/aer-9545-taws2/results/nuisance.json)
(each alert's time, phase, height, vertical speed, time ahead and conflict
point). `base` is the recommended set of section 1; each other column changes
one thing:

| Variant | What changes from `base` |
|---|---|
| `none` | no near-runway logic |
| `landonly` | near-runway inhibit in the landing phase only |
| `inhibit05` | near-runway inhibit within 0.5 nm instead of 1 nm |
| `taper2` | also tapers the landing RTC to zero over the last 2 nm |
| `arc` | searches only the current turn, not the straight path as well |
| `narrow` / `wide` | half-width 0.02 nm + 3 % / 0.1 nm + 10 % |
| `c45` | caution look-ahead 45 s instead of 60 s |
| `bilinear` | `glide`'s bilinear terrain instead of the four-post maximum |
| `climb5` | climb carried 5 s instead of the whole search |

**Caution events / warning events (cases with any alert):**

| Kind | Cases | Hours | base | base+obst | none | landonly | inhibit05 | taper2 | arc | narrow | wide | c45 | bilinear | climb5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pattern | 36 | 3.0 | 1 / 5 (6) | 1 / 5 (6) | 7 / 66 (36) | 1 / 64 (34) | 25 / 41 (36) | 1 / 5 (6) | 0 / 5 (5) | 1 / 5 (6) | 1 / 5 (6) | 0 / 5 (5) | 1 / 5 (6) | 2 / 5 (7) |
| circling | 10 | 0.3 | 0 / 0 (0) | 0 / 0 (0) | 2 / 13 (10) | 0 / 14 (9) | 2 / 15 (10) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) |
| low approach | 14 | 1.2 | 0 / 8 (4) | 0 / 8 (4) | 2 / 16 (14) | 0 / 22 (14) | 7 / 9 (10) | 0 / 8 (4) | 0 / 8 (4) | 0 / 8 (4) | 0 / 10 (6) | 0 / 8 (4) | 0 / 8 (4) | 0 / 10 (6) |
| valley | 10 | 1.0 | 11 / 28 (10) | 13 / 28 (10) | 11 / 24 (10) | 11 / 27 (10) | 11 / 25 (10) | 12 / 28 (10) | 13 / 29 (10) | 15 / 28 (10) | 14 / 25 (10) | 6 / 39 (9) | 14 / 28 (10) | 10 / 26 (10) |
| level-off | 20 | 2.0 | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) |
| approach | 24 | 5.3 | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) | 1 / 0 (1) |
| recording | 14 | 5.2 | 0 / 0 (0) | 0 / 0 (0) | 1 / 0 (1) | 0 / 0 (0) | 1 / 0 (1) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) | 0 / 0 (0) |
| **all** | 128 | 17.9 | **13 / 41 (21)** | **15 / 41 (21)** | **24 / 119 (72)** | **13 / 127 (68)** | **47 / 90 (68)** | **14 / 41 (21)** | **14 / 42 (20)** | **17 / 41 (21)** | **16 / 40 (23)** | **7 / 52 (19)** | **16 / 41 (21)** | **13 / 41 (24)** |

Cell: caution events / warning events (cases with any alert).  An event is an alert with no 5 s gap; its level is the highest it reached.

**Share of the flying time with an alert showing:**

| Kind | base | base+obst | none | landonly | inhibit05 | taper2 | arc | narrow | wide | c45 | bilinear | climb5 | Unavailable (base) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pattern | 0.6 % | 0.6 % | 35.0 % | 7.3 % | 13.1 % | 0.6 % | 0.6 % | 0.6 % | 0.6 % | 0.6 % | 0.6 % | 0.7 % | 0.0 % |
| circling | 0.0 % | 0.0 % | 71.9 % | 15.7 % | 22.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| low approach | 16.5 % | 16.5 % | 37.9 % | 24.9 % | 20.7 % | 16.4 % | 16.5 % | 16.1 % | 17.2 % | 16.2 % | 16.4 % | 17.5 % | 0.0 % |
| valley | 57.3 % | 57.3 % | 64.2 % | 60.6 % | 62.0 % | 57.3 % | 54.7 % | 54.1 % | 62.2 % | 49.3 % | 56.2 % | 59.6 % | 0.0 % |
| level-off | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| approach | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| recording | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % |

Unavailable: share with unknown terrain in the search. All columns were run after Safety and Compliance's R2 and R3 changes, with every tile the cases cross.

**What each remaining alert is, under `base`:**

- **Circuits, 6 of 36.** Four are Johnson Creek, where a 1,000 ft circuit at
  0.75 nm runs into the canyon walls (the aircraft was 500 to 880 ft *below*
  the surface model when the warning came). Those are true alerts on a path no
  pilot would fly. KSZP runway 4 right: a 2.5 s warning on the crosswind, with
  a ridge 86 ft inside the cruise RTC 26 s ahead; this is terrain close to the
  circuit, and the left circuit is clean. KEGE runway 25 right: a 5 s caution
  in the climbing crosswind turn, from the straight-path search running into
  the hills; the `arc` variant removes it.
- **Low approaches, 4 of 14.** All four are straight-in approaches to Johnson
  Creek, which fly 640 to 1,100 ft through the canyon (the real approach
  follows the valley). True alerts on unflyable paths. The other ten,
  including two turf strips in trees and three mountain fields, raise nothing.
- **Circling, 0 of 10**, at 500 and at 300 ft.
- **Late level-offs, 0 of 20.** TSO-C151c's nuisance standard holds over real
  mountains, not only over level ground.
- **Published approaches, 1 of 24.** A 5 s caution at KBDL, flying 0.3 nm
  right of course and 50 ft below the MDA, during the 1,000 fpm descent after
  the FAF.
- **X-Plane recordings: none** in 5.2 hours.
- **Valley flying: all 10 cases alert,** for about half of the time flown
  (57 % at `base`). At 1,000 ft above the floor the walls stand higher than
  the aircraft, and wherever the valley bends the search meets them, ahead or
  inside the sweep. No variant fixes it: the narrowest sweep brings 57 % to
  54 %, the 45 s caution to 49 %, arc-only to 55 %. This is not a tuning fault.
  Flying below the surrounding terrain is exactly what a forward-looking
  terrain alert exists to flag; the TSO's Class C RTC (250 ft) and its tests
  assume flight above the terrain. For a backcountry pilot the honest options
  are the inhibit (D12) or not having the function on. A "valley mode" with a
  narrower sweep and a lower RTC would be a design no public source supports,
  and would have to be Bill's call with its own evidence.

**What fixed what.**

- **Near-runway logic is the big one.** With none, 72 of 128 cases alert:
  every circuit, every circling, every low approach. Landing-only inhibit
  still leaves 68 (every go-around and takeoff below 100 ft over the runway
  alerts). 0.5 nm leaves 68. 1 nm in both phases leaves 21, of which 8 are the
  unflyable Johnson Creek paths and 10 are valleys.
- **Tapering the landing RTC** (`taper2`) on top of the inhibit changes nothing.
  It is not needed.
- **Arc-only search** removes the KEGE crosswind caution and adds nothing else.
  It also fails turning-flight's straight-ahead check (section 3's extras): a
  pilot who rolls out early into terrain straight ahead gets no alert until the
  roll-out. Keep both paths; the cost is one 5 s caution in 36 circuits.
- **Width** barely matters outside valleys. The wide sweep adds two low
  approach cases; the narrow one removes none.
- **The four-post maximum against `glide`'s bilinear sample:** the same cases
  alert and the same warnings; bilinear counted three more caution
  events in valleys, while its alert time there was lower (56.2 % against
  57.3 %): the same alerting broken into more pieces. Keep the maximum;
  it is the safe side and what App. 1 para. 2.17 calls a terrain cell.
- **How alerts end** (Safety and Compliance's R4): of 220 times an alert
  went away under `base`, 48 were the aircraft entering the near-runway ring
  rather than the geometry clearing. 41 of those are the Johnson Creek paths
  that fly into the canyon; the other seven are at Thomas Creek and Johnson
  Creek in the valley cases (each beside a strip) and one at KSZP. None is a
  warning withdrawn from an aircraft below the field: the R2 floor prevents
  that, and the mesa case in section 3 pins it.
- **Climb carried 5 s** adds one circuit caution (a climb toward rising
  terrain judged as if it stopped climbing). Keep the whole-search climb.

## 5. The terrain pack near runways, and missing samples

[`dsm_runways.py`](evidence/aer-9545-taws2/dsm_runways.py) ran over every
runway end in the airport pack (cycle 2613) whose tiles the Beelink has
installed: 11,839 ends, the contiguous US to 49 N. Output:
[`dsm_conus.txt`](evidence/aer-9545-taws2/results/dsm_conus.txt) (per end: `dsm_conus.json.gz`).

**On the runway the surface model is the ground.** The pack at the threshold,
minus the published threshold elevation:

| Sample | Median | 5th pct | 95th pct | 99th pct | Off by more than 50 ft |
|---|---|---|---|---|---|
| Bilinear (as `glide` samples) | -4 ft | -8 ft | +1 ft | +8 ft | 0.2 % of ends |
| Highest of four posts (the prototype) | -3 ft | -7 ft | +3 ft | +16 ft | 0.2 % |

On paved runways of 3,000 ft or more (8,756 ends), the four-post maximum is
within 5 ft at the 99th percentile, 46 ft at worst. The few large errors are
turf and dirt strips.

**Off the runway it is not.** Along the extended centre line, within 0.05 nm
either side, 0.1 to 1.0 nm out:

| Measure | All ends | Paved, 3,000 ft or more |
|---|---|---|
| Highest surface above the threshold, median / 95th pct / 99th pct | 29 / 128 / 267 ft | 27 / 108 / - ft |
| A 3 degree path crossing at 50 ft, 0.3 to 1.0 nm out: clearance under 150 ft (the landing level RTC) | 69.4 % | - |
| ... under 100 ft (the landing descending RTC) | 8.3 % | 5.7 % |
| ... under 0 ft (the surface pierces the path) | 0.8 % | 0.2 % |

The pack cannot say which part of that is trees and roofs and which is rising
ground; no bare-earth model was used. What it does to the alerts is section
4's `none` column: with no near-runway logic every circuit and every low
approach alerted. Two mechanisms were found by tracing single cases (KBDL
runway 15, a flat field): on short final the level projection runs on past
the runway end into the trees and buildings beyond it; and after a low pass
or a takeoff, the takeoff RTC of 100 ft applies to the aircraft's own position
50 ft over the runway. Inhibiting the function within 1 nm of the nearest
threshold, in the landing and takeoff phases, removes both (section 4). TSO-
C151c App. 1 Table 3.1.1 Note 3 allows exactly this ("Below a certain altitude
or distance from the runway threshold, logic may be incorporated in order to
inhibit the FLTA function"), and its "typically about 1 NM" visual segment is
where the 1 nm comes from. Inside it, protection is the premature descent
alert's job (D7).

**Missing samples.**

- **GLO-30 itself had none near a runway.** No void post lies within 1 nm of
  any of the 11,839 ends. The eight ends that read unknown are four border
  airports (1S1, 7S8, 8U3, S28) within 1 nm of 49 N, where the Beelink's
  installed tiles stop. Under the brief's rule a sample that is unknown makes
  the function unavailable, so near those fields it would say so, which is the
  right answer.
- **Open ocean reads unknown on both benches.** `glide` reads a missing tile as
  sea level only when the terrain tree's ocean record lists it
  (`fixgw/plugins/glide/packs.py`). The Beelink's tree has no
  `.region_ocean.json`; the Pi 5's is `{}`. GLO-30 has a tile wherever a
  one-degree square touches land, so this bites only offshore: once the
  search reaches a square that is all sea (west of 121 W off Point Arguello,
  for example, about 16 nm out), the function goes unavailable rather than
  reading the sea as 0 ft. None of the recordings reached one; an
  overwater leg far enough out to reach an all-sea square would. This is a pack fault, not an engine one: the ocean record belongs to
  makerplane-data's terrain build (AVIONICS-DATA's), and section 10 drafts the
  row.
- **Helipads look like runways.** The airport pack (cycle 2613) has no site
  type column. 6,220 helipad ends carry coordinates (runway ids `H1`, `H2`,
  ...), along with water lanes (434 ends) and roof-top pads (159). Read as
  runways, each sets the landing phase for 5 nm round itself and opens the
  1 nm off-ring, over hospital roofs and ridge-top pads (Safety and
  Compliance, AER-9566, Q2 b). The prototype now leaves them out by runway id
  and surface. TERR3 should read a site type instead, which means the pack
  carries one.
- **A void inside the search** would make the whole update unavailable, not
  just the cell. With GLO-30 that is rare enough not to matter near runways;
  elsewhere it was not surveyed.

## 6. Obstacles folded into the terrain (D9)

The `base+obst` column of section 4 folds every FAA Digital Obstacle File tip
(the obstacles pack, cycle 261126, 662,027 obstacles; `amsl_ft`) into the
search: an obstacle inside the swept area raises its nearest path point's
terrain to its tip. No accuracy buffer was added (section 11).

**It adds almost nothing.** Over all 128 cases, the same cases alert, with
the same warnings; two more cautions in one valley (Gatlinburg to Pigeon Forge
at 500 ft above the floor, where towers stand on the valley sides) and a
quarter of a second more alert time in another. No circuit, approach, level-off
or recording changed. Obstacles in the DOF are mostly under 500 ft above the
ground, and the RTC plus the near-runway inhibit already keep the search clear
of the ones near fields.

**One data hazard.** The DOF lists tethered aerostats as obstacles at their
charted top: seven entries over 2,100 ft above the ground, all `BALLOON`, up to
15,000 ft MSL (Yuma, Fort Huachuca, Deming, Cudjoe Key, El Sauz, Parguera).
Folded in as terrain, each would raise a warning for anyone under 15,250 ft
within the sweep. They sit in restricted airspace, which is an airspace
matter, not a terrain one. Recommend TERR6 leaves out obstacle type `BALLOON`
and says so in the pilot material.

So D9 as the brief recommended (fold obstacle tops in, with the "Terrain"
phrases) stands, with the aerostat exclusion.

## 7. Cost on the benches

[`timing.py`](evidence/aer-9545-taws2/timing.py) replays five two-minute
tracks (a mountain circuit's turns, canyon flying, a published approach, a
150 kt level-off, and a 190 kt X-Plane recording over mountains) paced at
4 Hz, on each bench, beside its running gateway, holding the bench lock so no
other capture ran alongside. It records each update's wall and CPU time, the
process's memory, and the gateway's CPU over the run. Numbers are for the
recommended set; "first pass" is with the terrain tiles cold in the page
cache.

| Bench | Search | Updates | Median | 95th pct | 99th pct | Worst (first pass) | Worst after | One core at 4 Hz | Memory | Gateway CPU meanwhile |
|---|---|---|---|---|---|---|---|---|---|---|
| Beelink (N150) | terrain | 2,400 | 2.5 ms | 4.8 ms | 5.6 ms | 11.7 ms | 3.8 ms | 1.0 % | 43 MB | 10.7 % |
| Beelink | terrain + obstacles | 1,200 | 2.9 ms | 3.7 ms | 4.0 ms | 12.4 ms | - | 0.9 % | 40 MB | 10.7 % |
| Pi 5 | terrain | 2,400 | 1.2 ms | 3.0 ms | 6.6 ms | 213 ms | 2.4 ms | 0.6 % | 44 MB | 14.5 % |
| Pi 5 | terrain + obstacles | 1,200 | 1.2 ms | 2.1 ms | 3.3 ms | 15.9 ms | - | 0.5 % | 40 MB | 13.3 % |

**The Pi 5 run did not hold the bench lock.** Its lock had a queue of sibling
display-timing jobs waiting up to six hours, and this timing restarts
nothing, drives no capture and writes no checkout. It ran beside one of those
jobs (a probe at 109 % of a core), with load 2.1 to 2.2, and the Pi reported
its soft temperature limit active as the run began (`vcgencmd get_throttled`
0xe0008; 0xe0000 at the end). Read its numbers as taken under contention.

**One cold update took 213 ms on the Pi**, the first update of the first
track, when the first tile was mapped and its pages read from disk. Every
update after the tiles were warm stayed under 2.4 ms. 213 ms still fits the
250 ms tick, but with little room: TERR4 should touch the tiles round the
aircraft at start, and log any tick that overruns.

A 4 Hz tick leaves 250 ms. Warm, the worst update used under 5 % of it on
either bench. Results: `results/timing_*.json`, with each bench's load before and
after in `results/timing_*_load.txt`.

## 7a. Safety and Compliance's review (AER-9566)

**Verdict: pass with conditions**, at head `0c8e1d29`, with two probes rerun by
the reviewer. In short:

- **Table G from the warning** is the right reading. The 4.4 s margin is
  really a reaction-time margin: at 40 s a pilot can take about 5 s to react
  and still clear. **The exposure is the climb**: at 5 degrees the two worst
  -200 ft rows fail even with a 1 s reaction, at 4 degrees four of five. The
  40 s stays (it is the TSO's model); the pilot material and the hazard rows
  change (R6, R7).
- **The near-runway inhibit is acceptable in principle, not as first built.**
  It had no height floor: an airplane below a mesa-top runway got a caution,
  a warning, then silence 21.4 s before the escarpment. And every helipad was
  a runway. **Both are fixed in the prototype** (R2, R3; section 1 item 9,
  section 3 extras, section 5), and section 4 was rerun with them.
- **Valley flying** makes TRA-4's "systematic" nuisance case measured, and
  turns the inhibit from a slip into expected use, so TRA-2(f) changes (R7).
- **Default-on waits** for TERR5 or Bill's explicit acceptance of the
  short-final gap (R8).

The conditions, and where each now lives:

| | Condition | Where |
|---|---|---|
| R1 | Fill the Pi 5 cost; fix the link to the gitignored survey log | This record (done) |
| R2 | No inhibit below the threshold (less a `TALT` allowance); the mesa case as a unit test; rerun the nuisance set | Prototype and section 4 (done); TERR4's done-when |
| R3 | Only usable landing sites set the phase and the ring; a helipad test | Prototype (done, by runway id); TERR3 and TERR4 |
| R4 | Count warnings that end by entering the ring against those the geometry clears; a pinned case over a field heading for a ridge 1.5 nm on | Section 4 (the count); TERR4 |
| R5 | Name the vertical speed consumed; tables and replays with noise on vertical speed and track; no chatter at the 200 fpm edge | TERR4 |
| R6 | Pilot material: a prompt pull to 6 degrees is assumed, so with less climb act on the caution and turn; off within 1 nm; valley flying alerts | TERR9 |
| R7 | The brief's FHA rows: TRA-4 measured; TRA-2(f) as expected use; new causes TRA-2(i) inhibit below the threshold or withdrawing a warning, (j) a ring from a non-runway site, (k) climb below the escape model | TERR8 (where the FHA rows land) |
| R8 | Accident reconstructions, a mountain-route availability count, and TERR5 or Bill's acceptance before default-on | TERR11, D13 |

## 8. Out of this spike, and what each would take

- **Excessive descent rate (Mode 1, D5).** TSO-C151c App. 2 Figure 1 is a
  raster graph with no printed values; the brief read it by eye and said not
  to build from that. A proper source would be any of: RTCA DO-161A (the GPWS
  standard Mode 1 comes from), RTCA DO-367 (the current TAWS standard, which
  would also settle every "C151c, superseded" line and the gaps in the
  brief's section 1.3, items 1 to 3), or a vector copy of TSO-C151c from the
  FAA's document system whose Figure 1 can be digitised exactly. The first
  two are purchases from RTCA and so Bill's call; the third is a search,
  which this spike did not make. Until one of them, Mode 1 stays out.
- **Premature descent (D7) and altitude loss after takeoff (D8)** are out, as
  the issue says. Section 4's approach cases show where a PDA surface would
  have to stay silent.
- **The sound player and voice clips, any key, plugin, CAS entry or display
  change** are out.
- **pyEfis#86** asks for the same forward-looking alert drawn in the synthetic
  vision scene, computed in pyEfis from `ai/pose.py` and the SVS's own
  sampler. Under the governing rule (roadmap section 9) and the brief's
  design, pyEfis computes nothing: it should become the synthetic-vision half
  of TERR10, drawing the cell the engine names (`TERRBRG`, `TERRDIS`) in the
  scene as TERR10 draws it on the map, with the same colour as the alert
  (VIS-003). Recommend closing #86 into TERR10 when TERR10 is filed.

## 9. The decisions, updated by what was measured

The card on board issue AER-9545 puts these to Bill. Here, each with the
brief's recommendation and what this spike changes.

**No thought needed: the measurements agree with the brief.**

- **D1, where it runs:** a leader-only fix-gateway plugin. Unchanged. Measured
  cost (section 7) is about 1 % of one core or less on both benches.
- **D2, the envelope:** adopt TSO-C151c Appendix 3 (Class C), labelled
  superseded. Unchanged, and now shown buildable: every Class C table line
  passes at one set of numbers.
- **D3, the name:** "terrain alerting", never TAWS, no TSO claim. Unchanged.
- **D8, altitude loss after takeoff:** leave out until an envelope exists.
  Unchanged.
- **D10, the sound order against CAS:** terrain warning above every CAS tone.
  Unchanged; not exercised here.
- **D13, default:** off in the stock config until sim evidence is in.
  Unchanged, and reinforced by section 4: valley flying alerts. Safety and
  Compliance adds (R8): turning it on by default also waits for the premature
  descent alert (TERR5), or for Bill to accept that short final has no
  terrain alert until then.

**Changed or newly informed by the measurements.**

- **Climb (new, from the review).** The warning's timing assumes a prompt
  pull to a 6 degree climb, the TSO's escape. An airplane that cannot climb
  at 6 degrees (1,070 fpm at 100 kt; loaded, at high density altitude) gets
  its warning too late for it. The design keeps the TSO model; the pilot
  material says to act on the caution and turn. A look-ahead scaled to the
  airplane's own climb would be a later decision for Bill.
- **D6, the numbers no source gives:** recommend the measured set: caution
  60 s ahead, warning 40 s (the tables need at least 35.6 s), a descent carried
  12 s for the caution and 5 s for the warning (bounds 14.75 s and 3.8 s), level
  flight within 200 fpm, the clearance taken where the conflict lies, a 5 nm
  traffic area, the function off within 1 nm of the nearest usable runway
  threshold while landing or taking off (never below it), and a sweep 0.05 nm wide each side plus 5 % of the
  distance ahead. The on-ground test of App. 1 para. 10.4 worked as written.
- **D9, obstacles:** recommend folding DOF tops into the terrain, as the brief
  said; section 6 measured what it adds.
- **D12, the inhibit:** the brief left "also clear after landing?" to Bill.
  Section 4 adds a fact: flying a valley below the ridgelines alerted in every
  case, at every width and look-ahead tried, so a backcountry pilot will use
  the inhibit in normal flying. Recommend: two-step, cleared at every gateway
  start, shown as a standing advisory, and **not** cleared at landing, so a
  pilot hopping strips in one canyon is not made to re-inhibit at each stop.
  The cost is that it can outlive the valley; the standing advisory is what
  keeps that visible, and Safety and Compliance asks that it sit on the
  primary display, not only in a CAS list that can scroll. One more option
  they raise for Bill: clear it automatically once the airplane has been well
  above the highest terrain in the search for some minutes.
- **D5, excessive descent rate:** still out. What a source would take is in
  section 8: buy DO-161A or DO-367, or find a vector copy of TSO-C151c.
- **D7, premature descent:** still deferred, and now load-bearing: inside
  1 nm of the runway the forward-looking alert is off, so the only alert left
  on short final is the one D7 would define.
- **D4, phrases and voice:** unchanged and untested here; out of scope.
- **D11, map colour:** unchanged; and pyEfis#86 folds into TERR10 (section 8).

## 10. The build rows, revised

Drafted `needs-Bill` in maos-workspace `makerplane/BACKLOG.md` under these
IDs. The brief's rows (its section 6) stand, revised where a measurement
changed them; two are new.

| Row | Repo | What changed from the brief |
|---|---|---|
| TERR2 | fix-gateway | Unchanged: the keys, once ratified |
| TERR3 | fix-gateway | The shared path sampler returns the **four-post maximum** (the cell), not `glide`'s bilinear value, and takes a swept area (points plus a half-width per point), as `flta.py` does. Runway-end query includes alignment and the far end's elevation, and returns only landing sites an airplane can use (R3: a site type if the pack gains one, else the runway-id and surface rule) |
| TERR4 | fix-gateway | The engine at this record's numbers (section 2), with: the RTC taken where the conflict lies; level flight within 200 fpm projected level; the near-runway inhibit within 1 nm in landing and takeoff; arc plus straight paths; no inhibit below the threshold (R2). Tests: every line of section 3 as a unit test (they run in about a minute here), the extras (the mesa and helipad cases among them), R4's pinned case over a field toward a ridge, R5's noise runs and the vertical speed source named, and a nuisance replay of section 4's circuits, circling, level-offs and approaches that must stay at today's counts. Mode 1 only if D5 gets a source |
| TERR5 | fix-gateway | PDA now carries the last mile alone (the inhibit). Its negative tests gain section 4's circuits and circling as replays |
| TERR6 | fix-gateway | DOF tops folded in as terrain, leaving out type `BALLOON` (section 6) |
| TERR7 | fix-gateway | Unchanged |
| TERR8 | pyEfis | Lands the brief's FHA rows with R7's changes: TRA-4 measured, TRA-2(f) as expected use, new causes TRA-2(i), (j), (k) |
| TERR9 | pyEfis | Pilot material adds: a prompt pull to 6 degrees is assumed, so with less climb act on the caution and turn (R6); off inside 1 nm of the runway; valley flying below the ridges alerts, so use the inhibit; offshore beyond the last land tile it says unavailable. The inhibit's advisory on the primary display |
| TERR10 | pyEfis | Adds the synthetic-vision half: the alerting cell drawn in the SVS scene as on the map. pyEfis#86 closes into it |
| TERROCEAN1 (new) | makerplane-data | The terrain build writes `.region_ocean.json` listing every all-sea tile of each installed region, so `glide` (and TERR4) read the open sea as 0 ft rather than unknown. Owner AVIONICS-DATA |
| TERR11 (new) | fix-gateway | Before TERR4 turns on by default (D13): a sim-bench run of Table A, B and G cases flown in X-Plane against the plugin, two or three NTSB GA terrain-impact reconstructions, a mountain-route availability count, and Bill's bench flight; and TERR5 merged or Bill's acceptance of the short-final gap (R8). Stage 4 of the epic, as a row |

## 11. What was not covered

- **DO-367.** Every table line is C151c's, which DO-367 replaced. Where they
  differ is unknown.
- **The table models are this record's reading.** C151c does not give the
  cell's size, the terrain round it, or how a descent "toward terrain" is laid
  out. Here: Tables A and E descend toward level ground; Tables B, F and G fly
  level toward a block 2 nm wide and 0.5 to 2 nm deep, with other terrain 700
  ft below the run so only the block can alert; Table G's "-200 ft altitude
  error" is read as the aircraft 200 ft lower than the engine believes (the
  hard direction); the level-offs of paras. 4.2 and 4.3 are flown at a
  constant deceleration from the 10 % lead.
- **No wind, no turbulence, no sensor noise.** Ground speed is airspeed and
  track is heading in the generated paths. Height error was modelled only in
  Table G. The `VS` against `TALT` rate cross-check (brief section 2.1) was
  not exercised.
- **Generated flying is simplified.** Circuits were flown at 1,000 ft above
  the field on both sides of every runway, whatever the published pattern,
  and some generated cases fly lower than a pilot would (a straight-in from
  4 nm over hills at KGKT); the "flown clearance" column flags them. Valley
  cases follow a least-cost floor line, not a pilot's choice of side.
- **The X-Plane recordings** fly over X-Plane's own terrain, not GLO-30, at
  X-Plane's heights; none contains a takeoff or a landing.
- **Named procedures.** Juneau (TERR-FLTA-011 case 8) has no terrain on either
  bench. The other three procedures C151c names no longer exist; the current
  procedures to the same runways were flown instead (section 4).
- **Accident cases** (App. 2 para. 6, which Class C leaves to the applicant
  with NTSB GA accidents) were not built.
- **Phase** comes from the nearest runway threshold in the airport pack only.
  The flight plan's destination (PHASE-002) was not used, and an airport not in
  the pack is never "landing".
- **Obstacles** are DOF points with no accuracy buffer; the DOF's accuracy
  codes were not used.
- **Voids away from runways** were not surveyed.
- **Mode 1, PDA, Mode 3, the callout, sound and any display** are out
  (section 8).

## 12. How to reproduce

Everything is in [`evidence/aer-9545-taws2/`](evidence/aer-9545-taws2/), with
its outputs in `results/`. Python 3 and numpy; the prototype imports
`fixgw.plugins.glide.packs` from this tree's `src`. `DATA` is a data root with
`terrain/tiles`, `navdata/current/airports.sqlite`,
`obstacles/current/obstacles.sqlite` and `procedures/current/procedures.sqlite`
(the Beelink's `~/makerplane-data` has them all for the contiguous US).

```sh
cd doc/evidence/aer-9545-taws2
export PYTHONPATH=../../../src
python3 tso_tables.py --bounds --json results/tables.json      # section 3, about 30 min
python3 tso_tables.py --g-reading any --json results/tables_any.json
python3 tables_md.py results/tables.json > results/tables.md
python3 nuisance.py --data $DATA --recordings recordings \
    --variants base --obstacles --json base.json                # section 4 and 6, about 1 h
python3 nuisance.py --data $DATA --recordings recordings \
    --variants none,landonly,inhibit05,taper2,arc,narrow,wide,c45,bilinear,climb5 --json variants.json
python3 summarize.py base.json variants.json --md results/nuisance.md --compact results/nuisance.json
python3 plot_case.py --data $DATA --case "pattern KEGE 25 left" --out kege.png
python3 dsm_runways.py --data $DATA --json dsm.json > results/dsm_conus.txt   # section 5
python3 make_timing_tracks.py --data $DATA                      # writes timing_tracks.csv.gz
python3 timing.py --data $DATA --minutes 10 --track-s 60 --gateway-pid $(pgrep -f bin/fixgw | head -1) \
    --json timing.json                                          # section 7, on each bench
```

The recordings in `recordings/` were cut from earlier sim-bench sessions'
X-Plane truth logs by `extract_recordings.py` (4 Hz; position, true track,
ground speed, vertical speed, height). The approach minimums are from the
FAA d-TPP, cycle 2613: KBDL RNAV (GPS) RWY 15 (`00460R15.PDF`), KEGE LDA RWY
25 (`06403LDA25.PDF`) and RNAV (GPS)-D (`06403RD.PDF`), KMRY LOC RWY 28L
(`00271L28L.PDF`).
