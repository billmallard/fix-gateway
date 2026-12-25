# Autopilot servos for a manned airplane: the requirement, the candidates, and position on three axes (SERVOREQ1)

Study for backlog item SERVOREQ1 (fix-gateway#699, board AER-8971, epic pyEfis#651,
CAP-501). **A paper study: nothing is bought, and no code changes.** It adds no FIX key.
AFC6b (fix-gateway#372) owns the per-axis servo command, position and fault keys; this
note says what a real servo, or a sensor beside it, must supply to them.

**Nothing here is certified or approved.** It is an engineering study for an Experimental
Amateur-Built airplane. Safety and Compliance reviews it.

**Built on:** ruling D5 (2026-10-26), "a direct disconnect of some form is a must-have";
the flight guidance brief, `doc/flight_guidance.md` section 9 (the four disconnect
layers, the clutch driver, the clutch-power sense, out-of-trim at a release); the
control-head plan's split, which keeps the inner loop in the flight controller
(`makerplane/briefs/autopilot_control_head_plan.md` section 5.6a, maos-workspace); and
the first reference build, a day VFR RV-8 with "flight controller + 2 servos +
disconnect" (`makerplane/product/PERSONAS.md` section 4).

## What the pilot gets

On the day VFR RV-8, the autopilot moves the stick in pitch and roll through two servos
that the pilot can always overpower by hand, and that let go when the thumb switch is
pressed, when the master switch is off, or when the commands stop. Separately, three
small sensors on the control runs read where the stick and the rudder pedals are, all
the time, whether the autopilot is on or off. That reading is what lets the airplane's
own stick and pedals fly the simulator on the ground, and later lets the autopilot see
that the pilot is holding against it.

## Recommendation

1. **Measure control position with its own sensor on each axis, not with the servo.** A
   non-contact absolute rotary sensor on the pitch, roll and yaw control runs, on a small
   CAN node, powered from the avionics bus. It reads the stick when the servo is
   disconnected or unpowered, which is exactly when the pilot is hand-flying and the
   simulator needs the stick (section 1.2). No servo found is documented to do that.
   The keys and the CAN-FIX parameters for it already exist (section 2.4). It works with any servo, with no servo (yaw),
   and carries forward to fly by wire (section 5).
2. **No servo on the market meets the whole requirement.** Every kit-market servo except
   MGL's is locked to its maker's display, and its protocol is unpublished (section 2).
   MGL's is the only servo with a published protocol, output-shaft position, a torque
   limit and a release when commands stop. It is the one worth a bench test, with three
   caveats that are Bill's to weigh: its protocol's licence conditions, its 2010 manual,
   and a protocol ArduPlane does not speak (section 2.3).
3. **No yaw servo on the first build; yaw position only** (section 3).
4. **A parts line for the field list** is in section 6. It is a proposal: nothing is
   ordered until Bill says so.

## 1. The requirement

The requirement should outlast the products. Each line says what is needed and why.
Lines marked *proposed* are this study's numbers, with the reason given, not a source's.
The FAA sources are in section 1.6.

### 1.1 Axes

| Axis | Servo on the first build | Position sensing |
|---|---|---|
| Pitch | yes | yes |
| Roll | yes | yes |
| Yaw | no (section 3) | yes |

### 1.2 Control position

- **P1. Where it is measured: after every element that can slip or let go.** The position
  must follow the control surface run itself, not the motor. A sensor on the motor side of
  a clutch stops following the stick when the clutch is out. A sensor on the motor side of
  a slip clutch is wrong while it slips, which is exactly when the pilot is overpowering
  the autopilot. A sensor on the motor side of a shear screw is wrong once the screw has
  broken. So the sensor is on the output arm, or on the control run, past the last slip,
  clutch or shear point. **A servo's own position is acceptable only if it meets P1, P2 and
  P6.** None of the candidates in section 2 is documented to meet all three.
- **P2. Absolute.** It reads the true position at power-up with no homing and no
  movement. A count relative to power-on is wrong after any power cycle in flight, and
  after any move made while it was off.
- **P3. Resolution: 12 bits over the full travel or better** (*proposed*). One count is
  then about 0.025 % of full stick travel, the level of good sim hardware (section 2.5).
  Non-contact magnetic sensors reach it at low cost (section 2.4), so there is no reason
  to ask for less.
- **P4. Rate and delay: at least 50 Hz on the bus, under 20 ms from movement to message**
  (*proposed*). This covers the autopilot's monitoring at its 10 Hz cycle
  (`doc/flight_guidance.md` section 9.5) with margin, and makes the stick usable as a sim
  control (section 1.6).
- **P5. Calibrated at installation.** The sensor reports its raw reading. The
  installation stores where centre and each stop are, so the reading maps to a fraction
  of full travel, -1 to +1 in the sense of the control. The calibration is checked on the
  preflight test of `doc/flight_guidance.md` section 9.3 by moving the stick to its stops.
- **P6. It never depends on servo power.** The direct disconnect removes servo power
  (`doc/flight_guidance.md` sections 9.2 and 9.3). A sensor powered by the servo goes dark
  at that moment, which is when the pilot takes the stick. The position sensor is
  powered from the avionics bus, separately fused, and keeps reporting with the servos
  unpowered.
- **P7. When it is lost, it says so.** A sensor fault (a magnet out of range, a reading
  outside the calibrated travel by more than a margin, a failed self-test) is reported as
  invalid on the bus, never as the last good value. A sensor that stops sending lets its
  key go old on its `tol`. This is the control-head plan's rule, "stale is removed, not
  frozen" (section 5.7). How the fault reaches a key is AFC6b's.
- **P8. Mounting.** It adds no friction a pilot can feel to the control run, it cannot
  jam the control if it breaks, and its linkage cannot reach a stop before the control
  does.

### 1.3 Torque, speed, authority, jam and the overpower

- **T1. Enough torque to fly, little enough to overpower.** The servo's torque is set at
  installation, per axis, high enough not to slip under air loads at the speeds the
  autopilot is flown, and low enough that the pilot overpowers it with an ordinary hand
  force. The sources give no number for an Experimental airplane (section 1.6). The kit
  servos all make it an installation setting, set by flight test (Dynon's installation
  guide, Rev AX, "Roll Axis Torque", page 10-19: "high enough to prevent any slip due to
  air loads, but low enough that the pilot can comfortably override"). The requirement is
  that the setting exists, holds its value, and is in the flight-test card.
- **T2. Overpowered at every position, with nothing jumping when the hand lets go.**
  A mechanical slip clutch, or an electronic torque limit that slips, is acceptable. A
  shear screw or shear pin is never the overpower itself: once it breaks the axis is gone
  for the rest of the flight. After an override, the servo and the inner loop must not
  have built up a stored force (AC 25.1329-1C para 30b, `doc/flight_guidance.md`
  section 9.4).
- **T2a. Overpowered at the hardware's maximum torque, not only at the setting.** An
  electronic torque limit is set by drive current, and firmware commands that current. A
  drive or firmware fault, or a wrong torque setting arriving by a bus message, can
  command full current, and the servo then holds at the motor's physical maximum. AC
  23.1309-1E's slip-clutch row (section 1.6) assumes a mechanism with no software in the
  path. So the pilot must be able to overpower each axis at the most torque the servo's
  hardware can produce (for MGL, the torque of the highest-torque build on order, up to
  6.3 Nm), or, where that force is too high, the shear element (J1) is the bound. Either
  way the force at the stick is stated for each axis: a geometry calculation from the arm
  and pushrod, confirmed by a ground pull test, and written on the flight-test card with
  T1.
- **T3. A bounded speed.** The servo's slew rate is limited. The kit servos run at tens
  of degrees per second (MGL's default is 35 deg/s). The rate is set at installation,
  with the torque. **The rate does not bound a hardover** (section 1.6): at a kit rate the
  servo reaches full travel before the pilot is assumed to act. What it does is slow a
  slowover and give the pilot more cues in the first second. The bound on a hardover is
  T5.
- **T5. Limited authority on each axis.** AC 23.1309-1E rates an autopilot malfunction
  without warning as Major for a single axis with limited authority, Hazardous for
  several axes with limited authority, and Catastrophic if authority is unlimited, and
  says hardovers should not exceed the airframe's structural limits (section 1.6). On
  this design what limits a hardover is the servo's torque against the air load on the
  surface. So each axis's authority is limited such that a full hardover, held at the
  T2a torque, at the highest speed the autopilot is flown, stays recoverable by hand and
  inside the airframe's load limits. Torque against hinge moment is the means, shown by
  test. Pitch at high speed is the case that matters: an RV-8 elevator at full servo
  torque near the top of the speed range. This ties T1's torque setting to the maximum
  speed of FGCSPD's envelope (`doc/flight_guidance.md`): the autopilot is not engaged above the speed at which the
  authority was shown.
- **T4. Free when off.** Disengaged or unpowered, the servo adds little drag to the control
  run. The kit servos state it differently or not at all (MGL: a residual torque of about
  0.28 Nm). The test is in flight: the stick feels the same with the servo unpowered as
  without it.
- **J1. A jam inside the servo is overcome by the pilot.** A seized gear train or a
  stalled motor is freed neither by cutting power (E1) nor by an electronic torque limit
  (T2). In a clutchless stepper (MGL, GRT, Dynon) the shear screw is then the only thing
  between a jammed servo and a jammed stick. So each axis has one of: an engage clutch on
  the output that opens when unpowered, or a shear element whose break force, referred to
  the stick through the installed arm and pushrod, is within a pilot's reach on that
  axis. That stick force is stated per axis, from the installed geometry, and not
  assumed: Dynon's 100 in-lb and MGL's 12 Nm shear torques mean nothing at the stick
  until the RV-8 arm length is known. Once the element shears, the loose arm or pushrod
  cannot foul the control run.

### 1.4 Engagement, commands stopping, and the disconnect

- **E1. It fails toward release.** The servo is coupled only while something is actively
  powered: a clutch coil, or a motor drive. Losing that power, by a broken wire, a tripped
  breaker or the stick switch, frees it. This is Safety and Compliance's review finding
  F9 (`doc/flight_guidance.md` section 9.2).
- **E2. A direct disconnect it cannot ignore.** The stick switch and the master switch
  remove servo drive power in hardware, without any message on any bus (D5). A servo that
  engages and disengages only by a bus message meets this only if cutting its supply
  frees it (E1).
- **E3. It releases when commands stop, never "hold the last command".** The clutch driver
  does this for any servo (`doc/flight_guidance.md` section 9.5, 1 s proposed). A servo
  with a timeout of its own must also release on it, not hold. Several CAN servos make
  this a setting (Hitec's `REG_POWER_CONFIG` offers Motor_Free, Speed_Down or Motor_Hold;
  moteus offers stopped, hold, zero velocity or brake). It must be set to free.
- **E4. The engaged state is measurable.** The clutch-power sense of
  `doc/flight_guidance.md` section 9.8 needs a supply line to the servo's clutch or drive
  that can carry a current or voltage sense.
- **E5. It reports load.** A force or current reading, per axis, while engaged. That is the
  input for out-of-trim sensing, the brief's recommended answer to decision D8
  (`doc/flight_guidance.md` section 9.9), and for telling that the pilot is holding against
  the servo.
- **E6. It reports its faults.** Over-temperature, over-current, a stuck clutch, a slip, an
  internal error: whatever it detects, as a flag on the bus.
- **E7. Engaging does not move the control.** A position servo commanded to a target
  that is not where the control is will drive there when it engages; with MGL that is the
  "latest position request". So at engagement the servo takes up the control where it
  is: the first command is the measured position, and the inner loop starts from it. AC
  25.1329-1C para 27a(4) is the yardstick: "The engagement of the autopilot should be
  free of perceptible transients." This is also the bench check for an uncommanded
  engagement (FHA row AP-9).
- **E8. A servo's own command timeout gets credit only if nothing re-sends for it.** A
  servo that releases when requests stop (MGL) protects against a hung inner loop only if
  each request is generated by the commanding cycle itself. A bridge or a script that
  repeats the last target on a timer of its own keeps the servo engaged on that target
  while the inner loop is hung: the failure of `doc/flight_guidance.md` finding F4, one
  layer down. The clutch driver's own timeout (E3) still covers it.

### 1.5 Electrical, environment, mounting and bus

- **V1. Supply.** Runs on a 14 V system across its normal range (about 10 to 15 V), with
  a 28 V version or a wide input for the 24/28 V build option. Current stated for idle,
  holding and stepping, so the bus load and the fuse can be sized.
- **V2. Temperature.** Operating range stated, and covering the tailcone and wing
  locations in summer sun and on a cold morning. The kit servos state -30 to +60 deg C
  (Dynon); that is a fair floor.
- **V3. Mounting.** A bracket for the RV-8's pitch and roll locations, or a generic arm
  and pushrod with a documented geometry. Travel stops so the arm cannot go over centre
  and lock (MGL's manual warns of exactly this). For a servo with no internal stop (MGL
  turns without limit) the external stops are mandatory, not advice.
- **M1. Inspection and life.** A stated inspection interval and wear limit for each
  installed servo: gear wear, shear element condition, and arm and pushrod attachment.
  MGL's protocol conditions 2 and 3 ask for wear tests and a maintenance schedule; it is
  good practice whatever the licence says. MGL's own wear point is its steel pinion on a
  nylon output gear, with a wear limit of half the tooth width. MGL allows rotating the
  output "to use a fresh, unused part of the gear"; that moves its arbitrary zero and its
  wrap point against the control travel, so P5's calibration and the check that the wrap
  lies outside the travel are redone after it (Safety and Compliance review note).
- **V4. The bus, and a published protocol.** It speaks CAN, and its command and status
  messages are documented publicly, so the inner loop can command it and fix-gateway can
  read it without the maker's display. DroneCAN is the best fit, because ArduPlane speaks
  it today. Another published CAN protocol is acceptable through a bridge. An
  unpublished protocol fails: nothing of ours could command or read it.

### 1.6 Sources for the requirement

No source sets a number for an Experimental airplane's autopilot servo. 14 CFR part 23
since amendment 23-64 is performance-based. Its one autopilot sentence is about icing:
"The airplane design must provide protection from stalling when the autopilot is
operating" (14 CFR 23.2540(b)). So the transport-category guidance is the clearest
statement of what is expected, used here as a yardstick, as `doc/flight_guidance.md`
section 9.1 does:

- **Override force.** AC 25.1329-1C Chg 2 (2026-02-13), para 30b(1)(a), Note: "Twenty-five
  pounds (25 lbs) of force at the control column or wheel has been determined to be a
  significant override force level for other than approach operations on some aircraft
  types." That is a level for an autopilot that disengages on override, on a transport
  airplane's column. It is not a limit for a stick in an RV-8, and T1 does not adopt it.
  It does say that "overpower by hand" means a deliberate force, not a fight. The Note's
  next sentence keeps it a disengagement number: "The force to disengage an autopilot is
  not necessarily the force required at the column to oppose autopilot control."
- **Override without a hazard.** 14 CFR 25.1329(l); AC 25.1329-1C para 30b(2): nothing
  may build up against a sustained override (T2).
- **Recognition and recovery after a hardover.** AC 25.1329-1C chapter 9, para
  100c(3)(b) and 100c(4)(a)-(b) (PDF pages 97 to 98): recognition "should not normally be
  less than 1 second", and recovery starts no sooner than three seconds after recognition
  in climb, cruise, descent and holding, one second in manoeuvring flight. That is 4 s in
  cruise. At MGL's default 35 deg/s a servo turns 140 deg in 4 s, far past a servo arm's
  working travel. **So the slew rate does not bound a hardover**: a kit-rate servo is at
  full travel, held at its torque, before the pilot is assumed to act. What the pilot
  inherits is a full-authority hardover, and the bound is the authority (T5), not the
  rate (T3).
- **Authority sets the severity.** AC 23.1309-1E, Appendix 1, page A1-6, autopilot row,
  "Misleading and/or Malfunction Without Warning": "Major, single axis and limited
  authority. Hazardous, multiaxis and limited authority. Catastrophic, if authority is
  unlimited." The same row: "Maximum inputs (hardovers) or (slowovers) to aircraft
  primary control surfaces should not exceed aircraft structural limits" (T5).
- **Slip clutches assumed.** AC 23.1309-1E, Appendix 1, page A1-7, row "Autopilot,
  inability to disengage with A/P disconnect switch": "The pilot is assumed to overcome
  the servo slip clutches in both pitch and roll" (T2, E2). The assumption is a
  mechanism with no software in the path; T2a and J1 say what stands in for it in a
  clutchless servo.
- **Engagement transients.** AC 25.1329-1C para 27a(4): "The engagement of the autopilot
  should be free of perceptible transients" (E7).
- **Experimental-specific guidance.** AC 90-89C mentions autopilots once, para 2.13.3.2
  (an autopilot or trim "can also mask a potential catastrophic controllability problem").
  It sets no design criterion.
- **Searched and silent on servo design criteria:** 14 CFR part 23 (2025 edition,
  sections 23.2500 to 23.2550); AC 23.1311-1C; FAA-H-8083-15B and FAA-H-8083-16B. TSO-C9c
  (autopilots, which points to SAE AS402) was not read: the SAE standard is not free.

Industry practice agrees with T2 and E1 without a rule: Garmin's certified GSA 8X engages
its clutch with a solenoid and has a slip clutch (Garmin 190-00303-72); the GSA 28
replaces the slip clutch with an electronic one (G3X installation manual 190-01115-01 Rev
BA); TruTrak's patent describes a magnetic engage clutch and a spring-loaded slip clutch so
"the pilot should be able to fly and land the airplane while overcoming the forces of a
runaway autopilot" (US7044024B1).

## 2. Candidates

All prices and pages checked **2026-12-25**. "Not stated" means the maker's documents
read for this study do not say; it is not a "no". The marks follow the reference-build
rule (`PERSONAS.md` section 4): every row here is at most *listed*; nothing is *bench*.

### 2.1 Servos sold for experimental autopilots

| Servo | Price | Torque | Overpower | Position reported | Meets P1 / P2 / P6 | Commands stop | Bus, protocol public? | Supply, current | Temp |
|---|---|---|---|---|---|---|---|---|---|
| **MGL servo** (standard) | R 14,607 incl. VAT (MGL ZAR list, 07 Oct 2026); no current US price found | 4.8 Nm (42.5 in-lb); 2.8 and 6.3 Nm on request; 16 torque settings | Stepper with an electronic torque limit; no clutch; shear screw at about 12 Nm | Yes: 12-bit magnetic, on the output shaft, in every reply with an engaged flag | yes (shaft side of the shear screw) / yes, but 0-4095 "arbitrary ... constant for a given servo", so calibrated at install / **no**, one supply | Disengages if it does not receive regular position requests; 10 per second recommended | CAN 250 kbit/s and RS-232, **public**, with licence conditions (2.3) | 10-30 V (12-15 V recommended); 0.9 A holding, 1.71 A stepping at 13.8 V | not stated |
| **Garmin GSA 28** | $1,025 (Aircraft Spruce 11-11450); RV pitch kit $159, roll $158 | 60 in-lb max | Solenoid engagement clutch plus an electronic slip clutch, 15-100 % in 5 % steps; no shear pin | Not documented | not documented | Not documented | Garmin CAN; not public | 14/28 V; 0.36 A typical, 1.80 A max at 14 V | not stated |
| **Dynon SV32 / SV42 / SV52** | $948 each (Dynon); $918 (Spruce); RV-8 pitch or roll package $1,055 | 36 / 55 / 72 in-lb | Torque set in %, slips with a `SLIP` flag; brass shear screw at 100 in-lb | Yes, on SkyView's serial output: "relative to that at power-on, in steps", 800 per turn | on the output shaft, the motor side of the shear screw / **no**, relative to power-on / **no** | Not documented | SkyView Network; not public. Needs a Dynon display | 12/24 V; 0.13 A off; 1.30 / 2.00 / 2.80 A at full torque, 12 V | -30 to +60 deg C |
| **GRT servo** | $939 roll or pitch (Spruce); mount kit $98.95 | 43 in-lb holding standard, 73.5 high torque | Clutchless stepper, electronic torque setting, brass shear screw | Not documented; the pitch servo senses force for trim | - | Not documented | RS-232 to the GRT EFIS; not public. GRT: use with other products "not tested or recommended" | not stated | not stated |
| **Trio "Gold Standard"** | about $795 (Spruce 11-06705, catalogue only; the live page returns 404) | not stated | Solenoid gear engagement; adjustable mechanical slip clutch on the output shaft | "Monitors crank arm positions" internally; not an output | - | Not documented | Proprietary bus; not public | not stated | not stated |
| **BendixKing xCruze 100** (TruTrak lineage) | $795 each (Spruce 8100-071 basic, 8100-073 pitch) | not stated (the certified Vizion servo is "60-in/lb capable") | Older TruTrak: magnetic engage clutch plus a spring-loaded slip clutch (US7044024B1) | Not documented | - | Not documented | Its own autopilot computer; not public | 12 V or 24 V versions; about 1 A per servo | not stated |

Advanced Flight Systems resells Dynon's servos. uAvionix sells no servo. Kanardia's
SERU servo (CAN, for its own displays) exists, but its documents could not be found. No
new experimental autopilot servo from 2024-2026 was found.

**What the table says.** Every servo is overpowerable, each in its own way, so T2 is met
on paper across the market. The bus is what divides them. Five of the six speak only to
their maker's display, and nothing of ours could command them or read them (V4 fails).
No servo is documented to report an absolute output position that stays valid with its
own drive power removed, so none meets P1, P2 and P6 together. Dynon's position is the
closest to useful and the clearest failure: it is counted from power-on.

### 2.2 UAV actuators and open building blocks

| Item | Price | What it offers | Why it is not an aircraft servo as it stands |
|---|---|---|---|
| **Hitec DroneCAN servos** (MD145SW, AFC6b's bench servo; MDB1200WP; SG50BL-CAN) | $119.99 (MD145SW, AFC6b BOM 2026-12-01); EUR 631.90 (MDB1200WP, multiplex-rc.de) | DroneCAN `actuator.Status` with position; public protocol manual (Rev 2.00); magnetic encoder, 4096 counts per 90 deg; settable torque limit; settable behaviour on an emergency stop (free, slow down or hold); SG50BL-CAN runs on 18-32 V | Not documented as back-drivable or overpowerable; no clutch. The control-head plan's verdict stands (section 5.6a) |
| **Volz DA 26 / DA 30** | not listed | Output-shaft contactless position sensor; 12-32 V (DA 26); -30 to +70 deg C; RS-485, CAN on newer parts | Protocol "documentation available" on request, not public; not documented as overpowerable; geared 6 to 8 stages |
| **Currawong CBS** | not found | PiccoloCAN protocol public (GPLv3, in ArduPilot); status bits for command received, over-current, tracking error; 1000 ms command timeout | Torque, supply and price not found; sensor appears to be a potentiometer; not documented as overpowerable |
| **moteus** (mjbots) | about $79 (r4.11, a third-party snippet only) | Brushless field-oriented driver: current-limited torque a pilot can overpower by design, CAN-FD, a second output-side encoder input, a watchdog whose timeout mode can be "stopped" (free) | A motor driver, not a servo. A gearbox, clutch, housing and mount are ours to design. Does not speak DroneCAN |
| **ODrive S1** | about $149 (a snippet only) | The same class: current limit, CAN, external absolute encoder input; 12-50 V | Rated 0-40 deg C ambient, too narrow for V2 as stated |

**No open design for a manned-aircraft autopilot servo was found**, on GitHub, the
homebuilt forums or in Kitplanes. The nearest is a homebuilt thread that drives trim
tabs with RC servos, overpowerable only because the tabs are small, with no clutch and
no position.

A current-limited brushless motor with an output-side absolute encoder is the shape an
open servo would take. It meets T2 by physics rather than by a clutch, it gives E5 (load)
for free, and it can meet P1 if the encoder is on the output. But it is a design project
with its own safety case, not a purchase, and it is out of this item's scope.

### 2.3 MGL: the one to bench, and its caveats

MGL's is the only servo that meets V4 (a published protocol), reads its output shaft,
limits its torque, and releases when commands stop. That is enough to make it worth one
unit on the bench. Three caveats are Bill's to weigh before it goes further:

1. **The protocol's licence conditions.** MGL's protocol document attaches eight
   conditions to using the protocol and the servo. Condition 5: "You will never use the
   servo in an application where its failure, howsoever caused, may result in damage to
   property, injury or death." Condition 6 then asks that failures be made harmless "by
   means of external safety mechanisms such as shear pins, clutches, couplings with
   designed failure points". Read literally, condition 5 rules out any aircraft
   autopilot, including MGL's own. Condition 7 forbids military use, including training.
   This is the same kind of limit as ArduPilot's code of conduct
   (`doc/flight_guidance.md` section 10). Safety and Compliance's reading (review on
   fix-gateway#734): condition 5 is an obstacle to naming the MGL servo in a public
   reference build, and not to one unit on the Pi 5 bench with no person or airplane on
   it. No engineering satisfies it, because any primary-control servo in a manned
   airplane is that application, so condition 6 does not cure it. A public build that
   tells builders to fit the servo would publish an instruction to use the part against
   its maker's terms. For condition 7, the issue in an open design is passing the
   restriction on to downstream builders. The cheapest way to settle it is to ask MGL in
   writing whether a published Experimental reference installation is acceptable to them.
   That is not legal advice, and the decision is Bill's (section 6).
2. **The documents are old.** The servo manual is dated October 2010. Nothing newer was
   found; the product is still on MGL's 2026 price list.
3. **ArduPlane does not speak MGL's protocol.** ArduPlane's CAN drivers include a Lua
   scripting driver, so a script on the flight controller, or a small bridge node, would
   translate DroneCAN commands to MGL frames. That is real work, and it bears on D7 (our
   own inner loop).

MGL's servo also fails P6, because it has one supply. With its own position as the only
one on the bus, a stick-switch disconnect would take the position away with the drive.
That is a further reason for section 2.4.

Three more properties of MGL's protocol bear on any bridge or installation, and the
bench test covers each (section 6):

- **Its timeout is credited only under E8.** MGL disengages when position requests stop,
  and recommends sending one "10 times per second even if position has not changed". The
  bridge in caveat 3 is the natural place to do that resending, and doing it there
  defeats the timeout. The bridge sends a request only when the inner loop sends a
  command.
- **The wrap.** Positions are 0-4095 from an arbitrary zero, and the servo moves "in a
  direction that will result in the fewest steps required". If the 4095-to-0 point falls
  inside the control's travel, a bridge that maps a travel fraction straight to counts
  will, at the crossing, command a move the servo takes the other way round: the control
  driven the wrong way into its stop at full set torque. So the installation puts the
  wrap point outside the travel arc, checked at P5's calibration, and the bridge clamps
  every target to the calibrated travel.
- **No internal stop.** "There is no limit to the number of turns permitted", so V3's
  external travel stops are mandatory with this servo.

### 2.4 A separate position sensor on each control run

This is the recommended way to meet section 1.2 on all three axes. It needs no new key
and no new CAN-FIX parameter. Both already exist:

- **CAN-FIX** has Pitch, Roll and Yaw Control Position, parameters 292, 293 and 294
  (0x124 to 0x126), -100 to +100 % at 0.01 % per count, in both the MakerPlane spec and
  our fork (`src/canfix.json`). That is 20,000 counts, finer than P3 asks.
- **fix-gateway** has `CTLPTCH`, `CTLROLL` and `CTLYAW`, -1.0 to +1.0 (`%/100`), `tol`
  200 ms (`database/control.yaml`). **Nothing writes them today**, and the CAN-FIX map
  (`config/canfix/map.yaml`) has no rows for 0x124 to 0x126. Mapping them is a small
  follow-up with a `scale` of 0.01, and a writer row in `writers.yaml` (section 4).

Sensors that would do it:

| Sensor | Price | Principle | Resolution | Supply | Temp | Output | Sealing | Fit |
|---|---|---|---|---|---|---|---|---|
| **Novotechnik RFC 4800, CAN J1939** | not found | Hall, two-part: sensor and a separate magnet on the shaft, no contact, no bearing | 14 bit / 360 deg, 1 kHz | 8-34 V | -40 to +105 deg C | SAE J1939 CAN, 1 or 2 channels | IP67 to IP69 | Best on paper: absolute, CAN, a second channel for later (section 5). J1939 is not CAN-FIX, so it needs a node or a gateway reader |
| **Novotechnik RFC 4800, analog** | GBP 112.94 ex VAT (RS UK, a snippet only) | as above | 12 bit, 5 kHz | 5 V or 18-30 V | -40 to +125 deg C | ratiometric analog, 1 or 2 channels | IP67 | Needs a small CAN node to digitise it |
| **Piher PST360 G2** | $52.55 (DigiKey, a snippet only) | Hall, hollow shaft | 12 bit analog, 14 bit SPI | 5 V or 7-25 V | -40 to +125 deg C | analog, PWM, SPI; CAN J1939 on request | IP67 | A cheaper sealed through-shaft option, needs a node |
| **Honeywell SPS-R360D** | $273-879 depending on seller (snippets) | Magnet collar sensed through a 3 mm gap | 0.01 deg | 12-30 V | -40 to +85 deg C | 4-20 mA | IP67, IP69K | No contact with the control at all; expensive |
| **ams AS5048A adapter board** | $18.09 (Mouser, a snippet only) | Hall array | 14 bit | 3.3 or 5 V | -40 to +150 deg C (chip) | SPI, PWM | none (a bare board) | The cheap bench choice; needs a housing for the airplane |
| **Ray Allen POS-12** | $79.95 (Spruce 11-01321), $79 (Ray Allen, Stein) | Slide potentiometer, 0-5 kohm, 1.2 in travel | analog | 5 V from the EFIS | not stated | analog | not stated | What builders use for trim and flap position today. A wiper that wears and a linear 1.2 in stroke: fails P8's spirit on a primary control, which moves every second of every flight |

The EFIS makers read surface position the same way: a potentiometer across 5 V into an
analog input (Dynon EMS general-purpose inputs; Garmin GEA 24 or GSU 73 `POS` inputs; GRT
aux inputs; MGL SP-10 sense inputs, 12 bit). Dynon says outright that it "does not sell
trim or flaps position sensors". No CAN-FIX sensor product exists. An aviation CAN gap
sensor exists (Crane FLEXtech 80-500), but its supply, temperature and price are not
published.

So **the control-position node is ours to build**: an absolute magnetic sensor per axis
(the RFC 4800 analog or the PST360 for the airplane; an AS5048 board for the bench) and a
small CAN-FIX node that sends parameters 292 to 294 at 50 Hz. It is the same kind of part
as the compass smart puck, and `can-fix-arduinolib` already exists for it.

### 2.5 What a simulator needs from the stick

The second use Bill named: the airplane's own controls flying the simulator. Sim hardware
sets the bar. Leo Bodnar's BU0836A, a common cockpit-builder interface, gives "12-bit
(4096 steps) resolution" and "500 position updates per second"; consumer sticks quote 14
to 16 bits. X-Plane calibrates each axis against the travel it actually sees, and its
joystick-file notes describe a cockpit builder whose axis "reports 16 bits of travel, but
you only use 10 bits". So P3's 12 bits is at the level of good sim hardware, and P4's 50
Hz is a floor, not a target: the CAN-FIX node can send faster on the ground. How the keys
reach X-Plane, and whether X-Plane takes them as joystick axes or by dataref, is a later
item's (the sim mode "our avionics fly", `PERSONAS.md` P9).

## 3. Yaw

**The first build needs yaw position, not a yaw servo.**

- **No yaw servo.** The reference build's autopilot is "flight controller + 2 servos +
  disconnect" (`PERSONAS.md` section 4), and the guidance brief flies pitch and roll only
  (`doc/flight_guidance.md` section 4.7). A yaw damper earns its place on airplanes that
  hunt in yaw, which is not the day VFR RV-8's mission. Neither of the two large kit
  vendors offers an RV-8 yaw mount: Garmin's yaw kit is for the RV-10 only, and Dynon's
  yaw hardware is for the RV-10 and RV-14 (Garmin 190-01115-01 Rev BA; Dynon order form
  04/2026). Leaving it out also removes an axis of runaway from the FHA.
- **Yaw position, yes.** The rudder pedals are the third axis the simulator needs, and
  later the input that says whether the pilot is holding rudder in a turn the autopilot is
  flying. It costs one more sensor on the same CAN node (section 2.4), with no servo, so it
  is cheap now and expensive to add after the panel and harness are built.
- **Provision a third servo channel** in the clutch driver and the harness, unwired, so a
  yaw damper on a later build is a parts change, not a redesign. The provisioned channel
  cannot engage with nothing connected: depending on how the clutch-power sense is wired,
  an unwired channel could otherwise read as engaged, or as not engaged, to section 9.8's
  sense.
- **P8 matters most on the rudder run**, because the pedals carry the brakes too. The
  yaw sensor's mounting cannot bind either.

## 4. What this asks of AFC6b's keys

AFC6b owns the servo keys; this note proposes none. Three points it hands to AFC6b and
its roadmap section 9.1 record:

- **Servo position and control position are different facts** until a servo meets P1, P2
  and P6. If both are on the bus, they are two keys with one writer each: the servo writes
  its own position, the control-position node writes the control's. A position-tracking
  check (command against servo position) uses the servo's; the simulator and the
  pilot-holding check use the control's.
- **The control's keys already exist:** `CTLPTCH`, `CTLROLL`, `CTLYAW`, with no writer
  today. Whoever builds the node adds the CAN-FIX map rows and a `writers.yaml` row. That
  is a new writer, so it gets its roadmap 9.1 entry and an Architecture pass like any
  other.
- **Yaw has a control-position key and no servo keys** on the first build.
- **Stick data bound for the simulator is a sim-mode path.** When the node is built, the
  sim-lock rules (`doc/sim_mode.md`, SIMLOCK1) should name its writer, so control
  position sent to X-Plane can never become a flight-display input. That belongs to the
  item that builds the node.

## 5. Fly by wire, later

An autopilot servo that a pilot can overpower and disconnect is not a fly-by-wire
actuator. In fly by wire the actuator is the only path to the surface, so it cannot be
overpowered or let go; it has to be redundant, and it has to keep working through the
faults that make this servo release. Nothing chosen here should pretend otherwise. What
should carry forward is the sensing and the messages. Control position measured on the
control run (P1, P2), at 12 bits and 50 Hz or better (P3, P4), with an explicit invalid
state (P7), is the pilot-input half of a fly-by-wire system. So it should be on CAN with a
published message, its node should be able to grow a second, independent sensor on the
same axis, and the keys should not assume that a servo exists for every axis that has a
position. What this choice must not rule out: two sensors per axis, a second CAN bus, and
an actuator that is not a clutch servo.

## 6. Parts line for the field list (proposed, not ordered)

For `makerplane/FIELD.md`, kind `decide, buy`, trip `order`. Prices as checked
2026-12-25; nothing is ordered until Bill says so.

| Item | Qty | Price | For |
|---|---|---|---|
| Decision: do MGL's protocol conditions (section 2.3) rule its servo out of a public reference build? | - | - | Bill |
| MGL servo, standard torque, if the answer is no | 1 | R 14,607 incl. VAT (MGL list); a US price was not found | Bench test against section 1: torque limit at the setting and at the maximum (T2a), release on request loss with requests from the commanding cycle only (E8), drag when unpowered, position with the drive engaged and free, no movement at engagement (E7), the wrap point placed outside the travel and targets clamped (2.3), a pull test to shear-screw break on a spare screw (J1) |
| ams AS5048A adapter board, plus a diametric magnet per board | 3 | $18.09 each (Mouser, a snippet only); magnets not priced | A bench control-position node, pitch, roll and yaw |
| A CAN-capable microcontroller board for that node | 1 | not priced | Sends CAN-FIX 292 to 294; writes `CTLPTCH`, `CTLROLL`, `CTLYAW` through the canfix plugin |

The sensor half is worth doing whatever the servo decision: it needs no servo, it is the
part that carries to fly by wire, and it feeds the simulator use at once. It is AFC6b's
bench (the Pi 5 CAN bus), not the airplane.

## 7. Sources

Checked 2026-12-25 unless marked.

- **MGL:** servo manual (October 2010), https://www.aircraftspruce.ca/catalog/pdf/Servo_User_Manual_11-16719.pdf;
  protocol and its conditions, https://www.mglavionics.co.za/Docs/Servo%20communications%20protocol.pdf;
  price list (07 Oct 2026), https://mglavionics.co.za/pricelistzar.pdf; SP-10, https://www.mglavionics.co.za/Docs/SP-10.pdf.
- **Garmin:** GSA 28 in the G3X installation manual 190-01115-01 Rev BA, https://static.garmin.com/pumac/190-01115-01_ba.pdf,
  and 190-02072-01 Rev 12 Appendix E, https://static.garmin.com/pumac/190-02072-01_12.pdf; Aircraft Spruce 11-11450,
  11-11441; GSA 8X, 190-00303-72 (manualslib).
- **Dynon:** SkyView System Installation Guide Rev AX (July 2026), tables 4 to 6, section 10 and Appendix E,
  https://dynonavionics.com/includes/guides/skyview/SkyView_System_Installation_Guide-Rev_AX.pdf (read for this study);
  https://dynonavionics.com/autopilot-servos.php; order form https://dynonavionics.com/downloads/order_form-042026.pdf.
- **GRT:** https://grtavionics.com/autopilot-documentation/; install manual
  http://grtavionics.com//media/Autopilot-Install-and-Setup-071718.pdf; Aircraft Spruce 11-09792.
- **Trio:** https://trioavionics.com/servo.htm; https://www.trioavionics.com/order.htm.
- **BendixKing / TruTrak:** Aircraft Spruce 11-17942, 11-17944, 11-18062; Vizion ICA Rev J; DigiFlight II install
  manual 1.39; US7044024B1, https://patents.google.com/patent/US7044024.
- **Advanced Flight Systems:** https://www.advancedflightsystems.com/autopilot-servos.php.
- **DroneCAN and ArduPilot:** https://github.com/dronecan/DSDL (`uavcan/equipment/actuator/`, Status has no fault
  field); https://ardupilot.org/plane/docs/common-dronecan-servos.html;
  https://ardupilot.org/plane/docs/common-servo-landingpage.html; ArduPilot `libraries/AP_DroneCAN/AP_DroneCAN.cpp`
  and `libraries/AP_PiccoloCAN/piccolo_protocol/Servo_source.xml` (master).
- **Hitec:** CAN/UAVCAN servo protocol manual v2.00,
  https://hitecrcd.co.jp/industrial/uploads/CAN%202.0A2.0B,%20UAVCAN_SERVO_protocol_manual_v2_00_EN.pdf; MDB1200WP,
  https://shop.multiplex-rc.de/en/servo-mdb1200wp-uavcan-dronecan-at-p9027/; AFC6b BOM (maos-workspace
  `makerplane/briefs/afc6b_bench_servo_bom.md`, 2026-12-01).
- **Volz:** DA 26 and DA 30 datasheets, https://www.unmannedsystemstechnology.com/wp-content/uploads/2016/01/DA-26-Datasheet.pdf,
  `.../DA-30-Datasheet.pdf`.
- **moteus and ODrive:** https://github.com/mjbots/moteus (`docs/reference`);
  https://docs.odriverobotics.com/v/latest/hardware/s1-datasheet.html.
- **Sensors:** Novotechnik RFC 4800 CAN J1939,
  https://www.novotechnik.com/resources/manuals/40_DS_491_RFC-4800_CAN_J1939_12_24V--enUS.pdf; RFC 4800 analog (a
  mirror, possibly an older revision); Piher PST360 (mirrors); Honeywell SPS-R, https://www.farnell.com/datasheets/2333096.pdf;
  ams AS5048, https://cdn.sparkfun.com/assets/e/d/e/1/d/AS5048_DS000298_4-00.pdf; Ray Allen POS-12, Aircraft Spruce
  11-01321 and https://www.rayallencompany.com/products/indsens.html; Crane FLEXtech,
  https://craneae.com/high-accuracy-can-output-proximity-sensor.
- **Sim hardware:** Leo Bodnar BU0836A, https://www.leobodnar.com/products/BU0836A/; X-Plane joystick files,
  https://developer.x-plane.com/article/creating-joystick-configuration-joy-files/.
- **CAN-FIX:** `src/canfix.json` in makerplane/canfix-spec and billmallard/canfix-spec (master), parameters 292 to 294
  and 320 to 322.
- **FAA:** the maos-workspace corpus (`reference/faa_text/`): 14 CFR 2025 title 14 volume 1 (parts 23 and 25); AC
  25.1329-1C Chg 2 (2026-02-13, now in the corpus); AC 23.1309-1E; AC 23.1311-1C; AC 90-89C; FAA-H-8083-15B and -16B.
- **Prices marked "a snippet only"** came from a search result, not the vendor's page, which refused the fetch.
