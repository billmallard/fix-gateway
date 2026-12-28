# APMEAS1: the wrong-law altitude loss, counted by AC 23-17C's method

Backlog `APMEAS1` (fix-gateway#816). The design is `doc/flight_guidance.md` 9.11. Everything here
runs on ATTSIM1's fitted SR22 (`tests/sr22_model.py`) with `dev`'s guidance computer and bounds.
No simulator session was flown, and nothing in the guidance computer or the provider is changed.

```
PYTHONPATH=.:src python3 doc/evidence/apmeas1/ac23_17c_loss.py doc/evidence/apmeas1/ac23_17c_loss.md
```

From the repository root, about 10 s. The full tables are in `ac23_17c_loss.md`.

## Why a second count

`doc/evidence/attbound1/residual.py` lets the wrong law fly until a bound releases it, about 10 to
15 s, and only then adds the pilot's 1 s or 3 s. AC 23-17C (2011-11-17, the section on 23.1329)
counts from the pilot's recognition:

- "A three-second delay following pilot recognition of an autopilot system malfunction, through a
  deviation of the airplane from the intended flight path, abnormal control movements, or by a
  reliable failure warning system in the climb, cruise, and descent flight regimes."
- "A one-second delay following pilot recognition ... in maneuvering and approach flight regimes."
- Altitude losses "are to be measured accurately and presented in the limitations section of the
  AFM", and the approach loss "provides the basis for establishing the minimum approach altitude
  during autopilot-coupled approaches".

AC 23-17C gives no multiplier from the loss to a height. Its one height rule is for coupled ILS
approaches (Figure 1's continuation): the wheels stay above "a limit line lying below the glide
slope, sloping upward at 29:1 from a point 15 feet above the runway threshold", and the lowest test
altitude that keeps them above it "is considered the minimum height for use". There is no coupled
approach yet (`APR`/`GP` is section 12), so it does not apply here; it is the Part 23 rule that takes
over when there is one, and at these loss sizes it is stricter than doubling. AC 25.1329-1C para
101b(4)(d)4(bb) (Chg 2, p. 84), for systems "not failure protected (that is, not fail-passive)",
which describes this one, gives the greater of 50 ft and "two times the height loss", and names AC
25-7D para 33.7.10.5 as the method (not read here). Both the loss and twice it are shown below; the
second is a transport rule borrowed for scale. AC 25.1329-1C para 100b(5)(b) allows a
recovery of up to 0.5 g of incremental normal acceleration; `residual.py` took 0.25 g.

## The result

Loss in ft at the bottom of the pull-out, at the AC's delay for the regime (3 s cruise and descent,
1 s approach and manoeuvring). "x2" is twice the loss. The *assumed* rows carry Safety and
Compliance's verdict (below).

Re-run with VSLIM1's vertical-speed limit in (fix-gateway#827): the 145 KTAS VS rows are 1 to 39 ft shallower, the provider holding the rate near 2,770 fpm where it reached 2,860 to 2,970; nothing else moved by more than 1 ft. The rows below are after VSLIM1 (before: 565 / 683 / 522 ft at 3 s and 0.25 g).

| Case | Recognition claimed | at | Loss, 0.25 g | x2 | Loss, 0.5 g | x2 |
|---|---|---|---|---|---|---|
| ALT hold, 145 KTAS (3 s) | the release (no alert comes first) | 10.6 s | 517 | 1,034 | 450 | 900 |
| | *assumed, refused in cruise ALT:* VSI 500 fpm off | 3.5 s | 147 | 294 | 116 | 232 |
| | *assumed, refused in cruise ALT:* pitch 5 deg off | 4.5 s | 203 | 406 | 161 | 322 |
| VS -500, 145 KTAS (3 s) | `AP MISTRACK`, the first alert | 12.2 s | 542 | 1,084 | 476 | 952 |
| | the release | 15.0 s | 649 | 1,298 | 582 | 1,164 |
| | *assumed:* VSI 500 fpm off | 3.3 s | 177 | 354 | 131 | 262 |
| | *assumed:* pitch 5 deg off | 4.9 s | 253 | 506 | 195 | 390 |
| VS -1,000, 145 KTAS (3 s) | `AP MISTRACK` | 12.5 s | 483 | 966 | 417 | 834 |
| | *assumed:* VSI 500 fpm off | 3.2 s | 197 | 394 | 139 | 278 |
| **Approach stand-in:** ALT at 95 KIAS, throttle 0.30 (1 s) | the release (no alert comes first) | 11.3 s | 402 | 804 | 345 | 690 |
| | *assumed:* VSI 500 fpm off | 4.0 s | 58 | 116 | 47 | 94 |
| | *assumed:* pitch 5 deg off | 3.7 s | 49 | 98 | 39 | 78 |
| | *assumed, alert threshold only:* 100 ft off | 7.5 s | 219 | 438 | 177 | 354 |
| **Approach stand-in:** VS -500 at 95 KIAS, throttle 0.18 (1 s) | `AP MISTRACK` | 12.6 s | 419 | 838 | 360 | 720 |
| | *assumed:* VSI 500 fpm off | 4.0 s | 82 | 164 | 59 | 118 |
| | *assumed:* pitch 5 deg off | 3.6 s | 68 | 136 | 48 | 96 |
| | *assumed, alert threshold only:* 100 ft off | 7.6 s | 232 | 464 | 182 | 364 |
| LVL, law at -10 deg, bounds alone (1 s) | the release (no alert comes first) | 10.0 s | 644 | 1,288 | 580 | 1,160 |
| | *assumed, refused:* no recovery 3 s after the press | 3.0 s | 322 | 644 | 262 | 524 |

A healthy LVL from the same point loses 249 ft (9.11), so the LVL rows are not all the fault's.

The approach stand-ins fly at 95 KIAS on the model's own conversion (106.7 KTAS) on the throttle
that trims each case, as AERO re-ran them; the cruise and descent cases keep the fit's 0.58. At 102
model KIAS, the model's reading of X-Plane's 95 at ATTX1's hand-over, AERO's runs move the VSI rows
by 1 ft or less.

## Safety and Compliance's verdict on the assumed rows

Judged against AC 25.1329-1C para 100b(3)(c), the published example of how AC 23-17C's three cues
are assigned to a phase of flight:

- **VSI 500 fpm off, cruise ALT: refused.** In en route cruise, recognition of a vertical path
  deviation "through the altitude alerting system can be assumed" (100b(3)(c)1): the alerter, not
  the VSI, and ALT has no altitude-deviation alert.
- **VSI 500 fpm off, descent VS: accepted** (100b(3)(c)2, "increasing/decreasing vertical speed,
  pitch attitude"). The script reads the indicated VSI, not the true rate.
- **VSI 500 fpm off, the approach stand-ins: accepted for the method only.** Today's approach modes
  are VS and ALT with no vertical path reference; 100b(3)(c)4 treats that like climb and descent,
  and 100b(4)(c) assumes a pilot "carefully monitoring". B1 below says why that is not enough for a
  single pilot.
- **Pitch 5 deg off: accepted where the VSI row is, refused in cruise ALT.**
- **100 ft off: accepted as an alert threshold, refused as an unalerted pilot cue.**
- **LVL, no recovery 3 s after the press: refused.** The pilot who pressed LVL has handed over an
  upset airplane, and a wrong law shows only as an improvement that does not come. LVL gets no
  pilot-recognition credit.

## Finding, against the certification method

Against the limitation of APMUH1 (200 ft AGL on approach, 500 ft AGL otherwise):

1. **On what the system itself says today, no use is supported.** In ALT and in LVL nothing is
   annunciated before the release. In VS, `AP MISTRACK` comes at about 12 s, 3 s before the
   release. Counted from those, the loss is about 350 to 650 ft (680 before VSLIM1).
2. **On a pilot who sees the VSI 500 fpm off, descent and the approach stand-ins are supported on
   this model; cruise ALT is not.** Approach: 58 to 82 ft at 0.25 g, so 116 to 164 ft doubled,
   under 200. Descent: 177 to 198 ft, so 354 to 396 ft doubled, under 500. Cruise ALT has no
   credited pilot recognition before the release, so nothing is supported there without a warning.
3. **It is sensitive to the assumption.** At a 5 deg pitch excursion the descent VS -500 case
   doubles to 508 ft at 0.25 g (390 ft at 0.5 g), just over 500; on the approach stand-ins the
   pitch row comes slightly before the VSI row and is supported. At 100 ft off the path nothing on
   approach is under 200 ft, at either pull-out.
4. **So the shortfall is the warning, not the limits.** A caution raised where the "VSI 500" row
   sits, 3 to 4 s in, would be the AC's "reliable failure warning system", and would put row 2's
   losses on a measurement in place of an assumption. A faster release is not needed to reach
   them. That is the part of APMON1 (fix-gateway#815) this result asks for. In cruise ALT it must
   be a rate or trend caution: an altitude-deviation alert at 100 ft gives 337 ft, 674 ft doubled,
   over 500. To be credited as the reliable warning, the caution needs:
   - (a) its own failure covered: a pre-engagement or continuous self-check, and the combined
     monitor-failure-plus-malfunction case analysed (AC 23-17C para 3b(4), which credits a monitor
     only with "a combined monitor failure and an autopilot malfunction" analysed and a
     "pre-engagement check of the monitor"). Otherwise a latent monitor failure silently puts the
     loss back on the alert and release rows;
   - (b) measurement against the wrong law most critical for the monitor, the one that sits just
     under its threshold longest. The -10 deg law slewed at 0.2 g here is the easiest for a rate
     threshold to catch;
   - (c) aural annunciation on approach (B1).
5. **LVL is not supported low**, on any row, and with the "no recovery 3 s" row refused it has no
   pilot-recognition credit at all: 262 to 322 ft from that row, of which 249 ft is a healthy
   recovery's own.

## Beyond the certification method

Safety and Compliance's judgement of where the answer above, though it follows the method, is not
enough (Bill, 2026-12-28: "We try to satisfy the certification standard first. If we deem that
level of safety still inadequate ... we can do what's right along with what's economically
viable."). It is kept apart from the finding: nothing here changes a row, and each item names its
cost.

- **B1. A single pilot at an MDA is not watching the VSI.** The approach rows credit a pilot who
  sees the VSI 500 fpm off, because AC 25.1329-1C para 100b(4)(c) assumes one "carefully
  monitoring the airplane performance". That assumption rests on a crew with a pilot monitoring.
  A single pilot levelling at an MDA looks outside for the runway, at the moment the ALT case
  flies. On approach, recognition is credited to the system's caution, aural as well as visual,
  and not to the pilot's scan. Cost: the APMON1 caution sounds on approach; no hardware. The
  approach figures then rest on the caution's measured time, not on the 4.0 s assumed.
- **B2. LVL's user cannot be the monitor.** No method here foresees a recovery mode pressed by a
  pilot who has handed over an upset. A release on a bound trip returns a descending airplane to
  that pilot. LVL's wrong law is caught by the system, and where the provider can hold wings
  level at a constant pitch independent of the wrong law, a bound trip in LVL holds that rather
  than releasing (9.11 C1). Cost: software in the provider; on the C core it rides with ILBOUND1.
  The pilot-facing text says that a healthy LVL itself loses about 250 ft from this hand-over:
  it is not a low-altitude recovery.
- **B3. A warning that nuisance-trips is not reliable.** A 500 fpm threshold may sit inside the VSI
  excursions of turbulence; nothing here has measured it. A caution that sounds often gets ignored
  or switched off, and then the losses fall back to the release rows. The method does not price a
  false alarm; this design does. Before the caution is credited, its trip rate is measured in
  simulated turbulence on the bench, and the threshold is set from that measurement, not from the
  VSI row above. Cost: bench time.
- **B4. The 250 ft obstacle-clearance line is withdrawn as a separate criterion.** No autopilot
  source sets it (FAA Order 8260.3G para 3-2-1.c is an approach-design criterion). Meeting the
  200 ft approach limitation with twice the loss already keeps the loss under 100 ft, inside 250 ft
  with room to spare. It stays relevant only if the doubling is dropped or a latent monitor
  failure goes uncovered, and both are covered in the finding.

## What it does not cover

- It is the stand-in model: one airplane, no flaps, one density (the fit is at 7,200 to 8,100 ft),
  so the "approach" rows are ALT and VS at 95 KIAS on a trimmed throttle, not an approach
  configuration at a low altitude. The SR22's gear is fixed, so the fit's drag already has it. The
  throttle line from idle to 0.58 is the model's assumption, not a fit. AERO's reading: at constant
  IAS the 3 to 5 s rows hardly move with density, and sea level would make the late rows about 15%
  lower in rate and 35% in pull-out height, so 8,000 ft overstates them. Approach flap would lower
  the trimmed pitch and add drag in the dive; both probably make the clean stand-in overstate the
  loss for this fault shape, unquantified.
- The 145 KTAS cases start at 135 to 161 model KIAS once settled (145 KTAS is 129 KIAS) and dive up
  through the band. Their early rows, 3 to 5 s in, are inside ATTX1's recorded 139 to 174 KIAS, and
  their rates are within its deepest recorded descent (-1,946 fpm) except VS -1,000's early rows
  and VS -500's pitch row (-2,163 to -2,701 fpm), a mild extrapolation at 0.82 to 1.00 g. The alert
  and release rows reach -2,600 to -3,000 fpm and up to 188 KIAS, past both the recorded 174 KIAS
  and -1,946 fpm, where the drag term is not validated; they already fail by a wide margin.
- The wrong law is one shape: -10 deg, slewed at the provider's 0.2 g. A slower wrong law is seen
  later by every row; the -2.5 deg LVL case in `ac23_17c_loss.md` shows that.
- The pull-out is a constant load factor, not flown, and the VS rows recover to level, not to the
  path, as `residual.py` does. Two simplifications pull opposite ways (AERO): the load comes on at
  once, where a pilot takes 0.5 to 1 s to build it (about +5 to +22 ft, most on the release rows);
  and the path reference freezes when the pull starts, where a VS path goes on descending under it
  (the VS rows conservative by about 14 to 28 ft). For the VS rows they roughly cancel; the ALT rows
  are about 5 to 10 ft short on the early rows. Neither moves a finding.
- The release rows match `residual.py` within 10 ft: the VS rows here take the path from the
  model's height, where `residual.py` takes it from the indicated altitude.
- Recognition by a pilot is a flight-test judgement in a certification. Nothing here is one.
