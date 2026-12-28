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

AC 23-17C gives no multiplier from the loss to a height. AC 25.1329-1C para 101 ("Approach without vertical path reference", item 4) does, for a system
that is not fail-passive: the greater of 50 ft and "two times the height loss". Both are shown
below, and the second is a transport rule borrowed for scale. AC 25.1329-1C para 100b(5)(b) allows a
recovery of up to 0.5 g of incremental normal acceleration; `residual.py` took 0.25 g.

## The result

Loss in ft at the bottom of the pull-out, at the AC's delay for the regime (3 s cruise and descent,
1 s approach and manoeuvring). "x2" is twice the loss.

| Case | Recognition claimed | at | Loss, 0.25 g | x2 | Loss, 0.5 g | x2 |
|---|---|---|---|---|---|---|
| ALT hold, 145 KTAS (3 s) | the release (no alert comes first) | 10.6 s | 517 | 1,034 | 450 | 900 |
| | *assumed:* VSI 500 fpm off | 3.5 s | 147 | 294 | 116 | 232 |
| | *assumed:* pitch 5 deg off | 4.5 s | 203 | 406 | 161 | 322 |
| VS -500, 145 KTAS (3 s) | `AP MISTRACK`, the first alert | 12.2 s | 565 | 1,130 | 492 | 984 |
| | the release | 15.0 s | 683 | 1,366 | 607 | 1,214 |
| | *assumed:* VSI 500 fpm off | 3.3 s | 177 | 354 | 131 | 262 |
| | *assumed:* pitch 5 deg off | 4.9 s | 254 | 508 | 195 | 390 |
| VS -1,000, 145 KTAS (3 s) | `AP MISTRACK` | 12.5 s | 522 | 1,044 | 446 | 892 |
| | *assumed:* VSI 500 fpm off | 3.2 s | 198 | 396 | 139 | 278 |
| **Approach stand-in:** ALT at 95 KIAS (1 s) | the release (no alert comes first) | 11.0 s | 412 | 824 | 351 | 702 |
| | *assumed:* VSI 500 fpm off | 3.7 s | 52 | 104 | 41 | 82 |
| | *assumed:* pitch 5 deg off | 4.1 s | 66 | 132 | 52 | 104 |
| | *assumed:* 100 ft off | 7.4 s | 231 | 462 | 185 | 370 |
| **Approach stand-in:** VS -500 at 95 KIAS (1 s) | `AP MISTRACK` | 12.3 s | 474 | 948 | 404 | 808 |
| | *assumed:* VSI 500 fpm off | 3.4 s | 82 | 164 | 58 | 116 |
| | *assumed:* pitch 5 deg off | 4.6 s | 137 | 274 | 99 | 198 |
| | *assumed:* 100 ft off | 7.0 s | 250 | 500 | 193 | 386 |
| LVL, law at -10 deg, bounds alone (1 s) | the release (no alert comes first) | 10.0 s | 644 | 1,288 | 580 | 1,160 |
| | *assumed:* no recovery 3 s after the press | 3.0 s | 322 | 644 | 262 | 524 |

A healthy LVL from the same point loses 249 ft (9.11), so the LVL rows are not all the fault's.

## Finding, against the certification method

Against the limitation of APMUH1 (200 ft AGL on approach, 500 ft AGL otherwise):

1. **On what the system itself says today, no use is supported.** In ALT and in LVL nothing is
   annunciated before the release. In VS, `AP MISTRACK` comes at about 12 s, 3 s before the
   release. Counted from those, the loss is 350 to 680 ft.
2. **On a pilot who sees the VSI 500 fpm off, both figures are supported on this model.** Approach:
   52 to 82 ft at 0.25 g, so 104 to 164 ft doubled, under 200. Cruise and descent: 147 to 198 ft,
   so 294 to 396 ft doubled, under 500. That recognition is an assumption, and it is for Safety and
   Compliance to accept, change or refuse.
3. **It is sensitive to the assumption.** At a 5 deg pitch excursion the approach VS case doubles
   to 274 ft at 0.25 g and 198 ft at 0.5 g; at 100 ft off the path nothing on approach is under
   200 ft.
4. **So the shortfall is the warning, not the limits.** A caution raised where the "VSI 500" row
   sits, 3 to 4 s in, would be the AC's "reliable failure warning system", and would put row 2's
   losses on a measurement in place of an assumption. A faster release is not needed to reach
   them. That is the part of APMON1 (fix-gateway#815) this result asks for.
5. **LVL is not supported low**, on any row: 262 to 322 ft from the earliest recognition, of which
   249 ft is a healthy recovery's own.

## Beyond the certification method

Left for Safety and Compliance's review of this result: where it judges the answer above
inadequate, with its reason, kept apart from the finding above (Bill, 2026-12-28: "We try to
satisfy the certification standard first. If we deem that level of safety still inadequate ... we
can do what's right along with what's economically viable.").

## What it does not cover

- It is the stand-in model: one airplane, no flaps or gear, one density (the fit is at 7,200 to
  8,100 ft), so the "approach" rows are ALT and VS at 95 KIAS, not an approach configuration at a
  low altitude. The 145 KTAS cases pass the fit's 140 KIAS as they dive.
- The wrong law is one shape: -10 deg, slewed at the provider's 0.2 g. A slower wrong law is seen
  later by every row; the -2.5 deg LVL case in `ac23_17c_loss.md` shows that.
- The pull-out is a constant load factor, not flown, and the VS rows recover to level, not to the
  path, as `residual.py` does.
- The release rows match `residual.py` within 10 ft: the VS rows here take the path from the
  model's height, where `residual.py` takes it from the indicated altitude.
- Recognition by a pilot is a flight-test judgement in a certification. Nothing here is one.
