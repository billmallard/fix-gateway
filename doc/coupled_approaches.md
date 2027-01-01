# Coupled approaches: APR on an ILS, and what carries over to GPS (APRILS1)

**Status:** design record, 2027-01-01, AVIONICS (AER-9629, fix-gateway#900, backlog APRILS1,
capability CAP-503). **Nothing here is built**, and no key named here exists unless the text says
it does. It designs section 12 of `doc/flight_guidance.md`, "Coupled approaches", and amends no
other section's rules.
**Reviewed** on fix-gateway#904 at `b9abfc62`, and every finding is folded in, each marked where it
changed the text:
- Safety and Compliance (AER-9644), 15 findings, marked "S&C n";
- AERO (AER-9643), 11 findings, marked "AERO n";
- Architecture (AER-9642), 9 findings, marked "Arch n".

Safety and Compliance re-read the fold at `0e86f6f1` (AER-9648). Its items A to F are folded too,
marked "S&C re-read A" and so on.

**Bill ruled all six calls of section 13 on 2027-01-01**, each as recommended (card on AER-9629,
"accept all three" relayed in session). The text below is written as ruled.
**Simulator only**, like everything in the guidance computer: FGCDISC's bench gate
(`doc/flight_guidance.md` 9.10) stays in front of any servo.

**Why.** On 2026-12-31 Bill flew the KHKY ILS RWY 24 on the X-Plane bench, his first approach on a
localizer with this system. The autopilot flew the procedure turn coupled on GPS.
- At 05:15:29Z he moved the HSI from GPS to NAV1. He was level at 3,770 ft and already on the 241
  final course: GPS cross-track 0.01 nm, the localizer needle at 0.35 of full scale.
- NAV dropped to ROL ("NAV lost: nav source changed"). The guidance computer refuses a localizer on
  purpose ("NAV1 is a localizer, no approach mode"), and there was no approach mode to engage.
- He flew the localizer in HDG, then disconnected at 2,400 ft and hand-flew it to the runway.

The source is the once-a-second log, `~/pturn1_flight_2026-12-31.jsonl` on the Beelink, read for
this record.

---

## 0. What the pilot sees

The KHKY ILS RWY 24 via BZM, flown with this design. The pictures are pyEfis's shipped mode strip,
drawn with the states below set by hand (`doc/evidence/aprils1/`, "Pictures").

![The mode strip in each APR state, 2x nearest-neighbour](evidence/aprils1/apr_strip_states.png)

| The pilot does | The mode strip shows | `APMSG` | The guidance computer flies |
|---|---|---|---|
| On the procedure turn, coupled on GPS, ILS 106.4 tuned on NAV1, the ILS loaded, presses **APR** | `GPS`; `LOC` armed in white. `ALT 3800`; `GS` armed in white | "APR: LOC and GS armed on NAV1" | The GPS plan, as today. It watches NAV1's needles beside it |
| Nothing. The turn inbound brings the localizer needle off its peg, agreeing with GPS | `LOC` boxed and flashing for 10 s. `ALT 3800`; `GS` armed | "LOC captured: HSI to NAV1" (with the automatic switch, call 3) | The localizer: a course over ground from its needle, the gain set by the distance to the threshold (section 3) |
| Nothing. The glideslope needle comes down to centre | `LOC`; `GS` boxed and flashing | | The glideslope: a vertical speed that follows the path, from its needle and the distance (section 4) |
| Sets ALT SEL to the missed approach altitude, 3,000 | `LOC`; `GS` | | Unchanged: ALT SEL does not capture while `GS` flies |
| Reaches the published minimum use height, coupled | unchanged | "AP: minimum use height", with the caution (call 2, ruled annunciated) | Unchanged: nothing disconnects on height (Bill, 2026-12-28) |
| Thumbs the disconnect switch and lands, or goes missed | `AP` flashes, then clears (APDISC1) | | Nothing |

What goes wrong, and what the pilot sees then (rows 5 to 8 of the picture):

- **A LOC approach loaded, or a localizer with no glideslope.** The strip shows `LOC` and the
  vertical mode the pilot had. With a LOC approach loaded `GS` never arms, even if a glideslope is
  received: the pilot loads the LOC approach because the glideslope is out of service or not
  authorised (S&C 10).
- **The glideslope lost for more than 2 s.** `GS` becomes `VS` at the rate it was flying, boxed and
  flashing, with "GS lost: no NAV1 glideslope" and the `APR LOST` caution. The caution repeats until
  acknowledged.
- **After any approach reversion the descent continues.** Nothing in the guidance computer ends it
  unless Bill rules the floor (call 4, S&C 1).
- **The localizer lost for more than 2 s.** `ROL` wings level and `VS`, both boxed and flashing,
  with "LOC lost: no NAV1 signal" and the same caution.
- **Above the glideslope when `LOC` captures.** `GS` stays armed, with "GS armed: above the
  glideslope". It captures from above only near the centre, and only where the geometry rules out a
  false glideslope (section 4.2).

## 1. The design in one page

1. **`APR` is a request the guidance computer already names** (`REQUESTS` in
   `src/fixgw/autopilot_names.py`), and the modes it produces are already in the vocabulary: `LOC` and
   `BC` lateral, `GS` and `GP` vertical.
   - The head already lights its `APR` key from `GS` or `GP`, active or armed, and its `NAV` key from
     `LOC` and `BC`.
   - pyEfis's mode strip shows whatever `APLAT`, `APLATARM`, `APVERT` and `APVERTARM` carry, so the
     pictures above needed no display change. **No new mode name and no new lamp rule** (Arch 9).
   - One consequence follows from the lamp rule as written, so nobody "fixes" it. With an ILS loaded
     and no glideslope received, `GS` stays armed, so the `APR` key reads armed all the way to the
     runway. A `NAV` press on a localizer lights `NAV` alone.
2. **`NAV` with a front-course localizer on the HSI flies `LOC`, lateral only** (the GFC 500's
   localizer-only approach, section 7).
   - **`APR` arms `LOC`, and `GS` with it only when an ILS approach is loaded** (S&C 10).
   - `GS` captures only after `LOC` is active.
3. **The approach's facts are the flight plan engine's** (Arch 1). The engine already finds the
   approach in the procedures pack. A new item, APRFACTS1, publishes the facts as keys, and the
   guidance computer reads no staged slot keys:
   - the distance to the threshold;
   - the cross-track from the final course;
   - the final course;
   - the vertical angle;
   - the threshold elevation and its crossing height;
   - the localizer's ident.
4. **The localizer law is the GPS law on an estimated cross-track.** The needle is an angle, and the
   cross-track it stands for grows with the distance to the antenna.
   - The guidance computer turns the needle into feet with the engine's distance to the threshold. It
     then flies section 4.5's law, `TRK = DTK + atan(XTK / (GS x T)) + I`.
   - T is 20 s far out, ramping to at least 12 s over about 1 nm across the FAF (AERO 2).
   - I is a slow integral that takes out a standing course error (AERO 3).
   - With no approach loaded it falls back to a fixed angular gain sized for the threshold.
   - **VORNAV1's VOR law is never used on a localizer.** On a localizer it equals T = 4.6 s at 0.2 nm,
     below the track loop's own 5.2 s (AERO 8).
5. **The glideslope law is the ALT capture's shape on a moving target**: a vertical speed that is the
   path's own rate at the groundspeed, plus the height off the path over 6 s. The flight-path law flies
   it as it flies any `VS` (section 4).
6. **GPS to localizer (section 5).** APR pressed with GPS on the HSI keeps GPS flying and arms `LOC`
   on the radio tuned to a localizer. That radio's own keys are read from then on (Arch 4).
   - **Always:** the pilot's move of the HSI to that radio is a hand-over, not a loss.
   - **Call 3:** at `LOC` capture the guidance computer moves the HSI to the radio itself, once, and
     says so. This is gated on GPS agreement and the GTN's distance gates (S&C 13).
7. **A localizer that disagrees with GPS is never captured** (S&C 6). This catches the commonest
   wrong localizer: the opposite end of the same runway on the same frequency.
8. **Every loss is said and none is held** (section 6). A flag past 2 s drops the mode, as VORNAV1
   does, with a repeating caution (AC 25.1329-1C para 45c).
   - The descent after a reversion is a hazard row of its own, APR-9 (S&C 1).
   - Call 4 asks whether the reverted `VS` levels at the minimum use height.
9. **The approach monitors** (6.4): one verdict key with a CAS line per cause (Arch 7). The causes:
   - below the glideslope;
   - the approach mode lost;
   - the glideslope against the height (S&C 5);
   - the localizer against GPS;
   - the minimum use height.
10. **The minimum use height stays a limitation** (section 8).
    - Whether it is also annunciated is call 2.
    - A coupled ILS gets its own figure by AC 23-17C's 29:1 method before the Hard IFR 200 ft is
      claimed for it.
11. **GPS approaches (LPV, LNAV/VNAV) reuse all of it, and are simpler** (section 9): the engine's
    vertical deviation is already in feet.
    - Back course needs its own distance rule (AERO 10).

## 2. What it reads

**Today's keys** (`src/fixgw/config/database/ahrs.yaml` and `flightplan.yaml`):

| Key | What for | Notes |
|---|---|---|
| `NAVSRC` | Only the fact "the HSI shows radio n" | 0 NAV1, 1 NAV2, 2 GPS, 3 GPS2. Written by the pilot, restored at boot. Not the law's input (Arch 4) |
| `NAV<n>TYPE` | A localizer is tuned on that radio | 2 LOC, 3 LOC back course. X-Plane maps both its ILS (4) and its standalone LOC (5) to 2, and never writes 3 (`connections/xplane.yaml`). **No key says whether a glideslope exists** |
| `NAV<n>CDI` | The localizer needle | +/-1 is full scale, 2.5 dots: X-Plane's `hdef_dot` x 0.4; the SDR receiver's DDM / 0.155. Positive: fly right |
| `NAV<n>CDIV` | The localizer is received | from X-Plane's `display_horizontal` |
| `NAV<n>GSI` | The glideslope needle | +/-1 full scale; positive below the path (fly up) |
| `NAV<n>GSV` | The glideslope is received and the localizer valid | `min(NAV<n>DH, NAV<n>GSNF)` in compute |
| `NAV<n>CRS`, `COURSE` | The pilot's course | The desired track only with no approach loaded (3.2) |
| `NAV<n>FREQ` | A retune | as VORNAV1 |
| `NAV<n>SUPP` | A supplemental receiver | coupled, and said at the press (Bill, AER-6245: "no adapter ever refuses NAV, LOC or APR coupling on `NAVSUPP` = 1") |
| `NAV<n>ID` | The decoded ident | **written only by X-Plane** (`writers.yaml`). `sdr_vor` writes no ident, so the ident check works on the bench only (Arch 5) |
| `FPLAPRTYPE` | The loaded approach's type | The editor's stated fact, used as a gate (Arch 1): ILS, LOC, LDA, SDF, ... |
| `FPLAPR` | The approach is armed, active or missed | engine output |
| `FPLCRS` | The desired track on the final leg | engine output, on the same `MAGVAR` terms as NAV's GPS law (Arch 2) |

**Once LOC is armed on radio n, the guidance computer reads radio n's own keys throughout**, armed and
active (Arch 4). That means `NAV<n>SUPP` and `NAV<n>TYPE`, not the selected `NAVSUPP`, `NAVTYPE`,
`CDI` or `GSI`. So a change of what the HSI shows is never a change of the law's input. The guidance
reader cells on those rows go into `writers.yaml` with the build.

**New keys from the engine (APRFACTS1, Arch 1).** Each key has one writer, the flightplan plugin. Each
comes from the `procedures_pack.look_up` that already runs, and each is failed when the look-up
fails, with no approach, and in the missed. Names are Architecture's to settle in the 9.1 block.

| Fact | Notes |
|---|---|
| Distance to the runway threshold, nm | A straight line from the position, not along the plan, which a procedure turn inflates (AERO 1). Valid on both sides of the FAF |
| The FAF's distance from the threshold | For T's ramp (AERO 2) |
| Cross-track from the final course extended, ft | Valid on both sides of the FAF. For the GPS agreement (S&C 6) and the switch's gate (S&C 13) |
| Final course | On the engine's terms. After CRSVAR2 (fix-gateway#898) the engine is the one place a coded course becomes true (Arch 2) |
| Coded vertical angle, deg | already read for GP (`procedures_pack.py:151`) |
| Threshold elevation and crossing height, ft | already read for the TCH (`procedures_pack.py:155`) |
| Localizer ident | the pack's `legs.recd_navaid` (makerplane-data `packtools/build/procedures.py:105`); no pack change (Arch 5) |
| Localizer frequency | **not in the pack.** Empty until APRLOCFRQ1 (makerplane-data) lands; an older pack reads empty, in the `OLD_PACK` pattern |

A MAP that is not the runway (a LOC approach whose MAP is a DME fix) is the engine's case, already
refused as `NOT_RUNWAY_MAP` (`procedures_pack.py:69`). The guidance computer never sees a wrong
anchor.

## 3. LOC: arm, capture, track

### 3.1 Arm

- **`NAV` or `APR` with a front-course localizer on the HSI.** `LOC` engages at once when the needle
  is within half scale, closing or steady, the GFC 500's rule (G5 guide 190-01112-12 Rev. L section
  3.3.5.8, p. 65: "If the localizer deviation is less than half-scale when the APR Key is pressed, the
  autopilot will activate LOC Mode"). Elsewhere it arms `LOC` (`APLATARM` `LOC`) over the lateral
  mode the airplane has, and captures at 3.2's point.
  - The immediate engagement carries 3.2's GPS agreement, before and after, like any capture (S&C
    re-read A).
  - The immediate engagement takes no account of the cut (AERO 4). Near the FAF, with a cut steeper
    than 45 deg, it overshoots by geometry: the lead at a 90 deg cut is about 3,560 ft at 100 KTAS,
    against 935 ft of half scale. The GFC 500 rule has the same limit. It is not a designed case.
- **`APR` with GPS on the HSI** (section 5) arms `LOC` on the approach radio:
  - the radio whose `NAV<n>TYPE` is 2, when only one is;
  - when both are, the one matching the engine's localizer frequency;
  - with no frequency on the bus and the two radios on different frequencies, the arm is refused:
    "APR: two localizers tuned, select one on the HSI". "NAV1 first" would arm a stale NAV1 over the
    right NAV2 (S&C 13).
- **`LDA` and `SDF` approaches.** An SDF is 6 or 12 deg wide and not tailored, and an LDA need not
  point at the runway (AERO 10). So the distance law is restricted to `FPLAPRTYPE` ILS and LOC. An SDF
  or LDA gets the angular fallback of 3.3, lateral only, with no `GS` and no automatic switch.
- **Refused, said on `APMSG`:**
  - no localizer on the HSI or, from GPS, on either radio ("APR: no localizer tuned");
  - the track more than 105 deg from the course ("APR refused: flying away from the localizer"). This
    is the GFC 500's inhibit, same page: "LOC/ILS approach captures are inhibited if the difference
    between aircraft heading and localizer course exceeds 105";
  - no magnetic variation.

### 3.2 Capture

- **Only inside the needle's full scale**, `|CDI|` under 0.95, closing. ICAO Annex 10 Vol I
  3.1.3.7.4 Note 3: "the localizer capture level of automatic flight control systems is to be set at
  or below 0.175 DDM in order to prevent false localizer captures". 0.95 of the 0.155 DDM full scale
  is 0.147 DDM (AERO 4).
- **Never against GPS (S&C 6).** The condition applies where the engine's cross-track from the final
  course extended is past 300 ft (a proposal). There, a localizer whose estimated cross-track has the
  other sign is not captured: "LOC not captured: disagrees with GPS".
  - Why it is needed: the ILS at the opposite end of the same runway often shares the frequency, and
    only one end radiates at a time. Inbound on it, the airplane is on that localizer's back course,
    with the needle reversed. The 105 deg check passes, because it compares the track with the
    intended course.
  - Only this condition or an ident check sees it, and the ident exists only on the bench (section 2).
  - **The check stays armed after the capture** (S&C re-read A). Near the centreline both estimates
    are small, so the opposite end's localizer can be captured inside the 300 ft exemption. Its
    reversed needle then drives the airplane away, and the engine's cross-track grows past 300 ft.
    Once it has, a localizer estimate of the other sign for 2 s (a proposal) loses `LOC` as a flag
    past its time: "LOC lost: disagrees with GPS". Bill's own press was about 60 ft off the
    centreline, inside the exemption, so this is the design's own case.
  - With no approach loaded there is no such check. That is a stated residual (S&C 10).
- **With a distance:** the capture starts when the estimated cross-track is inside the turn's lead
  from the current cut: `XTK <= R (1 - cos cut) + GS x 1.5 s x sin cut`.
  - R is the radius at the bank the law will fly, `min(15, laws.bank_limit(tas))` (AERO 4). The 1.5 s
    is half of a 5 deg/s roll-in.
  - With a standard-rate bank limit (about 15 deg at 100 KTAS), a 90 deg cut 0.6 nm off at 7 nm
    overshot 0.62 of full scale in the corrected study. A cut steeper than 45 deg near the FAF is not a
    designed case.
- **With no distance:** at two-thirds of full scale, closing. From a 30 deg cut it captured with no
  overshoot in the study.
- **The desired track** depends on where the airplane is:
  - on the final leg, the engine's `FPLCRS`;
  - before the final leg, APRFACTS1's final course;
  - with no approach loaded, the pilot's `COURSE` (Arch 2).
  - With an approach loaded, a `COURSE` more than 5 deg from the engine's final course says "LOC
    course: set CRS 241" once. It is a warning, not a refusal: the HSI's pointer is what the pilot
    reads.

### 3.3 Track, and the gain as the beam narrows

**The geometry.** Every localizer's width is tailored to 700 ft at the threshold (AIM 1-1-9 b.2;
Order 8260.3G, Appendix E: "+/-350 feet each side of centerline at RWT"), and is up to 6 deg wide in
all (Annex 10 3.1.3.7.1).
- So full scale is 350 ft at the threshold, and at a distance x before it, `350 ft x (x + L) / L`. L
  is the threshold's distance from the antenna: the runway's length plus about 1,000 ft.
- With L = 7,000 ft, full scale is 1,870 ft at the FAF of a 5 nm final, and 530 ft at a 200 ft
  decision altitude about 0.6 nm out.
- A fixed gain on the needle is therefore three and a half times as steep, in feet, at the decision
  altitude as at the FAF.

**The law.**

- **With a distance** (APRFACTS1's distance to the threshold, x):
  - `XTK = CDI x 350 ft x (x + L) / L`, with L taken as 7,000 ft unless the pack states the runway's
    length. The study's tracking was insensitive to an L between 4,000 and 11,000 ft. With L
    underestimated, the capture overshoot rose to 0.20 of full scale.
  - Then `TRK = DTK + atan(XTK / (GS x T)) + I`, the sum clamped to 45 deg.
- **T** (AERO 2):
  - 20 s far out, the GPS law's;
  - ramping over about 1 nm across the FAF to **T_near = the greater of 12 s and 2.3 x V / (g x k)**
    at the approach speed, k being `FD_BANK_GAIN`. That keeps the cross-track loop's damping at 0.75
    or better over the track loop's own time constant, `V / (g k)`: 5.2 s at 100 KTAS, 6.8 s at 130.
  - The ramp is keyed to APRFACTS1's distances, not to `FPLAPR` 2, which goes active "within the
    ramp before" the FAF.
  - If APRXP1 measures X-Plane's track loop at over 6 s, T_near rises with the rule. AERO's runs show
    that costs nothing at the needle.
- **I** (AERO 3):
  - It reaches 1 deg after 30 s at a standing 100 ft, and is clamped to **+/-15 deg**.
  - It starts at zero at each capture, and is frozen for 20 s after it, while a flag is flown through,
    and while the 45 deg intercept clamp is active.
  - Its job is what the desired track leaves: an offset localizer (up to 3 deg), or a course published
    on an old variation. AERO: a 3 deg error with no integral reads 0.29 of full scale at 0.6 nm,
    1.2 displayed dots, a mistrack caution on every such approach; with I it reads 0.16.
- **With no distance** (no approach loaded, an SDF or LDA, or the facts failed):
  - A fixed angular gain, 15 deg of intercept per full scale: a time constant of 9.3 s at 0.2 nm and
    about 70 s at 9 nm (AERO 8).
  - The press says "APR: no ILS loaded, LOC only by the needle".
- **The roll command** keeps ROLLIN1's 5 deg/s and HDG's bank limit, as every lateral mode but LVL
  does.

**Why not the VOR law** (AERO 8). On a localizer, `laws.vor_deviation`'s 10 deg full scale and 3 deg
per deg are 30 deg of intercept per full scale.
- At 0.2 nm from the threshold, where full scale is about 411 ft, that equals T = 4.6 s. That is below
  the track loop's own 5.2 s, a damping ratio of about 0.47 before any lag.
- The study confirms it: 1.4 deg RMS of bank in the last 1.3 nm against 0.7, and 3.5 deg RMS with four
  reversals on a bent beam.
- Its station passage logic also reads `TOFROM` 0 as a flag, and a localizer has no TO/FROM.

**What T trades** (AERO 2). On a real beam the needle near the threshold is set by the bends, not by
the gain. AERO reran the study with Annex 10's Cat I bend envelope: 0.031 DDM (0.2 of full scale) to
point A, tapering to 0.015 DDM at point B (Annex 10 Vol I 3.1.3.4.1, checked for this record).

| T inside the FAF | Worst needle, last 1.3 nm | Bank RMS | Reversals |
|---|---|---|---|
| 8 s | 0.26 | 2.5 deg | 2 |
| 12 s | 0.26 | 1.5 deg | 1 |
| 16 s | 0.25 | 1.1 deg | 0 |

A tighter T buys only bank activity. 12 s is the floor.

### 3.4 Sub-modes

AC 25.1329-1C para 44d(1) (p. 26): "sub-modes that are not operationally relevant (for example,
sub-modes as the FGS transitions from instrument landing system Localizer (LOC) Capture to Localizer
Track) need not be annunciated." `LOC` is one annunciation from capture on. T's ramp at the FAF is not
annunciated, and it moves the track asked for by no more than a step would (AERO 2).

## 4. GS: arm, capture, track

### 4.1 Arm

- **`GS` arms with `APR` only when an ILS approach is loaded (`FPLAPRTYPE` ILS) and APRFACTS1's facts
  are present, and the armed or active lateral is a front-course `LOC`** (S&C 10).
  - It shows as `APVERTARM` `GS`, beside `ALT` when ALT SEL is ahead.
  - It stays armed until it captures, until the pilot cancels it, or until `LOC` is lost. A press of
    `APR` with `GS` armed and `LOC` active cancels `GS` and keeps `LOC`, as a GFC 500's NAV press does
    (G5 guide p. 42).
  - With no ILS loaded, `APR` arms `LOC` only and says so. That configuration has none of the monitors
    the hazard rows credit: no FAF, no GPS agreement, no height cross-check and no runway elevation.
  - With a LOC, LDA or SDF approach loaded, `GS` never arms, even with a glideslope received.
- **`GS` never captures before `LOC` is active.** The GFC 500 AFMS (190-02291-02 Rev. 11, p. 4-6):
  "The glideslope cannot be captured until the localizer is captured." AC 25.1329-1C para 65c(4)
  (p. 52) allows the opposite but puts the terrain on the crew. A single pilot is better served by the
  GFC 500's rule.
- **With no glideslope received** by the time `LOC` captures, `GS` stays armed, and `APMSG` says "APR:
  no glideslope on NAV1" once. If one comes alive later it captures normally.
- **Only inside the glideslope's service volume**: 10 nm from the threshold, on APRFACTS1's distance
  (AIM 1-1-9 c.3; S&C 12c).

### 4.2 Capture

- **From below is the designed case.**
  - AIM 5-4-5 note 2: "The ILS glide slope is intended to be intercepted at the published glide slope
    intercept altitude". FAA-H-8083-16B: vectored "at an altitude that is not above the
    glideslope/glidepath".
  - The capture needs the glideslope received (`GSV` 1) and the needle off its peg. It starts where
    `laws.capture_starts(h, path_rate, laws.capture_tau(PATH_LAG_S))` says, the ALT capture's own rule
    (AERO 5). Today that is 5 s of the path's descent rate, 44 ft at 100 KTAS, and it moves with the
    flight-path law's lag.
  - h is `GSI x 0.7 deg x D`. D is the distance to the glideslope's ground point:
    - APRFACTS1's threshold distance plus `TCH / tan(angle)` where the pack gives the crossing height
      (954 ft for 50 ft at 3 deg);
    - else plus 1,000 ft (AERO 7).
- **Through an ALT capture, the glideslope wins** if its capture starts while the ALT capture of
  `doc/flight_guidance.md` 4.4 runs. AC 25.1329-1C para 64g(2)(f): "If glidepath capture criteria are
  satisfied during altitude capture, then the FGS should transition to glidepath capture".
- **From above: the sources disagree, and this design takes the narrow path** (accepted, S&C 12).
  - The GFC 500 AFMS says it "can capture the glideslope from above or below".
  - The S-TEC 55X arms only from below, and allows a manual capture only within 20% above (POH 87109,
    p. 3-14: "DO NOT manually engage the glideslope mode if the aircraft is more than 20% above").
  - The SkyView HDX "will ignore the vertical need and simply fly through" (102949-017 Rev. Q,
    p. 8-34).
  - Above the glideslope lie false paths, the lowest "at approximately 9 to 12 deg", with reversed
    needles (FAA-H-8083-15B p. 9-40).
- **So `GS` captures from above only when all of these hold:**
  - within 0.2 of full scale of the centre, descending;
  - inside the service volume;
  - with a distance, and with the path the airplane is on within 0.75 to 1.5 times the glideslope's
    angle. That path is the height above the threshold over D. The height is the baro altitude with
    `BARO`, less the threshold elevation (S&C 12a). The angle is the pack's coded angle where it gives
    one, else 3.0 deg (S&C 12b).
- **What the margins are.** At 5 nm from the antenna, the 4.5 deg limit is 2,391 ft. The 6 and 9 deg
  paths are at 3,193 and 4,812 ft.
  - For the 6 deg reversed lobe to pass, baro would have to read 800 ft low: an altimeter setting
    about 0.8 inHg wrong.
  - Temperature error at ISA +/-30 moves the angle by about 10% (S&C 12).
- Otherwise `GS` stays armed with "GS armed: above the glideslope", and the pilot descends in VS to
  capture it from below.
- **With no threshold elevation, `GS` never captures from above.** Until APRFACTS1 lands, APRGS1 ships
  with no capture from above, and says so (Arch 6).

### 4.3 Track

- **The law:** `VS = -GS x tan(angle) + h / tau_v`, in fpm with GS in ft/min. That is the path's own
  rate at the groundspeed, plus the height below the path over `tau_v`.
  - **tau_v = `CAPTURE_TAU_PER_LAG x PATH_LAG_S` plus a 1 s margin**, 6 s today, written as that
    expression and not as a literal (AERO 6).
  - The correction is clamped to +/-500 fpm about the path's rate, inside VSLIM1's limits.
  - **The clamp is not a climb authority** (AERO 6). At 100 KTAS the law can at most level, at about
    -30 fpm. At 130 KTAS the least it descends is about -190 fpm. It never climbs back to the path from
    below, as the capture-from-below doctrine expects.
  - The flight-path law of `doc/flight_guidance.md` 3.6.4 flies it as it flies any `VS`, so the speed
    protection of 9.7 applies. On an approach that protection has a cost: row APR-7.
  - **The protection acts inside `GS`; it does not revert it** (S&C re-read B). FGCSPD bounds the
    vertical target and "the mode shown does not change" (`doc/plugins/guidance.md`, "Speed
    protection"). The vertical mistrack is not judged while a bound is flown, but 6.4's
    below-glideslope value is: that is the descent it exists to see.
- **What tau_v does.** In calm air the study's tau_v rows are indistinguishable. AERO added a
  3 ft/s RMS vertical gust and bounded the truth two ways:
  - with no rejection by the flight-path loop, the worst needle below 1,000 ft is 0.50 of full scale at
    6 s;
  - with rejection through its 2.5 s lag, it is 0.22.
  - APRXP1 measures which it is.
- **ALT SEL does not capture while `GS` flies.** The pilot sets it to the missed approach altitude
  above, and a setting below is not flown to. AC 25.1329-1C para 31b (p. 23): no "automatic
  transition ... into incompatible or unintended modes". `ALTSEL`'s guidance reader cell gains "not
  while GS flies" (Arch 8).

## 5. GPS to localizer

The press Bill made is the design case: GPS coupled on the approach's transition, the ILS tuned, the
airplane on or turning to the final course.

- **APR with GPS on the HSI** arms `LOC`, and `GS` under 4.1, on the approach radio (3.1), and keeps
  flying GPS. From then on the law reads that radio's own keys (Arch 4).
  - The strip shows `GPS` active and `LOC` armed.
  - It is refused with GPS guidance lost (section 4.5's reasons), or with no localizer tuned.
- **The pilot moves the HSI to that radio (always).** That is a hand-over, not "nav source changed":
  - Where 3.2's capture holds, `LOC` captures at once. Bill's press at 05:15:29Z was on the course,
    with the needle at 0.35 of full scale, and would have captured.
  - Where it does not, the lateral becomes `ROL` with `LOC` still armed: "APR: LOC armed, intercept
    it". That is the GFC 500's reversion on a manual switch (G5 guide section 3.3.5.4, p. 61: ROL when
    the "active navigation source manually switched"), with the arm kept.
  - A move to any other source drops it as VORNAV1 does.
- **Call 3, ruled yes: the automatic switch at `LOC` capture.** The guidance computer
  captures `LOC` on the armed radio while the HSI still shows GPS. In the same cycle it writes
  `NAVSRC` to that radio once, and says "LOC captured: HSI to NAV1".
  - **Precedent:** the TXi with a GFC 500 or 600 (190-01717-10 Rev. U p. 3-7, note 3: "The TXi CDI
    source automatically switches from GPS to LOC once the autopilot couples to the localizer").
  - The GTN Xi's "ILS CDI Capture: Auto Switch" (190-02327-03 Rev. H pp. 2-88, 3-143, 3-160) switches
    "within 1.2 NM left or right of the final approach course ... anywhere from 2.0 to 15.0 NM from
    the FAF". On a GFC 600 it switches only with "the flight director approach mode (LOC) ... armed by
    pressing APR".
- **The switch's conditions, all of them** (S&C 13):
  - APR armed;
  - `FPLAPRTYPE` ILS or LOC, with APRFACTS1's facts present;
  - the plan's active leg between the initial fix and the FAF, or on the final;
  - the track within 105 deg of the course;
  - the radio's localizer received;
  - the engine's cross-track from the final within 1.2 nm;
  - within 15 nm of the FAF;
  - at the switch, the localizer's estimated cross-track agreeing with GPS's, in sign and within one
    displayed dot, and 3.2's after-capture check holding for as long as the capture's does (S&C
    re-read A);
  - not both radios holding localizers on different frequencies.
- **Never** on a back course, a VOR, LDA or SDF approach, or in the missed (the GTN's exclusions,
  p. 3-159). And never a switch away from a radio. Going back to GPS in the missed is MISSGPS1's
  (pyEfis#1220) question, and the two should be ruled alike.
- **The writer** (Arch 3). The guidance computer is the one decider. Heads reacting to `APLAT` would
  each rebuild its state, and two screens would race on the same edge.
  - **(a) A yes also adds `NAVSRC` to the roadmap's closed list of pilot settings that external
    writers may write** (MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md`, "Writers by class" (b)). The
    card says so, so that one yes covers both. The 9.1 amendment cites it.
  - **(b) `on_request` shape, not echo.** The write is one write, at the LOC capture edge that follows
    an APR press with GPS on the HSI, and is never repeated. It follows `VSSEL`'s guidance cell
    (`writers.yaml:5161`), with a zero-writes test over a stretch with no such capture. A later move
    of the HSI is the pilot's, and the guidance computer never writes it back.
  - **(c)** The guidance computer takes the new source as its own before its write comes back, so
    `_nav_laws` never sees "nav source changed" from it.
  - **(d)** `state_persist` saves `NAVSRC`, so a restart after the switch comes up on NAV1.
- **The residual until the frequency is on the bus** (S&C 13, Arch 5) is a localizer on the intended
  final's line and frequency that agrees with GPS. In practice that is the right localizer, with its
  ident unchecked, which a GTN accepts too.
  - In the airplane the check is the frequency: `NAV<n>ID` has no live writer.
  - The opposite-end localizer on the same frequency is caught by the GPS agreement alone. Without
    that gate S&C would not recommend yes.
- **Without the switch** (had call 3 been ruled no; kept for the picture), the second picture's message is "APR: select NAV1 on the
  HSI for LOC", said when the armed localizer's needle comes alive.

## 6. Loss, flags and retunes: warnings, not lockouts

| Event | While | Result | `APMSG` |
|---|---|---|---|
| Localizer flag (`NAV<n>CDIV` not 1, or `NAV<n>CDI` invalid) | `LOC` active | flown through on the last track asked, for 2 s. Then `ROL` wings level, and `GS` if active becomes `VS` at the rate flown | "LOC flagged: holding track", then "LOC lost: no NAV1 signal" |
| Glideslope flag (`NAV<n>GSV` 0, or `NAV<n>GSI` invalid) | `GS` active | 2 s. Then `VS` at the current rate to 100 fpm, with `VSSEL` set to it | "GS flagged", then "GS lost: no NAV1 glideslope" |
| Either flag | armed | stays armed | once: "LOC armed: no NAV1 signal" |
| A flag that flickers | any | runs on the clock of its first flag, reset only after 3 s of good signal (VORNAV1's rule, S&C AER-9200) | |
| `NAV<n>FREQ` changed | armed or active | dropped at once, as a flag past its time | "LOC lost: NAV1 retuned" |
| `NAVSRC` moved off the radio | `LOC` active | `ROL`; `GS` to `VS` | "LOC lost: nav source changed" |
| `NAVSRC` moved to the armed radio | GPS flying, `LOC` armed | section 5's hand-over | |
| `NAV<n>TYPE` no longer a localizer | any | as a flag | "LOC lost: no localizer on NAV1" |
| GPS guidance lost | GPS flying, `LOC` armed | section 4.5's `ROL`; `LOC` stays armed | "NAV lost: <why>; LOC armed" |

**`VSSEL`'s echo cell** lists every occasion the guidance computer writes it and ends "never
otherwise", under a zero-writes test. The cell gains both reversion occasions, as ILOOP5 did for IAS
lost (Arch 8).

**Why VS, not ALT, after a glideslope loss** (accepted, S&C 1).
- The GFC 500 holds the pitch: "If the Glideslope signal is lost, GS Mode will revert to Pitch Hold
  Mode and hold the last pitch attitude" (G5 guide p. 65). `VS` at the current rate is that reversion
  in this guidance computer's vocabulary, its D2 engage default.
- ALT would level the airplane near the ground without being asked, and a climb is the pilot's
  go-around, not the autopilot's.
- On a localizer loss the same page gives only the lateral reversion ("the autopilot reverts to Roll
  Hold Mode (wings rolled level)"), and says nothing of the vertical (S&C 2).

**The descent continues after the reversion (S&C 1).** That is row APR-9, Cat near terrain.
- The cause: every reversion here ends in `VS`, and FGCSPD's low-speed protection, acting inside
  `GS` (4.3), holds a descent steeper than the path. ALT SEL sits at
  the missed approach altitude above, because section 0 tells the pilot to set it there. So nothing in
  the guidance computer ends the descent.
- S&C's example: a glideslope lost 400 ft above the runway at 600 fpm is about 40 s to the ground.
- Two mitigations:
  - **`APR LOST` repeats until acknowledged**, and sounds as a new cause while an acknowledged
    `AP MISTRACK` is still up (9.12's C3). AC 25.1329-1C para 45c (p. 27): "an appropriate aural and/or
    visual alert should be provided". The strip's 10 s box and flash (para 44d(2)) is the visual.
  - **Call 4, ruled yes: the floor.** The reverted `VS` levels at the published minimum use height above the
    threshold when it reaches that height from above. Below that height it does nothing, and it never
    climbs. It uses the threshold elevation that APRFACTS1 publishes anyway. S&C recommends it: a
    level-off at a known height starts a missed approach rather than surprising the pilot. Whether the
    autopilot may level by itself there is a safety behaviour, so it is Bill's call.
- The GFC 500 flashes the lost mode yellow, while pyEfis's strip flashes every new mode green. An
  amber flash on a reversion is a look, and Bill's.
- **No hold on a localizer.** There is no cone: the only held track is the 2 s of a flag.

### 6.4 The approach monitors

**One verdict key, written only by the guidance computer** (Arch 7). It is an enum in `APSPD`'s shape
in `database/guidance.yaml`, with a `connections/cas.yaml` line per value. One value shows at a time,
in this priority, and a change of value sounds as a new cause (9.12's C3):

| Value | Cause | Rule (proposals) |
|---|---|---|
| below glideslope | below the path by **one displayed dot**, 1/2 of full scale on pyEfis's HSI, for 1.5 s, inside the FAF (S&C 14). It runs while the autopilot is engaged and the approach radio's glideslope is valid, once `GS` has captured, whether `GS` is still active, flown under the speed protection's bound, or reverted to `VS` (S&C re-read B) | Its own line on the terrain side. A voice ("Glideslope", the TAWS pattern) is call 5 |
| approach mode lost | section 6's reversions | repeats until acknowledged (S&C 1b) |
| glideslope against the height | the needle's height off the path against baro altitude less (threshold elevation + TCH + D tan(angle)), apart by more than 1/2 of full scale for 5 s (S&C 5) | catches a stuck needle that is still being rewritten, a false path, or another runway's glideslope |
| localizer against GPS | APRFACTS1's cross-track and the localizer's estimate apart by more than one displayed dot for 10 s | catches a wrong localizer, a wrong course or a false capture |
| minimum use height | section 8 (call 2, ruled annunciated) | APRMUHA1 |

- **The approach-mode-lost value clears** at its acknowledgement or at the next capture, whichever
  comes first, so it never masks the values below it on a re-armed approach (S&C re-read D). Test:
  mode lost, acknowledged, then a lower value shows and sounds.
- **The glideslope-against-height threshold is sized against baro error** (S&C re-read C). Half of
  full scale shrinks in feet toward the runway, and altimeter error does not. An altimeter setting
  0.1 inHg wrong passes half of full scale inside about 2.7 nm, and ISA -30 reads about 0.43 of full
  scale. APRMON1 sets a floor in feet, or a threshold that grows as the distance shrinks. Its tests
  run both ways: 0.1 inHg wrong and ISA -30 on a good glideslope give no caution above the minimum
  use height; the stuck 0.3 fly-down gives the caution within 10 s.
- **Lateral deviation and above-path deviation** go on the existing `AP MISTRACK` as new causes:
  - one displayed dot, 1/3 of full scale laterally on pyEfis's HSI (`hsi/__init__.py`, the dot loops),
    and 1/2 of full scale vertically;
  - for 1.5 s;
  - inside the FAF, or from the capture where no FAF exists.
- **Why the dot is the displayed dot** (S&C 14). AC 25.1329-1C para 100 note 1 (p. 77): 1 dot "is
  considered a reasonable value for crew recognition" in a significant wind gradient, "even below 1/2
  dot" in smooth air. The first draft's 0.4 of full scale was 1.2 displayed dots laterally.
- **Why 1.5 s and not 5 s** (S&C 14). The recognition is credited at the caution. On approach AC 23-17C
  expects recognition within 1 s, then a 1 s delay (para 2b(2), p. 253), so the persistence falls
  inside the measured loss.
  - S&C's arithmetic: a 0.05 g slowover from 200 ft reaches one displayed dot at 5.4 s.
  - With 5 s of persistence the airplane is 105 ft below the path at the recovery, past the 29:1 line.
  - With 1 s it is 44 ft below.
  - AERO's nuisance count for one dot below held 1.5 s, under 1,000 ft, was 1 of 40 approaches
    pessimistic and 0 of 40 optimistic. APRXP1 sets the persistence from X-Plane's turbulence.
  - APRMUH1 measures the height at both 5 s and 1.5 s, so Bill sees what the timer costs in feet.

## 7. What a pilot sees and presses on other autopilots

| | GFC 500 (G5 guide 190-01112-12 Rev. L; AFMS 190-02291-02 Rev. 11) | S-TEC 3100 (POG 87325, 4th Ed.) and 55X (POH 87109) | Dynon SkyView HDX (102949-017 Rev. Q) | This design |
|---|---|---|---|---|
| The press | APR arms LOC and GS; NAV flies a localizer with no GS | APR; GS arms by itself on an ILS (3100: "APRLOC ... Glide slope (GS) mode automatically arms") | NAV and VNAV; GS is VNAV's sub-mode | APR arms LOC, and GS with an ILS loaded; NAV flies LOC only |
| LOC capture | at once under half scale, else armed | "APR automatically engages and tracks once the aircraft captures the inbound course" | when the needle "can be captured" | at once under half scale, else at the turn's lead; never against GPS |
| GS capture | only after LOC; from above or below | 3100: within 25%, above or below; 55X: armed only from more than 10% below | from below only; flies through from above | only after LOC; from below; from above only within 0.2 of centre with the geometry check |
| Switch from GPS | by the TXi or GTN, at coupling | not described | by the navigator, or the pilot's HSI SRC | the pilot's switch is a hand-over; the automatic one is call 3 |
| LOC lost | ROL, flashing yellow; the vertical mode not stated | FAIL flashing with the mode | not described | ROL and VS, boxed flash, repeating caution |
| GS lost | PIT, last pitch attitude | FAIL | not described | VS at the rate flown, boxed flash, repeating caution; the floor if call 4 |
| Back course | BC, "within 75 deg of the localizer backcourse" | 55X: REV key; 3100 only through an EFIS | | 9.3 |

## 8. The minimum use height

- **Today it is a limitation for the pilot, and no code enforces it** (Bill, 2026-12-28,
  fix-gateway#814: "documented, but not enforced by the code").
  - Every installation is one-gateway and flies the published Soft IFR heights: **500 ft above the
    ground on approach** (9.13).
  - A coupled ILS is therefore disconnected by 500 ft, well above a 200 ft decision altitude. The
    pilot hand-flies the last 300 ft or more.
  - The Hard IFR target, 200 ft, is not demonstrated (9.12).
- **For a coupled approach with a glideslope the method changes.** AC 23-17C, Figure 1's
  continuation, para b (p. 261): the minimum height for use is the lowest test altitude from which a
  malfunction and a recovery, started 1 s after recognition, keep the wheels above "a limit line lying
  below the glide slope, sloping upward at 29:1 from a point 15 feet above the runway threshold".
  - APRMUH1 measures it on the stand-in and on X-Plane, with 6.4's below-glideslope caution as the
    credited recognition, at its measured time.
  - 9.12's table gains the row.
- **Call 2: how the crew is told.** This is row APR-6, whose severity is **Cat** (S&C 7).
  - *Documented only:* the pyEfis wiki's "Limitations" gains the coupled-approach sentence, and
    nothing on the glass changes. APR-6 is then **a Cat row mitigated only by a written limitation,
    with no test**. The card says so in those words.
  - *Annunciated:* 6.4's verdict key takes its minimum-use-height value. The CAS line raises the
    caution while `APR` is engaged, descending through the published approach height above the
    threshold, and `APMSG` says "AP: minimum use height".
    - It sounds only while coupled, so a pilot who disconnects above the height never hears it.
    - It stays up for as long as the airplane is coupled below the height (S&C 15).
    - Nothing disconnects.
    - The height is baro altitude with `BARO`, less APRFACTS1's threshold elevation. Altimeter
      error moves it by the same amount as the pilot's DA.
  - Recommended (S&C 15 agrees): annunciated. A single pilot at an approach's bottom is looking
    outside, and the reminder costs one CAS line on keys the design needs anyway.
  - The decision is the guidance computer's, in fix-gateway: a verdict key and a CAS line, not a
    pyEfis reconstruction (Arch 6).

## 9. What carries over

### 9.1 LPV and LNAV/VNAV

- **The same `APR`.** With GPS on the HSI and the engine offering a glidepath (`FPLVMODE` GP), APR
  arms `GPS` and `GP`, as the GFC 500 arms "GPS Mode ... automatically" with GP (G5 guide section
  3.3.5.6, p. 64).
- **Lateral: nothing new.** Section 4.5's GPS law already flies the final on `FPLXTK`, which the
  engine measures in nm with its approach scaling.
- **Vertical: section 4's law, simpler.** The engine's `FPLVDEV` is already the height off the
  glidepath in feet, with its full scale `FPLVDEVFS` and its validity `FPLVDEVV`, so no distance is
  estimated.
  - GP captures under the GFC 500's conditions (p. 55): "The active waypoint is at or after the final
    approach fix (FAF) ... Vertical deviation is valid ... The CDI is at less than full-scale deviation
    ... Automatic sequencing of waypoints has not been suspended".
  - 6's reversions, 6.4's monitors and call 4's floor apply unchanged.
- **What does not carry over:** the false-glideslope geometry (a GPS glidepath has none), the
  glideslope-against-height check (the path is computed from the same position), and the switch of
  section 5 (no radio).
- **Open for the GP item:** whether an LNAV+V advisory glidepath is coupled as `GP`. Garmin couples
  it, and its minima are an MDA. That is a question for Bill on that item, not here.
- **Call 1 is the order.** This record designs both to the point where each build item can start.
  - The recommendation is the ILS first, because that is the approach Bill could not couple.
  - Then GP, reusing the vertical law.
  - GP alone would be the easier build.

### 9.2 VNAV

`VNAV` from the engine's vertical profile stays section 12's separate item. `GP` is the final's
glidepath only.

### 9.3 Back course

- **`BC` is the localizer law on the front course plus 180 deg, with the needle's sign reversed**
  (reverse sensing: AIM 1-1-9, "steer ... opposite the needle deflection"). `GS` is never armed.
- **It needs its own distance rule** (AERO 10).
  - On a back course the antenna lies about 1,000 to 2,000 ft before the BC threshold, and the
    airplane flies over it. So `(x + L) / L` does not apply: the feet per full scale fall toward zero
    at the antenna, and a distance law's gain would grow without bound there.
  - The width at a BC threshold is not tailored either.
  - APRBC1 gives it a floor, and the angular law inside about 1 nm of the antenna.
- **Detected by geometry**, not by `NAVTYPE`, which X-Plane never writes as 3. APR or NAV with a
  localizer on the HSI and the track within 75 deg of the reciprocal of the front course arms `BC`
  (the GFC 500's rule, AFMS p. 4-12). The pilot sets the front course on the HSI, as the AIM assumes.
- The automatic switch of section 5 never applies.

## 10. How it is tested

1. **The study behind the numbers** (`doc/evidence/aprils1/approach_sim.py`, `results.md`).
   - The model: a point mass at a fixed speed, rolling at 5 deg/s through a 0.7 s lag to a
     standard-rate bank limit. An ideal localizer and glideslope, with first-order gusts and a beam
     bend, read 0.5 s late.
   - What it compares: the VOR law, a fixed angular gain and the distance law, then the distance law
     under wrong distances.
   - AERO's four scripts, posted on #904, add:
     - the Annex 10 Cat I bend envelope;
     - needle noise;
     - the integral;
     - a vertical gust;
     - the distance the first draft would actually have had.
   - **It is not a flight model.** It sizes gains, and proves nothing about the airplane.
   - Corrected after review (AERO 9): the capture uses the width the law believes and the bank the
     law flies, and the names say which distance is assumed.
2. **Unit and sequence tests on the stand-in** (CI). An ILS fixture writes `NAV<n>CDI`, `CDIV`, `GSI`,
   `GSV`, `TYPE` and `FREQ` from the stand-in's position against a runway. It has:
   - full scale, course width and a glideslope ground point;
   - false glideslopes at 6 deg (reversed) and 9 deg;
   - Annex 10's Cat I bend envelope for both needles (AERO 6, 11c) and 0.02 of full scale of noise;
   - flags, flicker and a retune;
   - an opposite-end localizer on the same frequency, and a parallel one 1,000 ft over;
   - a needle frozen while still rewritten.

   The KHKY RWY 24 geometry from the pack is the default case. Every mitigation in section 11 has its
   test there.
3. **SITL** (`tests/sitl/run.py`): an `approach` sequence with the same fixture, on ArduPlane SITL
   and on the stand-in, under `KNOWN_FAILURES`' discipline.
4. **X-Plane on the Beelink** (APRXP1): the KHKY ILS RWY 24 via BZM, coupled from the procedure turn
   to the published height, on X-Plane's own radio. Each item is a measurement with a pass line
   (AERO 11):

   | Item | Measure | Pass |
   |---|---|---|
   | a | the track loop's time constant: 10 deg steps at 90, 110 and 130 KTAS | T_near set from it |
   | b | the needles' latency on the bus against X-Plane's dataref | at or under 1.0 s, or rerun the study |
   | c | whether X-Plane's beam is as clean as the study's | if so, bends and noise stay the fixture's |
   | d | the law's distance against X-Plane's, from the procedure turn to 200 ft | within 10%; no step at the FAF |
   | e | light and moderate turbulence, 15 kt crosswind, 5 approaches at each of 2 speeds | lateral worst 0.3 of full scale or less, GS worst below 1,000 ft 0.5 or less, no mistrack nuisance in light turbulence |
   | f | a 3 deg course bias | I converges; 0.2 of full scale or less at 0.6 nm |
   | g | GS capture from below at the intercept altitude, 90 and 120 KTAS | no crossing past 0.1 of full scale |
   | h | the FAF | no bank transient over 3 deg from T's ramp |

   Also: the pilot's switch; the automatic switch, if ruled; a glideslope from above; a glideslope
   failed mid-approach, from X-Plane's failure menu. The pilot's presses are counted against the
   2026-12-31 log.

## 11. Hazard rows, for Safety and Compliance

Proposed for pyEfis `docs/safety/fha_avionics_stack.md`, beside `doc/flight_guidance.md` section 14's
AP rows.
- The method is section 14's: IFR, Class I, AC 23.1309-1E Appendix 1. The severities are Safety and
  Compliance's, from its review (S&C, rows at a glance).
- The mode exists only on approach, so a row's approach cell is its severity (S&C 9).
- No row credits a mitigation without its test. APRMON1, which carries 6.4's monitors, lands before
  APRGS1 offers `APR` on `APCAPS` (S&C 11).
- APRLOC1 builds and tests the localizer law, but keeps today's refusal of `NAV` on a localizer in
  service. APRMON1 lifts it. So no localizer is flown before the monitors APR-2 credits exist (S&C
  re-read E).

| Row | Failure | Mechanisms | Sev. | Mitigation | Its test |
|---|---|---|---|---|---|
| APR-1 | Coupled to a false or wrong glideslope, the airplane below the safe path | A false path captured from above; a glideslope captured off the localizer; a reversed-sense lobe | Cat inside the FAF | GS only after LOC, and only with an ILS loaded (4.1). From above only within 0.2 of centre, inside the service volume, with the angle check on baro and the pack's angle (4.2). The glideslope-against-height and below-glideslope cautions (6.4) | Fixture lobes at 6 and 9 deg from above: never captures, also with the altimeter set 1 inHg high. GS armed before LOC: never captures. No threshold elevation: never captures from above. A LOC approach loaded with a glideslope received: GS never arms. A capture from above at 1.2 x the angle: captures. A slowover below the path: the below-glideslope caution at one displayed dot after 1.5 s |
| APR-2 | Coupled to the wrong localizer or course | The opposite-end localizer on the same frequency, inbound on its back course; another runway's or airport's localizer; a course set wrong | Haz in IMC; Cat descending on the wrong course (S&C 6c) | GPS sign agreement as a capture condition (3.2). The reverse-sense refusal past 105 deg (3.1). The engine's course and the integral (3.2, 3.3). Localizer against GPS (6.4). The frequency match once APRLOCFRQ1 lands; the ident on the bench only | Opposite-end localizer, inbound, from outside 300 ft: never captured, refusal said. From within 300 ft of the centreline: reverted and said before the cross-track reaches one displayed dot (S&C re-read A). A parallel localizer 1,000 ft over: the disagree caution within 10 s on the final. A course 10 deg wrong: within 0.1 of full scale by the FAF from a capture 4 nm outside it (AERO 3). A reciprocal track: refused |
| APR-3a | An approach mode lost, annunciated | Flag; retune; source change | Min to Maj, as AP-1 | 2 s then reversion, boxed flash, `APR LOST` repeating (6) | A flag at 1.9 s: no reversion. At 2.1 s: reverted and said. The caution repeats until acknowledged |
| APR-3b | An approach mode lost or stale, silent | Flicker; a needle that stops updating | Maj | The flicker clock; a frozen needle fails its tol | Flicker 1.5 s flagged, 2.5 s good: lost on the first flag's clock. 3.1 s good: resets. A `NAV1GSI` that stops updating: lost at its tol |
| APR-3c | A glideslope valid and wrong | A stuck `GSI` still being rewritten (a repeat write refreshes its age, so tol never fires); a glideslope radiating in maintenance or NOTAMed unusable; a false path | Haz; Cat near terrain (S&C 5) | Glideslope against the height (6.4) | `GSI` rewritten at a constant 0.3 fly-down with fresh timestamps: the caution within 10 s. A good glideslope with the altimeter 0.1 inHg wrong, or at ISA -30: no caution above the minimum use height (S&C re-read C) |
| APR-4 | Lateral or vertical oscillation near the runway | Gain too high as the beam narrows; a wrong distance; beam bends | Maj laterally; vertical below 500 ft Haz, unmeasured until APRXP1 (S&C 9) | The distance-scheduled gain and its fallback, with T_near's rule (3.3); tau_v's rule (4.3); the approach mistrack (6.4) | The fixture with Annex 10's Cat I bends, noise and distance +/-40%, in 3 kt gusts, p95 of 40 seeds: lateral within 0.3 of full scale inside 1.5 nm; GS within 0.5 below 1,000 ft |
| APR-5 | An uncommanded or wrong source change | The automatic switch to the wrong radio or at the wrong time | as APR-2 | Section 5's conditions, the GPS agreement among them; one write, said at once; never away from a radio | Each condition false in turn: no switch. Both radios on different localizers: no switch. GPS disagreeing: no switch. Opposite-end localizer near the centreline: the switch, if made, is undone by the loss of `LOC` and said. Zero `NAVSRC` writes with no such capture. A switch always says so |
| APR-6 | Coupled below a safe height | Used below the minimum use height on approach | Cat (S&C 7) | The limitation (8). Call 2's caution if ruled. APRMUH1's measured height | Only if call 2 is annunciated: the caution at the published height, descending and coupled, held while below. None climbing. None after a disconnect above. **If documented only: no test; a Cat row mitigated by a written limitation** |
| APR-7 | Below the path under the speed protection | On a glideslope at low power, FGCSPD lowers the nose and trades a stall for a descent below the path near the ground: at idle the SR22 glides about 6.5 deg against a 3 deg path (S&C 8) | Haz; Cat near terrain | Keep the protection: a stall near the ground is certain loss, while a descent below the path with a caution is recoverable with power. The below-glideslope caution (6.4); call 4's floor (6) | `GS` at idle power: the speed caution; `GS` still shown; the below-glideslope value during the protection's descent (S&C re-read B) |
| APR-8 | Vertical guidance followed off the lateral path | The localizer lost with the glideslope still good | Haz | `GS` drops with `LOC` (6); then APR-9's mitigations | LOC flag with GS good: both dropped at 2 s, the caution repeating until acknowledged, the below-glideslope value still judged on the valid glideslope after the reversion, and the floor if ruled (S&C 2; S&C re-read B) |
| APR-9 | The descent continues after an approach reversion | GS lost to `VS`; LOC lost to `ROL` and `VS`; FGCSPD's protection bounding `GS` to a steeper descent (4.3); ALT SEL at the missed approach altitude above | Cat near terrain (S&C 1) | `APR LOST` repeating until acknowledged, and sounding as a new cause under C3 (6). Call 4's floor if ruled | GS lost at 400 ft: the caution repeats until acknowledged, and sounds again over an acknowledged `AP MISTRACK`. With the floor: levels at the published height; nothing below it; never climbs |

## 12. Build items

Each is one repo and one PR, and none is larger than M.

**Order:**
1. APRFACTS1.
2. APRLOC1. It can ship its no-distance fallback before APRFACTS1 lands.
3. APRMON1.
4. APRGS1.
5. APRXFER1.
6. APRXP1.
7. APRMUH1.

Then APRBC1 and APRGP1; APRVOICE1 after APRMON1. APRLOCFRQ1 can land any time, ahead of the frequency check. APRMUHA1 only if
call 2 is annunciated.

| Row | Repo | Size | What | Architecture | Depends on |
|---|---|---|---|---|---|
| **APRFACTS1** | fix-gateway | M | The loaded approach's final facts from the engine's existing `look_up` (section 2's table): the threshold distance, the FAF's distance, the cross-track from the final course, the final course, the vertical angle, the threshold elevation and TCH, the localizer ident, and the frequency key, empty for now | New keys written by the flightplan plugin, each one writer, each failed with the look-up, with a roadmap 9.1 block (Architecture drafts, ORG-019). **New FIX keys: ruled yes, call 6**. Absorbs the first draft's APRLOCID1 and the key half of APRMUHA1 | none |
| **APRLOCFRQ1** | makerplane-data | S | The procedures pack carries the localizer's frequency | A pack column; the engine reads it in the `OLD_PACK` pattern | none |
| **APRLOC1** | fix-gateway | M | `NAV` on a front-course localizer flies `LOC`. It has: the law, with T's rule and ramp, and its fallback; the integral; the capture, its lead and the GPS agreement; the reverse-sense refusal; the course check; the flags and the retune (3, 6). Also the ILS test fixture (10.2), and the restriction to ILS and LOC. **Keeps the refusal "is a localizer, no approach mode" in service; APRMON1 lifts it** (S&C re-read E) | Inside the guidance plugin. Reads the per-radio `NAV<n>*` keys (guidance reader cells in `writers.yaml`), `FPLAPRTYPE`, `FPLAPR`, `FPLCRS` and APRFACTS1's keys when present. No staged slot key. No new key | this record |
| **APRMON1** | fix-gateway | M | 6.4's verdict key and its CAS lines: below glideslope, glideslope against the height, localizer against GPS, and the approach-mode-lost value for APRGS1 to raise. The lateral and above-path `AP MISTRACK` causes. Lifts APRLOC1's refusal, so `NAV` flies `LOC` from here | One new key in `database/guidance.yaml` in `APSPD`'s shape, one writer, with `cas.yaml` lines (crew alerting's catalogue, 9.1 block). **Ruled, call 6** | APRFACTS1, APRLOC1 |
| **APRGS1** | fix-gateway | M | `APR` in `BUILT` and `APCAPS`. `GS` armed (4.1), captured from below and from above (4.2), and tracked (4.3). The ALT SEL rule. The reversions to `VS`, with the approach-mode-lost value raised. **Call 4's floor (ruled yes).** The SITL `approach` sequence | Inside the guidance plugin. `APVERTARM` carries `GS` (in the vocabulary). `APCAPS` offers `APR`, which the head lights already. `VSSEL`'s echo cell gains the reversion occasions, and `ALTSEL`'s reader cell gains "not while GS flies" (Arch 8). Without APRFACTS1: no capture from above, said | APRMON1 |
| **APRXFER1** | fix-gateway | S | GPS to localizer (5): `LOC` armed on the approach radio while GPS flies, and the pilot's switch as a hand-over. **The automatic switch (call 3, ruled yes)** | The guidance computer writes `NAVSRC` in the `on_request` shape, with a zero-writes test. A roadmap 9.1 amendment adds `NAVSRC` to the closed list of writable pilot settings (Architecture, ORG-019) | APRGS1 |
| **APRXP1** | fix-gateway | M | The X-Plane kit and evidence of 10.4, items a to h | Evidence only; no runtime change | APRXFER1 |
| **APRMUH1** | fix-gateway | M | The coupled-approach minimum use height by AC 23-17C's 29:1 method, on the stand-in and on X-Plane. Recognition is at the below-glideslope caution's measured time, at both 1.5 s and 5 s of persistence. 9.12's table gains the row | Evidence, and `doc/flight_guidance.md` 9.12. No key | APRGS1 |
| **APRMUHA1** | fix-gateway | S | The minimum-use-height value of 6.4's key and its CAS line (8) (call 2, ruled annunciated) | Inside the guidance plugin, on APRMON1's key and APRFACTS1's elevation. No pyEfis part (Arch 6) | APRMON1 |
| **APRBC1** | fix-gateway | S | Back course (9.3), with its own distance rule and floor | Inside the guidance plugin. No key | APRXP1 |
| **APRGP1** | fix-gateway | M | `GPS` and `GP` on LPV and LNAV/VNAV (9.1) | Inside the guidance plugin. Reads `FPLVMODE`, `FPLVDEV`, `FPLVDEVFS`, `FPLVDEVV` and `FPLAPRLVL`. No key | APRGS1, call 1 |
| **APRVOICE1** | pyEfis | S | The "Glideslope" voice (call 5, ruled yes) on the below-glideslope value of 6.4's key, in the CAS voice path | A phrase in crew alerting's catalogue; reads the verdict key. No new key | APRMON1 |
| **APRWIKI1** | pyEfis | S | The pilot's Autopilot page: APR, LOC, GS, the switch, the reversions, the cautions and the limitation | Docs only | APRGS1 |

## 13. Bill's calls before the build

All six ruled by Bill on 2027-01-01, each as recommended (the card on AER-9629).

| # | Call | Recommendation (ruled) | Source |
|---|---|---|---|
| 1 | Build the ILS first, or GPS approaches (LPV) with it? | The ILS first, then GP reusing its vertical law. This record designs both | the item |
| 2 | The minimum use height while coupled: documented only, as today, or also annunciated? | Annunciated: a caution with no disconnect. Documented only leaves a Cat row mitigated only by a written limitation, with no test | the item; S&C 7, 15 |
| 3 | May APR move the needles from GPS to the localizer by itself, once, at the capture? | Yes, under section 5's conditions, with GPS agreement. A yes also adds `NAVSRC` to the roadmap's closed list of pilot settings an external writer may write. The pilot's own switch is a hand-over either way. Residual: in the airplane the localizer's ident goes unchecked until the pack carries its frequency. Rule it alike with MISSGPS1 | the item; S&C 13; Arch 3a |
| 4 | After an approach reversion, may the autopilot level at the minimum use height by itself? | Yes. Levelling only from above, never below and never climbing. Otherwise nothing ends the descent. Residual: a reversion below the minimum use height is not levelled; the repeating caution is then the only mitigation | S&C 1c |
| 5 | A voice for "below the glideslope" ("Glideslope"), beside the caution? | Yes, the TAWS pattern on the terrain side of the path | S&C 14 |
| 6 | Mint the approach keys: APRFACTS1's engine facts and 6.4's verdict key? | Yes. They are one contract addition, and calls 2 to 4 rest on them | Arch 1, 7 |

Looks that stay Bill's and are not asked here: an amber flash on a reversion (6), and the wording of
every `APMSG` text above (drafted by AVIONICS).

## 14. Sources

- **Bill's flight, 2026-12-31:** `~/pturn1_flight_2026-12-31.jsonl` on the Beelink, its transitions
  and needle values read for this record; maos-workspace `makerplane/LOG.md`, 2026-12-31.
- **The reviews on fix-gateway#904:** Safety and Compliance (AER-9644), AERO (AER-9643) with its four
  scripts, and Architecture (AER-9642).
- **This repo:**
  - `doc/flight_guidance.md` sections 4.4, 4.5, 6, 9.12, 9.13, 12 and 14;
  - `doc/plugins/guidance.md`, "NAV" and "NAV on a VOR";
  - `src/fixgw/plugins/guidance/computer.py` (`_vor`, `_nav_laws`, `_source_changed`, `_caps`),
    `laws.py` and `station.py`;
  - `src/fixgw/plugins/flightplan/engine.py` (`_faf_map_idx`, `_leg_from_anchor`) and
    `procedures_pack.py`;
  - `src/fixgw/autopilot_names.py`; `src/fixgw/database/writers.yaml`;
  - `src/fixgw/config/database/ahrs.yaml`, `flightplan.yaml` and `guidance.yaml`;
  - `src/fixgw/config/connections/xplane.yaml`, `compute.yaml` and `cas.yaml`;
  - `src/fixgw/plugins/sdr_vor/`.
- **pyEfis:** `src/pyefis/instruments/hsi/__init__.py` (the deviation dots) and
  `src/pyefis/instruments/autopilot/`.
- **makerplane-data:** `packtools/build/procedures.py` (`recd_navaid`).
- **AC 25.1329-1C Chg 2**, 2026-02-13 (maos-workspace corpus): paragraphs 31b (p. 23), 44c(4), 44d(1)
  and 44d(2) (p. 26), 45c (p. 27), 64g(2)(f), 65c (p. 52), 100 note 1 (p. 77) and 101f(2).
- **AC 23-17C**, 2011-11-17, the section on 23.1329: para 2b(2) (p. 253), and Figure 1's
  continuation, para b (p. 261).
- **AIM**, 2026-07-09, with Changes 1-3: 1-1-9 b.2, b.5 and c.2-c.4; 5-4-5 note 2.
- **FAA-H-8083-15B** pp. 9-36, 9-37 and 9-40; **FAA-H-8083-16B** (vectored not above the glideslope).
- **Order 8260.3G**, Appendix E (the localizer's width at the threshold).
- **ICAO Annex 10 Vol I:**
  - 3.1.1: the course sector at 0.155 DDM, the glide path sector at 0.175 DDM;
  - 3.1.3.4.1: Cat I localizer bends of 0.031 DDM to point A, tapering to 0.015 at B;
  - 3.1.3.7.1 and 3.1.3.7.4 Note 3;
  - 3.1.5.4.1: Cat I glide path bends of 0.035 DDM.

  Read from the extract at antena.fe.uni-lj.si (an older amendment).
- **Garmin G5 Pilot's Guide for Certified Aircraft (GFC 500)**, 190-01112-12 Rev. L, 2023
  (static.garmin.com/pumac/190-01112-12_0l.pdf): Table 3-2 (p. 43), p. 42, 3.3.3.2 (p. 46),
  3.3.4.7-3.3.4.8 (pp. 55-57), 3.3.5.4 (p. 61), 3.3.5.5.3 (p. 63), 3.3.5.6 (p. 64), 3.3.5.8 (p. 65)
  and 3.3.5.9 (p. 66).
- **Garmin AFMS, GFC 500 in Textron 172**, 190-02291-02 Rev. 11: pp. 3-5, 4-6, 4-7 and 4-12.
- **Garmin TXi Pilot's Guide** 190-01717-10 Rev. U: p. 3-7 note 3, p. 3-64.
- **Garmin GTN Xi Pilot's Guide** 190-02327-03 Rev. H: pp. 2-88, 3-143, 3-159 and 3-160.
- **S-TEC 3100 Pilot Operating Guide**, doc 87325, 4th Ed., 2024-08: 3.7.4 (pp. 3-9 to 3-12) and
  3.11.
- **S-TEC System Fifty Five X POH**, 87109, 4th Ed., 1st Rev. 2008-03-01: pp. 3-5, 3-13 to 3-15 and
  3-17.
- **Dynon SkyView HDX Pilot's User Guide**, 102949-017 Rev. Q, 2025-08: pp. 8-27, 8-32, 8-34, 8-38 and
  8-39.
- **Searched and silent** on GA localizer and glideslope tracking tolerances: AC 25.1329-1C (it points
  to AC 20-191 and AC 20-138, not in the corpus for this), AC 23-17C and the AIM. The numbers in
  sections 3, 4 and 6.4 are proposals sized by the study and the reviews, not requirements.
