# Coupled approaches: APR on an ILS, and what carries over to GPS (APRILS1)

**Status:** design record, 2027-01-01, AVIONICS (AER-9629, fix-gateway#900, backlog APRILS1,
capability CAP-503). **Nothing here is built**, and no key named here exists unless the text says
it does. It designs section 12 of `doc/flight_guidance.md`, "Coupled approaches", and amends no
other section's rules. Architecture, AERO and Safety and Compliance review it on its PR.
**Bill's calls before the build** (section 13) go to him on a card after those reviews.
**Simulator only**, like everything in the guidance computer: FGCDISC's bench gate
(`doc/flight_guidance.md` 9.10) stays in front of any servo.

**Why.** On 2026-12-31 Bill flew the KHKY ILS RWY 24 on the X-Plane bench, his first approach on a
localizer with this system. The autopilot flew the procedure turn coupled on GPS. At 05:15:29Z,
level at 3,770 ft and already on the 241 final course (GPS cross-track 0.01 nm, the localizer needle
at 0.35 of full scale), he moved the HSI from GPS to NAV1. NAV dropped to ROL ("NAV lost: nav source
changed") because the guidance computer refuses a localizer on purpose ("NAV1 is a localizer, no
approach mode"). There was no approach mode to engage. He flew the localizer in HDG, then
disconnected at 2,400 ft and hand-flew it to the runway (the once-a-second log,
`~/pturn1_flight_2026-12-31.jsonl` on the Beelink, read for this record).

---

## 0. What the pilot sees

The KHKY ILS RWY 24 via BZM, flown with this design. The pictures are pyEfis's shipped mode strip,
drawn with the states below set by hand (`doc/evidence/aprils1/`, "Pictures").

![The mode strip in each APR state, 2x nearest-neighbour](evidence/aprils1/apr_strip_states.png)

| The pilot does | The mode strip shows | `APMSG` | The guidance computer flies |
|---|---|---|---|
| On the procedure turn, coupled on GPS, ILS 106.4 tuned on NAV1, presses **APR** | `GPS`, `LOC` armed in white; `ALT 3800`, `GS` armed in white | "APR: LOC and GS armed on NAV1" | The GPS plan, as today. It watches NAV1's needles beside it |
| Nothing. The turn inbound brings the localizer needle off its peg | `LOC` boxed and flashing for 10 s; `ALT 3800`, `GS` armed | "LOC captured: HSI to NAV1" (with the automatic switch, call 3) | The localizer: a course over ground from its needle, the gain set by the distance to the runway (section 3) |
| Nothing. The glideslope needle comes down to centre | `LOC`; `GS` boxed and flashing | | The glideslope: a vertical speed that follows the path, from its needle and the distance (section 4) |
| Sets ALT SEL to the missed approach altitude, 3,000 | `LOC`; `GS` | | Unchanged: ALT SEL does not capture while `GS` flies |
| Reaches the published minimum use height | unchanged | "AP: minimum use height" with the caution tone, **if Bill rules it annunciated** (call 2) | Unchanged: nothing disconnects on height (Bill, 2026-12-28) |
| Thumbs the disconnect switch and lands, or goes missed | `AP` flashes, then clears (APDISC1) | | Nothing |

What goes wrong, and what the pilot sees then (rows 5 to 8 of the picture):

- **A localizer with no glideslope** (or the glideslope out of service): `LOC`, and the vertical mode
  the pilot had. "APR: no glideslope on NAV1, LOC only", said once when `LOC` captures with no
  glideslope received.
- **The glideslope lost** for more than 2 s: `GS` becomes `VS` at the rate it was flying, boxed and
  flashing, with "GS lost: no NAV1 glideslope" and the caution tone. The airplane keeps doing what it
  was doing; the pilot decides.
- **The localizer lost** for more than 2 s: `ROL` wings level and `VS`, both boxed and flashing,
  "LOC lost: no NAV1 signal" and the caution tone.
- **Above the glideslope** when `LOC` captures: `GS` stays armed, "GS armed: above the glideslope".
  It captures from above only near the centre and only where the geometry rules out a false
  glideslope (section 4.2).

## 1. The design in one page

1. **`APR` is a request the guidance computer already names** (`REQUESTS` in
   `src/fixgw/autopilot_names.py`), with the modes it produces already in the vocabulary: `LOC` and
   `BC` lateral, `GS` and `GP` vertical. The head already lights its `APR` key from `GS` or `GP`,
   active or armed, and its `NAV` key from `LOC` and `BC` (the lamp tables in the same file). pyEfis's
   mode strip shows whatever `APLAT`, `APLATARM`, `APVERT` and `APVERTARM` carry, so the pictures
   above needed no display change. **No new mode name and no new lamp rule.**
2. **`NAV` with a front-course localizer on the HSI flies `LOC`, lateral only** (the GFC 500's
   localizer-only approach, section 7). **`APR` arms `LOC` and `GS` together.** `GS` captures only
   after `LOC` is active.
3. **The localizer law is the GPS law on an estimated cross-track.** The needle is an angle; the
   cross-track it stands for grows with the distance to the antenna. With an ILS or LOC approach
   loaded, the engine already publishes the distance to the runway (`WPDIS`, the distance to the TO
   waypoint), so the guidance computer turns the needle into feet and flies section 4.5's law,
   `TRK = DTK + atan(XTK / (GS x T))`, with T held at 20 s outside the final approach fix and 12 s
   inside it (a proposal for AERO; section 3.3). With no approach loaded it falls back to a fixed
   angular gain sized for the threshold. **VORNAV1's VOR law is never used on a localizer**: it reads
   the needle as 10 deg full scale, about four times the localizer's 2.5 deg, and the study doubled
   the bank activity near the runway with it.
4. **The glideslope law is the ALT capture's shape on a moving target**: a vertical speed that is the
   path's own rate at the groundspeed, plus the height off the path over 6 s, flown by the
   flight-path law as any `VS` is (section 4).
5. **GPS to localizer (section 5).** APR pressed with GPS on the HSI keeps GPS flying and arms `LOC`
   on the radio tuned to a localizer. Two rules follow, one always and one Bill's call:
   - **Always:** the pilot's move of the HSI to that radio is a hand-over, not a loss. It captures
     `LOC` at once where the capture rules allow, which is where Bill made his press.
   - **Call 3:** at `LOC` capture the guidance computer moves the HSI to the radio itself, and says
     so, as a GFC 500 with a TXi or a GFC 600 with a GTN does.
6. **Every loss is said and none is held** (section 6): a flag past 2 s drops the mode, as VORNAV1
   does, with the caution tone that AC 25.1329-1C para 45c asks for when an approach mode is lost.
   There is no station passage and no cone hold on a localizer.
7. **The minimum use height stays a limitation** (section 8). Whether it is also annunciated is
   call 2. A coupled ILS gets its own figure by AC 23-17C's 29:1 method before the Hard IFR 200 ft
   is claimed for it.
8. **GPS approaches (LPV, LNAV/VNAV) reuse all of it** (section 9), and are simpler: the engine's
   vertical deviation is already in feet, so no distance estimate is needed. Back course is a small
   addition (section 9.3).

## 2. What it reads

All of these exist today (`src/fixgw/config/database/ahrs.yaml` and `flightplan.yaml`).

| Key | What for | Notes |
|---|---|---|
| `NAVSRC` | Which source the HSI shows | 0 NAV1, 1 NAV2, 2 GPS, 3 GPS2; written by the pilot, restored at boot |
| `NAV<n>TYPE` | A localizer is tuned on that radio | 2 LOC, 3 LOC back course. X-Plane maps its ILS (4) and standalone LOC (5) both to 2 and never writes 3 (`connections/xplane.yaml`): **no key says whether a glideslope exists**, so that is known only by receiving one |
| `NAV<n>CDI` and, selected, `CDI` | The localizer needle | +/-1 is full scale, 2.5 dots: X-Plane's `hdef_dot` x 0.4; the SDR receiver's DDM / 0.155. Positive: fly right |
| `NAV<n>CDIV`, `CDIV` | The localizer is received | from X-Plane's `display_horizontal` |
| `NAV<n>GSI`, `GSI` | The glideslope needle | +/-1 full scale; positive below the path (fly up) |
| `NAV<n>GSV`, `GSV` | The glideslope is received and the localizer valid | `min(NAV<n>DH, NAV<n>GSNF)` in compute |
| `NAV<n>CRS`, `COURSE` | The pilot's course | The law's desired track where no plan course exists (3.2) |
| `NAV<n>FREQ` | A retune | as VORNAV1 |
| `NAV<n>ID` | The decoded ident | read for the wrong-localizer check once the engine publishes the approach's ident (APRLOCID1) |
| `NAVSUPP` | A supplemental receiver | coupled, and said at the press (Bill, AER-6245: "no adapter ever refuses NAV, LOC or APR coupling on `NAVSUPP` = 1") |
| `FPLAPRTYPE` | An ILS or LOC approach is loaded | "ILS", "LOC", ... ; the only key that says so |
| `FPLAPR` | The approach is armed (1) or active (2) | active past the FAF or within the ramp before it |
| `WPDIS`, `FPLfFLAGS` | The distance to the runway | `WPDIS` while the TO waypoint is the slot flagged MAP (0x08), the runway on an ILS |
| `FPLfCRS` of the MAP slot | The charted final course | the plan's course, magnetic, as CRSVAR1-3 settle it |
| `FPLXTK` | GPS cross-track while both exist | the comparison of 6.4 |

Nothing here is a reconstruction in the engine-state rule's sense (roadmap section 9, "Governing
rule"): the distance, the approach state and the final course are facts the engine publishes, and
the guidance computer is itself an engine in fix-gateway.

## 3. LOC: arm, capture, track

### 3.1 Arm

- **`APR` or `NAV` with a front-course localizer on the HSI** engages `LOC` at once when the needle is
  within half scale, closing or steady (the GFC 500's rule, G5 guide 190-01112-12 Rev. L section
  3.3.5.8, p. 65: "If the localizer deviation is less than half-scale when the APR Key is pressed, the
  autopilot will activate LOC Mode"). Elsewhere it arms `LOC` (`APLATARM` `LOC`) over the lateral
  mode the airplane has, and captures at 3.2's point.
- **`APR` with GPS on the HSI** (section 5) arms `LOC` on the approach radio: the radio whose
  `NAV<n>TYPE` is 2, NAV1 first when both are. GPS keeps flying.
- **Refused, said on `APMSG`:** no localizer on the HSI or, from GPS, on either radio ("APR: no
  localizer tuned"); the track more than 105 deg from the course (the GFC 500 inhibits a capture
  there, same page: "LOC/ILS approach captures are inhibited if the difference between aircraft
  heading and localizer course exceeds 105"), which is flying away on the front course, where the
  needle reads reversed ("APR refused: flying away from the localizer"); no magnetic variation.

### 3.2 Capture

- **Only inside the needle's full scale**, `|CDI|` under 0.95, closing. ICAO Annex 10 Vol I
  3.1.3.7.4 Note 3: "the localizer capture level of automatic flight control systems is to be set at
  or below 0.175 DDM in order to prevent false localizer captures". Full scale is 0.155 DDM, so
  0.95 of it is well inside.
- **With a distance** (3.3): the capture starts where the cross-track the needle stands for is within
  the turn's lead from the current cut, the radius at 15 deg of bank plus half of a 5 deg/s roll-in:
  `XTK <= R (1 - cos cut) + GS x 1.5 s x sin cut`. That is the same lead the engine's fly-by turn
  uses, and section 4.5's GPS capture already captures on a cross-track.
- **With no distance:** at two-thirds of full scale, closing. From a 30 deg cut it captured with
  no overshoot in the study (section 10). With the lead, a 90 deg cut 0.6 nm off at 7 nm overshot
  0.3 of full scale; a cut steeper than 45 deg near the FAF is not a designed case.
- **The desired track** is the charted final course (`FPLfCRS` of the MAP slot) made true with
  `MAGVAR`, when the loaded approach is an ILS or LOC. Otherwise it is the pilot's `COURSE`. The
  two compared: a difference over 5 deg says "LOC course: set CRS 241" once, a warning, not a refusal.
  A wrong course in the law is not harmless: at 12 s and 100 kt, 10 deg of it would hold the airplane
  357 ft off, full scale at the threshold. So the law also carries a slow integral of the
  cross-track (3.3) that takes it out.

### 3.3 Track, and the gain as the beam narrows

**The geometry.** Every localizer's width is tailored to 700 ft at the threshold (AIM 1-1-9 b.2;
Order 8260.3G, Appendix E: "+/-350 feet each side of centerline at RWT"), up to 6 deg wide in all
(Annex 10 3.1.3.7.1). So full scale is 350 ft at the threshold, and at a distance x before it,
`350 ft x (x + L) / L`, where L is the threshold's distance from the antenna (the runway's length
plus about 1,000 ft). At the FAF of a 5 nm final with L = 7,000 ft that is 1,870 ft; at a 200 ft
decision altitude, about 0.6 nm out, 530 ft. A fixed gain on the needle is therefore three and a
half times as steep, in feet, at the decision altitude as at the FAF.

**The law.**

- **With a distance:** `XTK = CDI x 350 ft x (x + L) / L`, x from `WPDIS`, L taken as 7,000 ft
  unless the pack states the runway's length (a proposal: the study found the result insensitive to
  an L between 4,000 and 11,000 ft). Then section 4.5's law, `TRK = DTK + atan(XTK / (GS x T)) +
  I`, clamped to 45 deg. **T is 20 s outside the FAF**, the GPS law's, **and 12 s inside it**
  (`FPLAPR` 2). I is an integral of the cross-track that reaches 1 deg after 30 s at a standing
  100 ft, clamped to +/-10 deg, frozen until 20 s after the capture and while a flag is flown
  through (a proposal for AERO; the trim integrator of ATTLAW1 is the pattern).
- **With no distance** (no approach loaded, or the loaded one is not an ILS or LOC, or `WPDIS` is
  old): a fixed angular gain, 15 deg of intercept per full scale, sized so the time constant is 8 s
  or more at 0.2 nm from the threshold. It is slow far out (about 70 s at 9 nm) and tracks there
  with the needle a little off centre (section 10). The press says "APR: no approach loaded, LOC
  only by the needle".
- **The roll command** keeps ROLLIN1's 5 deg/s and HDG's bank limit, as every lateral mode but LVL
  does.

**Why not the VOR law.** `laws.vor_deviation` reads `CDI` as 10 deg full scale and asks 3 deg of
intercept per deg, so on a localizer it would ask 30 deg at 0.25 of full scale. In the study it held
the needle well (its RMS inside the FAF is the lowest), but it doubled the bank activity in the last
1.3 nm (1.4 deg RMS against 0.7), and on a beam with a 0.1 full-scale bend it banked 3.5 deg RMS with
four reversals. Its station passage logic also reads `TOFROM` 0 as a flag, and a localizer has no
TO/FROM. The localizer gets its own law.

**What T trades.** 8 s inside the FAF held the needle tighter near the threshold than 12 s (worst
0.16 of full scale against 0.21, in 3 kt gusts) at nearly twice the bank activity (1.2 deg RMS
against 0.7), and more reversals on a bent beam. 12 s is the proposal; AERO sets it, and the X-Plane
runs of APRXP1 confirm it on a real flight model.

### 3.4 Sub-modes

AC 25.1329-1C para 44d(1) (p. 26): "sub-modes that are not operationally relevant (for example,
sub-modes as the FGS transitions from instrument landing system Localizer (LOC) Capture to Localizer
Track) need not be annunciated." `LOC` is one annunciation from capture on. The gain change at the
FAF is not annunciated.

## 4. GS: arm, capture, track

### 4.1 Arm

- **`GS` arms with `APR` whenever the armed or active lateral is a front-course `LOC`**
  (`APVERTARM` `GS`, beside `ALT` when ALT SEL is ahead). It stays armed until it captures, the pilot
  cancels it (a press of `APR` with `GS` armed and `LOC` active cancels `GS` and keeps `LOC`, as a
  GFC 500's NAV press does, G5 guide p. 42), or `LOC` is lost.
- **`GS` never captures before `LOC` is active.** The GFC 500 AFMS (190-02291-02 Rev. 11, p. 4-6):
  "The glideslope cannot be captured until the localizer is captured." AC 25.1329-1C para 65c(4)
  (p. 52) allows the opposite but puts the terrain on the crew; a single pilot is better served by
  the GFC 500's rule.
- **With no glideslope received** by the time `LOC` captures, `GS` stays armed and `APMSG` says
  "APR: no glideslope on NAV1, LOC only" once. If one comes alive later it captures normally.

### 4.2 Capture

- **From below**, the designed case (AIM 5-4-5 note 2: "The ILS glide slope is intended to be
  intercepted at the published glide slope intercept altitude"; FAA-H-8083-16B: vectored "at an
  altitude that is not above the glideslope/glidepath"). With the glideslope received (`GSV` 1) and
  the needle off its peg, the capture starts when the height below the path is under 5 s of the
  path's descent rate, the time the flight-path law needs to reach that rate at 0.1 g through its
  2.5 s response. The height is `GSI x 0.7 deg x D`, D the distance to the glideslope antenna,
  `WPDIS` plus 1,000 ft. With no distance, at a quarter of full scale (the S-TEC 3100's "within 1/2
  dot (25%)", POG 87325 p. 3-12).
- **Through an ALT capture:** if the glideslope's capture starts while the ALT capture of
  `doc/flight_guidance.md` 4.4 runs, the glideslope wins (AC 25.1329-1C para 64g(2)(f): "If
  glidepath capture criteria are satisfied during altitude capture, then the FGS should transition
  to glidepath capture").
- **From above: the sources disagree, and this design takes the narrow path.** The GFC 500 AFMS says
  it "can capture the glideslope from above or below". The S-TEC 55X arms it only from below and
  allows a manual capture only within 20% above (POH 87109, p. 3-14, "DO NOT manually engage the
  glideslope mode if the aircraft is more than 20% above"). The SkyView HDX "will ignore the vertical
  need and simply fly through" (102949-017 Rev. Q, p. 8-34). Above the glideslope lie false paths:
  the lowest "at approximately 9 to 12 deg", with reversed needles (FAA-H-8083-15B p. 9-40). So `GS`
  captures from above **only within 0.2 of full scale of the centre, descending, and only with a
  distance** that puts the path the airplane is on within 0.75 to 1.5 times the glideslope's angle:
  the height above the threshold over D. A false path at 6 deg or more fails that test. Otherwise
  `GS` stays armed with "GS armed: above the glideslope", and the pilot descends in VS to capture it
  from below. The height above the threshold needs the runway's elevation; where the engine gives
  none, there is no capture from above. **This is a safety choice for Safety and Compliance's
  review.**

### 4.3 Track

- **The law:** `VS = -GS x tan(angle) + h / tau_v`, in fpm with GS in ft/min: the path's own rate at
  the groundspeed, plus the height below the path over `tau_v`. The angle is 3.0 deg unless the
  engine states the final's vertical angle. **tau_v is 6 s** (ALTTAU1 holds ALT on 5 s at attitude
  level), and the correction is clamped to +/-500 fpm about the path's rate, inside VSLIM1's limits.
  The flight-path law of `doc/flight_guidance.md` 3.6.4 flies it as it flies any `VS`, so the speed
  protection of 9.7 and its cautions apply unchanged.
- **With no distance after capture**, D is taken from the height above the runway when the engine
  gives the runway's elevation, `h_thr / tan(angle)`; with neither, from the needle alone at a fixed
  gain sized like the localizer's for 200 ft.
- **ALT SEL does not capture while `GS` flies.** The pilot sets it to the missed approach altitude
  above; a setting below is not flown to. AC 25.1329-1C para 31b (p. 23): no "automatic transition
  ... into incompatible or unintended modes".
- **The study** (section 10): from level at 2,000 ft, captures at 100 and 130 KTAS with no
  overshoot past the centre and distance errors of 40% either way. It modelled no vertical gust, so
  those are the capture's geometry, not its tracking in turbulence; APRXP1 measures that.

## 5. GPS to localizer

The press Bill made is the design case: GPS coupled on the approach's transition, the ILS tuned, the
airplane on or turning to the final course.

- **APR with GPS on the HSI** and a localizer tuned on NAV1 or NAV2 arms `LOC` and `GS` on that radio,
  read from its own keys (`NAV<n>CDI`, `NAV<n>CDIV`, `NAV<n>GSI`, `NAV<n>GSV`), and keeps flying
  GPS. The strip shows `GPS` active and `LOC` armed. It is refused with GPS guidance lost (section
  4.5's reasons) or with no localizer tuned.
- **The pilot moves the HSI to that radio (always).** That is a hand-over, not "nav source changed":
  - Where 3.2's capture holds, `LOC` captures at once. Bill's press at 05:15:29Z was on the course,
    needle at 0.35 of full scale, and would have captured.
  - Where it does not, the lateral becomes `ROL` with `LOC` still armed, said "APR: LOC armed,
    intercept it". That is the GFC 500's reversion on a manual switch (G5 guide section 3.3.5.4,
    p. 61: ROL when the "active navigation source manually switched"), with the arm kept.
  - A move to any other source drops it as VORNAV1 does.
- **Call 3: the switch made automatically at `LOC` capture.** With the call ruled yes, the guidance
  computer captures `LOC` on the armed radio while the HSI still shows GPS, writes `NAVSRC` to that
  radio in the same cycle, and says "LOC captured: HSI to NAV1".
  - **Precedent:** the TXi with a GFC 500 or 600 (190-01717-10 Rev. U p. 3-7, note 3: "The TXi CDI
    source automatically switches from GPS to LOC once the autopilot couples to the localizer"). The
    GTN Xi's "ILS CDI Capture: Auto Switch" (190-02327-03 Rev. H pp. 2-88, 3-143, 3-160) switches
    "within 1.2 NM left or right of the final approach course ... anywhere from 2.0 to 15.0 NM from
    the FAF", and on a GFC 600 only with "the flight director approach mode (LOC) ... armed by
    pressing APR".
  - **Conditions,** all of them: APR armed; `FPLAPRTYPE` ILS or LOC; the plan's active leg between the
    initial fix and the FAF, or on the final; the track within 105 deg of the course; the radio's
    localizer received.
  - **Never** on a back course, a VOR approach or the missed (the GTN's exclusions, p. 3-159), and
    never a switch away from a radio. Going back to GPS in the missed is MISSGPS1's (pyEfis#1220)
    question, and the two should be ruled alike.
  - **The writer.** `NAVSRC` today is written only by the pilot's heads and `state_persist`. The
    guidance computer would become an external writer of a pilot setting, as it is of `VSSEL`, with
    an `echo` cell in `writers.yaml` and a roadmap 9.1 amendment (ORG-019). Architecture's review
    rules whether that writer should be the guidance computer or the heads reacting to `APLAT`; this
    record proposes the guidance computer, because two heads would be two writers deciding the same
    thing.
  - **The wrong localizer.** With no key naming the approach's localizer, the switch cannot check it
    is the right one. APRLOCID1 (section 12) puts the ident and frequency on the bus from the pack
    (CIFP carries the recommended navaid, `IHKY` at KHKY, and the loader drops it today). Until then
    the auto-switch relies on the pilot having tuned and identified it, as a GTN does.
- **Without the switch** (call 3 ruled no), the second picture's message is "APR: select NAV1 on the
  HSI for LOC", said when the armed localizer's needle comes alive.

## 6. Loss, flags and retunes: warnings, not lockouts

| Event | While | Result | `APMSG` |
|---|---|---|---|
| Localizer flag (`CDIV` not 1, or `CDI` invalid) | `LOC` active | flown through on the last track asked for 2 s; then `ROL` wings level, and `GS` if active becomes `VS` at the rate flown | "LOC flagged: holding track", then "LOC lost: no NAV1 signal" |
| Glideslope flag (`GSV` 0, or `GSI` invalid) | `GS` active | 2 s; then `VS` at the current rate to 100 fpm, `VSSEL` set to it | "GS flagged", then "GS lost: no NAV1 glideslope" |
| Either flag | armed | stays armed | once: "LOC armed: no NAV1 signal" |
| A flag that flickers | any | the clock of its first flag, reset only after 3 s of good signal (VORNAV1's rule, Safety and Compliance AER-9200) | |
| `NAV<n>FREQ` changed | armed or active | dropped as a flag past its time, at once | "LOC lost: NAV1 retuned" |
| `NAVSRC` moved off the radio | `LOC` active | `ROL`; `GS` to `VS` | "LOC lost: nav source changed" |
| `NAVSRC` moved to the armed radio | GPS flying, `LOC` armed | section 5's hand-over | |
| `NAV<n>TYPE` no longer a localizer | any | as a flag | "LOC lost: no localizer on NAV1" |
| GPS guidance lost | GPS flying, `LOC` armed | section 4.5's `ROL`, `LOC` stays armed | "NAV lost: <why>; LOC armed" |

- **Why VS, not ALT, after a glideslope loss.** The GFC 500 holds the pitch ("If the Glideslope signal
  is lost, GS Mode will revert to Pitch Hold Mode and hold the last pitch attitude", G5 guide p. 65).
  `VS` at the current rate is that reversion in this guidance computer's vocabulary (its D2 engage
  default). ALT would level the airplane near the ground without being asked, and a climb is the
  pilot's go-around, not the autopilot's.
- **The caution tone.** AC 25.1329-1C para 45c (p. 27): "The loss of the Approach mode requires
  immediate flightcrew awareness ... If the autopilot remains engaged and reverts to a non-approach
  mode, an appropriate aural and/or visual alert should be provided." The strip's 10 s box and flash
  (para 44d(2)) is the visual; the aural is a CAS caution line, `APR LOST`, a new entry in crew
  alerting's catalogue (APRGS1). The GFC 500 flashes the lost mode yellow; pyEfis's strip flashes
  every new mode green. An amber flash on a reversion is a look, and Bill's.
- **No hold on a localizer.** There is no cone: the only held track is the 2 s of a flag.

### 6.4 The approach monitors

- **Approach mistrack.** Inside the FAF, coupled, a localizer or glideslope needle past 1 dot (0.4 of
  full scale) for 5 s raises `AP MISTRACK` with "LOC deviation" or "GS deviation", the existing
  caution with its repeating tone (FGCMON, APMON1). AC 25.1329-1C para 100 note (pp. 77-78): "a value
  of 1 dot on the displayed ILS/GLS deviation scale is considered a reasonable value for crew
  recognition". This is the system's own recognition that section 8's height loss needs (9.12's C5).
- **GPS against the localizer.** With the loaded approach's final as the active leg and a GPS fix, the
  GPS cross-track (`FPLXTK`) and the localizer's estimated cross-track should agree. A difference past
  1 dot's worth for 10 s raises "LOC and GPS disagree", a caution. It catches a wrong localizer, a
  wrong course and a false capture, which no needle check can. It needs the distance, so it runs only
  with an approach loaded (APRMON1).

## 7. What a pilot sees and presses on other autopilots

| | GFC 500 (G5 guide 190-01112-12 Rev. L; AFMS 190-02291-02 Rev. 11) | S-TEC 3100 (POG 87325, 4th Ed.) and 55X (POH 87109) | Dynon SkyView HDX (102949-017 Rev. Q) | This design |
|---|---|---|---|---|
| The press | APR arms LOC and GS; NAV flies a localizer with no GS | APR; GS arms by itself on an ILS (3100: "APRLOC ... Glide slope (GS) mode automatically arms") | NAV and VNAV; GS is VNAV's sub-mode | APR arms LOC and GS; NAV flies LOC only |
| LOC capture | at once under half scale, else armed | "APR automatically engages and tracks once the aircraft captures the inbound course" | when the needle "can be captured" | at once under half scale, else at the turn's lead |
| GS capture | only after LOC; from above or below | 3100: within 25%, above or below; 55X: armed only from more than 10% below | from below only; flies through from above | only after LOC; from below; from above only within 0.2 of centre with the geometry check |
| Switch from GPS | by the TXi or GTN, at coupling | not described | by the navigator, or the pilot's HSI SRC | the pilot's switch is a hand-over; the automatic one is call 3 |
| LOC lost | ROL, flashing yellow | FAIL flashing with the mode | not described | ROL, boxed flash, caution tone |
| GS lost | PIT, last pitch attitude | FAIL | not described | VS at the rate flown, boxed flash, caution tone |
| Back course | BC, "within 75 deg of the localizer backcourse" | 55X: REV key; 3100 only through an EFIS | | 9.3 |

## 8. The minimum use height

- **Today it is a limitation for the pilot, and no code enforces it** (Bill, 2026-12-28,
  fix-gateway#814: "documented, but not enforced by the code"). Every installation is one-gateway and
  flies the published Soft IFR heights: **500 ft above the ground on approach** (9.13). A coupled ILS
  is therefore disconnected by 500 ft, well above a 200 ft decision altitude: the pilot hand-flies the
  last 300 ft or more. The Hard IFR target, 200 ft, is not demonstrated (9.12).
- **For a coupled approach with a glideslope the method changes.** AC 23-17C, Figure 1's
  continuation, para b (p. 261): the minimum height for use is the lowest test altitude from which a
  malfunction and a recovery, started 1 s after recognition, keep the wheels above "a limit line lying
  below the glide slope, sloping upward at 29:1 from a point 15 feet above the runway threshold".
  APRMUH1 measures it on the stand-in and on X-Plane, with the approach mistrack caution of 6.4 as the
  credited recognition, and 9.12's table gains the row.
- **Call 2: how the crew is told.**
  - *Documented only:* the pyEfis wiki's "Limitations" gains the coupled-approach sentence, and
    nothing on the glass changes.
  - *Annunciated:* while `APR` is engaged, descending through the published approach height above the
    runway, pyEfis raises a CAS caution, "AP MIN HEIGHT", with its tone, and `APMSG` says "AP: minimum
    use height". Nothing disconnects. It needs the runway's elevation, which the engine has for a
    loaded approach but does not publish today (probably one key with a 9.1 block), and a height: the
    baro altitude with `BARO`, as every other height here. Recommended: a single pilot at an approach's
    bottom is looking outside, and the reminder costs one line.

## 9. What carries over

### 9.1 LPV and LNAV/VNAV

- **The same `APR`**: with GPS on the HSI and the engine offering a glidepath (`FPLVMODE` GP), APR
  arms `GPS` and `GP`, as the GFC 500 arms "GPS Mode ... automatically" with GP (G5 guide section
  3.3.5.6, p. 64).
- **Lateral: nothing new.** Section 4.5's GPS law already flies the final on `FPLXTK`, which the engine
  measures in nm with its approach scaling.
- **Vertical: section 4's law, simpler.** The engine's `FPLVDEV` is already the height off the
  glidepath in feet, with its full scale `FPLVDEVFS` and validity `FPLVDEVV`, so no distance is
  estimated. GP captures under the GFC 500's conditions (p. 55: "The active waypoint is at or after
  the final approach fix (FAF) ... Vertical deviation is valid ... The CDI is at less than full-scale
  deviation ... Automatic sequencing of waypoints has not been suspended").
- **What does not carry over:** the false-glideslope geometry (a GPS glidepath has none), and the
  switch of section 5 (no radio).
- **Open for the GP item:** whether an LNAV+V advisory glidepath is coupled as `GP` (Garmin couples
  it; its minima are an MDA). That is a question for Bill on that item, not here.
- **Call 1** is the order: this record designs both to the point where each build item can start.
  The recommendation is the ILS first, because that is the approach Bill could not couple, then GP
  reusing the vertical law. GP alone would be the easier build.

### 9.2 VNAV

`VNAV` from the engine's vertical profile stays section 12's separate item. `GP` is the final's
glidepath only.

### 9.3 Back course

- **`BC`**: the same localizer law on the front course plus 180 deg, with the needle's sign reversed
  (reverse sensing: AIM 1-1-9, "steer ... opposite the needle deflection"). `GS` is never armed.
- **Detected by geometry**, not by `NAVTYPE`: X-Plane never writes 3. APR or NAV with a localizer
  on the HSI and the track within 75 deg of the reciprocal of the front course (the GFC 500's rule,
  AFMS p. 4-12) arms `BC`. The pilot sets the front course on the HSI, as the AIM assumes.
- The automatic switch of section 5 never applies.

## 10. How it is tested

1. **The study behind the numbers** (`doc/evidence/aprils1/approach_sim.py`, `results.md`): a point
   mass at a fixed speed, rolling at 5 deg/s through a 0.7 s lag, with an ideal localizer and
   glideslope, first-order gusts and a beam bend, read 0.5 s late. It compares the VOR law, a fixed
   angular gain and the distance law, and the distance law under wrong distances. **It is not a flight
   model**: its roll response is quicker than X-Plane's SR22, and its vertical axis has no gust. It
   sizes the gains for AERO's review; it proves nothing about the airplane.
2. **Unit and sequence tests on the stand-in** (CI): an ILS fixture that writes `NAV<n>CDI`, `CDIV`,
   `GSI`, `GSV` and `TYPE` from the stand-in's position against a runway, with full scale, course
   width, a glideslope antenna, false glideslopes at 6 deg (reversed) and 9 deg, a beam bend, flags,
   flicker and a retune. The KHKY RWY 24 geometry from the pack is the default case. Every mitigation
   in section 11 has its test there.
3. **SITL** (`tests/sitl/run.py`): an `approach` sequence with the same fixture, on ArduPlane SITL and
   on the stand-in, under `KNOWN_FAILURES`' discipline.
4. **X-Plane on the Beelink** (APRXP1): the KHKY ILS RWY 24 via BZM, coupled from the procedure turn
   to the published height, in X-Plane's own radio. Runs: the pilot's switch; the automatic switch, if
   ruled; a glideslope intercepted from above; a glideslope failed mid-approach (X-Plane's failure
   menu); a crosswind. The evidence is the needles against time, the modes and `APMSG`, and the count of
   the pilot's presses against the 2026-12-31 log.

## 11. Hazard rows, for Safety and Compliance

Proposed for pyEfis `docs/safety/fha_avionics_stack.md` beside `doc/flight_guidance.md` section 14's
AP rows. The severities are proposals for Safety and Compliance's review, on section 14's method
(IFR, Class I, AC 23.1309-1E Appendix 1). No row credits a mitigation without its test.

| Row | Failure | Mechanisms | Sev. (proposed) | Mitigation | Its test |
|---|---|---|---|---|---|
| APR-1 | Coupled to a false or wrong glideslope, the airplane below the safe path | A false path above captured from above; a glideslope captured off the localizer; a reversed-sense lobe | Haz; Cat near terrain | GS only after LOC (4.1); from above only within 0.2 of centre with the angle check (4.2); GS mistrack caution (6.4) | fixture lobes at 6 and 9 deg from above: never captures; GS armed before LOC: never captures; a capture from above at 1.2 x the angle: captures |
| APR-2 | Coupled to the wrong localizer or course | Another runway's or airport's localizer tuned; a course set wrong; a back course sensed as front | Maj; Haz in IMC near terrain | Reverse-sense refusal past 105 deg (3.1); course plausibility warning and the integral (3.2, 3.3); GPS against localizer (6.4); ident check once APRLOCID1 exists | a parallel localizer 1,000 ft over: the disagree caution within 10 s of the final; a course 10 deg wrong: warned, and tracked within 0.1 of full scale in 60 s; a reciprocal track: refused |
| APR-3 | An approach mode lost or stale without the crew knowing | Flag flown through; flicker; retune; the needle frozen | Maj without warning | 2 s then reversion, boxed flash, `APR LOST` tone (6); the flicker clock; a frozen needle fails its tol | flag at 2.1 s: reverted and said; flicker 1.5 s of 2: lost on the first flag's clock; a frozen `NAV1CDI`: lost at its tol |
| APR-4 | Lateral or vertical oscillation near the runway | Gain too high as the beam narrows; a distance wrong; a beam bend | Maj | Distance-scheduled gain and its fallback (3.3); T and tau_v set by AERO; approach mistrack (6.4) | the stand-in fixture with distance +/-40% and a 0.1 bend: within 1 dot inside 1.5 nm in 3 kt gusts, p95 of 40 seeds |
| APR-5 | An uncommanded or wrong source change | The automatic switch to the wrong radio, or at the wrong time | Maj | Only with APR armed, an ILS or LOC loaded, between the IF and the runway, said at once; never away from a radio (5) | switch conditions each false in turn: no switch; a switch always says so |
| APR-6 | Coupled below a safe height | Used below the minimum use height on approach | Haz | The limitation (8); call 2's caution if ruled; APRMUH1's measured height | the caution at the published height, descending, once; none climbing |
| APR-7 | The speed lost on the glideslope | A descent at fixed power; the pilot's throttle | as AP-7 | FGCSPD's protection flies under `GS` as under `VS` (4.3) | `GS` at idle power: the speed caution, then `VS` at the rate its speed was held at, as IAS does |
| APR-8 | Vertical guidance followed off the lateral path | The localizer lost with the glideslope still good | Haz | `GS` drops with `LOC` (6) | LOC flag with GS good: both dropped at 2 s |

## 12. Build items

Each is one repo and one PR, none larger than M. Order: APRLOC1, APRGS1, APRXFER1, APRXP1,
APRMUH1; APRMON1 and APRLOCID1 after APRGS1; APRBC1 and APRGP1 after APRXP1; APRMUHA1 only if call 2
is annunciated.

| Row | Repo | Size | What | Architecture | Depends on |
|---|---|---|---|---|---|
| **APRLOC1** | fix-gateway | M | `NAV` on a front-course localizer flies `LOC`: the law with its distance and fallback, the capture and its lead, the course check and integral, the reverse-sense refusal, the flags, the retune (3, 6); the ILS test fixture (10.2). Replaces "is a localizer, no approach mode" | Inside the guidance plugin; reads `NAV<n>TYPE`, `FPLAPRTYPE`, `FPLAPR`, `WPDIS`, `FPLfFLAGS`, `FPLfCRS`; no new key | this record |
| **APRGS1** | fix-gateway | M | `APR` in `BUILT` and `APCAPS`; `GS` armed, captured from below and from above (4.2), tracked (4.3); the ALT SEL rules; the reversions to `VS`; `APR LOST`; the approach mistrack rows (6.4); the SITL `approach` sequence | Inside the guidance plugin; `APVERTARM` carries `GS` (in the vocabulary); `APCAPS` offers `APR`, which the head lights already; one new CAS entry, `APR LOST` (crew alerting's catalogue) | APRLOC1 |
| **APRXFER1** | fix-gateway | S | GPS to localizer (5): `LOC` armed on the approach radio while GPS flies; the pilot's switch as a hand-over; **the automatic switch only if call 3 is yes** | The guidance computer reads `NAV<n>*` beside the selected keys. If call 3 is yes: an external writer of `NAVSRC` with an `echo` cell and a roadmap 9.1 amendment (Architecture, ORG-019) | APRGS1, call 3 |
| **APRXP1** | fix-gateway | M | The X-Plane kit and evidence of 10.4; T and tau_v confirmed | Evidence only; no runtime change | APRXFER1 |
| **APRMUH1** | fix-gateway | M | The coupled-approach minimum use height by AC 23-17C's 29:1 method, on the stand-in and X-Plane, with 6.4's caution credited or not by Safety and Compliance; 9.12's table gains the row | Evidence and `doc/flight_guidance.md` 9.12; no key | APRGS1 |
| **APRMUHA1** | pyEfis, with a fix-gateway part | S | "AP MIN HEIGHT": the caution at the published approach height while APR is engaged (8), **only if call 2 is annunciated** | The runway's elevation on the bus from the engine (probably one key, 9.1 block); a CAS entry | APRGS1, call 2 |
| **APRMON1** | fix-gateway | S | GPS against the localizer (6.4) | Inside the guidance plugin; reads `FPLXTK`; a CAS line in `AP MISTRACK`'s family | APRGS1 |
| **APRLOCID1** | fix-gateway, with a makerplane-data part if the pack must carry it | S | The loaded approach's localizer ident and frequency on the bus from CIFP's recommended navaid; the guidance computer arms and switches only to the matching radio, and warns on a mismatch with `NAV<n>ID` | Two new keys written by the flightplan plugin, each one writer, with a 9.1 block (Architecture drafts, ORG-019) | APRGS1 |
| **APRBC1** | fix-gateway | S | Back course (9.3) | Inside the guidance plugin; no key | APRXP1 |
| **APRGP1** | fix-gateway | M | `GPS` and `GP` on LPV and LNAV/VNAV (9.1) | Inside the guidance plugin; reads `FPLVMODE`, `FPLVDEV`, `FPLVDEVFS`, `FPLVDEVV`, `FPLAPRLVL`; no key | APRGS1, call 1 |
| **APRWIKI1** | pyEfis | S | The pilot's Autopilot page: APR, LOC, GS, the switch, the reversions, the limitation | Docs only | APRGS1 |

## 13. Bill's calls before the build

| # | Call | Recommendation | Asked by |
|---|---|---|---|
| 1 | Build the ILS first, or GPS approaches (LPV) with it? | The ILS first, then GP reusing its vertical law: this record designs both | the card on AER-9629 |
| 2 | The minimum use height while coupled: documented only, as today, or also annunciated? | Annunciated, a caution with no disconnect (8) | the card |
| 3 | May APR move the needles from GPS to the localizer by itself, at the capture? | Yes, said on the glass, under section 5's conditions; the pilot's own switch is a hand-over either way | the card |

Looks that stay Bill's and are not asked here: an amber flash on a reversion (6), and the wording of
every `APMSG` text above (drafted by AVIONICS).

## 14. Sources

- Bill's flight, 2026-12-31: `~/pturn1_flight_2026-12-31.jsonl` on the Beelink, transitions and needle
  values read for this record; maos-workspace `makerplane/LOG.md`, 2026-12-31.
- This repo: `doc/flight_guidance.md` sections 4.4, 4.5, 6, 9.12, 9.13, 12, 14;
  `doc/plugins/guidance.md`, "NAV" and "NAV on a VOR"; `src/fixgw/plugins/guidance/computer.py`
  (`_vor`, `_nav_laws`, `_source_changed`, `_caps`), `laws.py`, `station.py`;
  `src/fixgw/autopilot_names.py`; `src/fixgw/config/database/ahrs.yaml`, `flightplan.yaml`;
  `src/fixgw/config/connections/xplane.yaml`, `compute.yaml`; `src/fixgw/plugins/sdr_vor/`.
- AC 25.1329-1C Chg 2, 2026-02-13 (maos-workspace corpus): paragraphs 31b (p. 23), 44c(4), 44d(1),
  44d(2) (p. 26), 45c (p. 27), 64g(2)(f), 65c (p. 52), 100 note (pp. 77-78), 101f(2).
- AC 23-17C, 2011-11-17, the section on 23.1329: Figure 1's continuation, para b (p. 261).
- AIM, 2026-07-09 with Changes 1-3: 1-1-9 b.2, b.5, c.2-c.4; 5-4-5 note 2.
- FAA-H-8083-15B pp. 9-36, 9-37, 9-40; FAA-H-8083-16B (vectored not above the glideslope).
- Order 8260.3G, Appendix E (localizer width at the threshold).
- ICAO Annex 10 Vol I, 3.1.1 (course sector 0.155 DDM, glide path sector 0.175 DDM), 3.1.3.7.1,
  3.1.3.7.4 Note 3.
- Garmin G5 Pilot's Guide for Certified Aircraft (GFC 500), 190-01112-12 Rev. L, 2023: Table 3-2
  (p. 43), p. 42, 3.3.3.2 (p. 46), 3.3.4.7-3.3.4.8 (pp. 55-57), 3.3.5.4 (p. 61), 3.3.5.5.3 (p. 63),
  3.3.5.6 (p. 64), 3.3.5.8 (p. 65), 3.3.5.9 (p. 66). static.garmin.com/pumac/190-01112-12_0l.pdf
- Garmin AFMS, GFC 500 in Textron 172, 190-02291-02 Rev. 11: pp. 3-5, 4-6, 4-7, 4-12.
- Garmin TXi Pilot's Guide 190-01717-10 Rev. U: p. 3-7 note 3, p. 3-64.
- Garmin GTN Xi Pilot's Guide 190-02327-03 Rev. H: pp. 2-88, 3-143, 3-159, 3-160.
- S-TEC 3100 Pilot Operating Guide, doc 87325, 4th Ed., 2024-08: 3.7.4 (pp. 3-9 to 3-12), 3.11.
- S-TEC System Fifty Five X POH, 87109, 4th Ed., 1st Rev. 2008-03-01: pp. 3-5, 3-13 to 3-15, 3-17.
- Dynon SkyView HDX Pilot's User Guide, 102949-017 Rev. Q, 2025-08: pp. 8-27, 8-32, 8-34, 8-38, 8-39.
- Searched and silent on GA localizer and glideslope tracking tolerances: AC 25.1329-1C (it points to
  AC 20-191 and AC 20-138, not in the corpus for this), AC 23-17C, the AIM. The numbers in sections 3
  and 4 are proposals sized by the study, not requirements.
