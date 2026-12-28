# ILOOP3: X-Plane's SR22 tuned from scratch by the tune sequence, then section 8's steps on its gains

Backlog item ILOOP3 (fix-gateway#754, board AER-9263). The tune sequence (`fixgw.ilbox.tune`;
`doc/own_inner_loop.md`, "As built (ILOOP3)") flew X-Plane's SR22 from no gains, fitted it, and set
the core's gains. The core then flew ILOOP2's section 8 steps on those gains, through the box and
X-Plane's servo entry. Nothing in the gains was edited by hand.

![The tune on X-Plane's SR22, session t3: pitch, bank, the surfaces and IAS against the simulator's clock, the phases shaded](t3/tune.png)

## Setup

X-Plane 12, Cirrus SR22. Each run was an external-controller session with the autopilot epic's
any-time pass (`profile.yaml`: ATTX1's air start, 6 nm before RZS at 8,000 ft). ILOOP2's two private
gateways of this tree ran on the Beelink beside the bench's own fixgw, which was not touched
(`../iloop2/gateway.sh`): `attitude` (xplane_inner, netfix 3491) and `core` (no inner loop, netfix
3492). `orchestrate.sh` submits the session, releases it and collects the record. `iloop3_flight.py`
flies it:

1. **Trim.** The attitude side engages LVL, then ALT, on X-Plane's own servos. It holds for 40 s and
   until the speed has settled, so that X-Plane's electric trim runs (XPB-036).
2. **Tune.** `python -m fixgw.ilbox --tune tune.json --vy 101 --v-low 90 --v-fast 177 --hold 60`
   takes the airplane from X-Plane's servos (it turns them off, and the attitude side lets go by
   itself), and flies the sequence from no gains. The speeds are the SR22 POH's: Vy, 1.3 Vs1 and
   Vno.
3. **Catch.** Once the record is written the box holds the airplane on its new gains, until the
   attitude side's LVL turns X-Plane's servos back on. The attitude side then holds ALT while the
   box starts on the record (`--params tune.json`).
4. **The steps**, on the core side: the core side's LVL takes the airplane from the attitude side
   with no gap. Then ILOOP2's steps: ALT 20 s; VS -1,000 for 1,000 ft and its capture from above;
   ALT 60 s, then VS -500 for 500 ft and its capture; VS +500 for 1,000 ft and its capture from
   below; HDG +60, -90 and +90; ALT 20 s; DISC.

Truth came from one RREF socket at 20 Hz, and each side's bus was logged at 5 Hz. The bench lock was
held for each flight. In every run the hardware throttle axis read 1.0, so the throttle was held at
0.70, as in ILOOP2's s3.

| Run | Session | Tree | Result |
|---|---|---|---|
| `t1/` | `abbc0bb0d0ba`, 17:56Z | `022030ac` | **The tune stopped** on its 30 deg bank guard, 15 s in. See below |
| `t2/` | `7f7020df0a55`, 18:09Z | `b9269cff` | Both axes fitted at the reference speed. **The tune stopped** in the transit to Vy. See below |
| `t3/` | `9c261b12bdbd`, 18:26Z | `c14d65f7` | **The tune finished in 106 s**, and the core flew every step on its gains: `FINISHED`, no `ILMSG` |

## t3: the tune (`t3/tune.md`, from `tune_report.py`)

- **The gains it set:** `k_t` 0.132, `k_q` 0.0178, `k_ti` 0.0329, `k_turn` 0.172, `k_phi` 0.0216,
  `k_p` 0, `k_pi` 0.00043, `v_ref` 129.9 KIAS, and `s` 0.54 to 1.57. ILOOP2's hand gains were
  `k_t` 0.10, `k_q` 0.05, `k_ti` 0.012, `k_turn` 0, `k_phi` 0.025 and `k_p` 0.006.
- **The fits:** pitch at 129.9 KIAS has r-squared 0.99 on the rate, 0.99 on the pitch and 0.96 on
  the VSI. Roll is 0.998 on both. At Vy, 100 KIAS, pitch is 0.98 to 0.998 and roll 0.98.
  - The pitch loop it set, on the fit: within 5% of a step in 0.89 s, with 4.8% overshoot.
  - Gain margin 5.7 at the reference speed and 5.8 at Vno. Half of it at Vno allows `s` up to
    1.57, against 2.08 needed at 90 KIAS: the clamp is short (`doc/own_inner_loop.md`).
  - That gain margin is really a delay margin (AERO's review, AER-9287). At Vno the loop takes
    116 ms more delay than modelled on the schedule, and 27 ms at the clamp's end. That is enough
    on X-Plane, and not for another host or a servo (`doc/own_inner_loop.md`, "As built (ILOOP3)").
- **The schedule** held at Vy, against dynamic pressure: the elevator 0.89, the pitch stiffness
  1.11, the aileron 1.02.
- **Each input** drew enough response on its first try at the reference speed: 0.03 of travel in
  pitch, 0.06 in roll. At Vy each was flown again at twice that. The four fits took 0.1 to 2.5 s
  each, aside, while the airplane flew on. Frame gaps: median 20 ms, most 80 ms, none at 200 ms.
- **The catch:** X-Plane's servos took the airplane from the box's hold after 0.3 s.

## t3: section 8's steps on the sequence's gains (`t3/table.md`, from `../iloop2/analyze.py`)

| Step | Yardstick | our core, the sequence's gains (t3) | our core, ILOOP2's hand gains (ILOOP2 s3) |
|---|---|---|---|
| `VS` -1,000 | within 14%, lag 5.8 s | bus -995, +0.5%; lag 4.7 s; no mistrack | -997, +0.3%; lag 4.6 s |
| capture from above | 50 ft, no rise | 6 ft over; no rise | 7 ft over; no rise |
| `VS` -500 after 60 s level | within 14%, lag 5.8 s | bus -496, +0.7%; lag 3.6 s; no mistrack | -496, +0.6%; lag 3.9 s |
| capture from above | 50 ft, no rise | 5 ft over; no rise | 5 ft over; no rise |
| `VS` +500 | within 5%, lag 5.8 s | bus +488 (+478 to +493), -2.2%; lag 5.7 s | +492, -1.5%; lag 5.2 s |
| capture from below | 50 ft, no rise | 6 ft over; no rise | 6 ft over; no rise |
| `HDG` +60 | 0.7 deg, no overshoot, 50 ft | the bank peaked 0.3 deg past the 20.6 deg command, which it never held 5 s; 0 past the bug; 1 ft | within 0.41 deg; 0 past; 4 ft |
| `HDG` -90 | as above | within 0.23 deg of the command; 0 past; 2 ft | within 0.42 deg; 0 past; 6 ft |
| `HDG` +90 | as above | within 0.43 deg; 0 past; 2 ft | within 0.55 deg; 0 past; 5 ft |
| ALT 20 s, 60 s, 20 s | 1.1 m (3.6 ft) | 1.3, 0.5, 0.2 ft | 1.4, **5.3**, 0.1 ft |
| `ILPEFF` engaged | | -14.2% to +6.9% of travel | -7.5% to +6.7% |

Every row is within its yardstick. VS +500's lag, 5.7 s, is 0.1 s inside it. The climb bled from
143 to 106 KIAS, and its worst sample was 4.4% short of the rate.

- **The measures** are ILOOP2's (`../iloop2/README.md`). The rates are the bus `VS`, X-Plane's
  indicated vertical speed, which the law flies. The truth's geometric rate ran 7 to 23% off it,
  as in ILOOP2: X-Plane's weather moves the altimeter.
- **The ALT holds** are judged against truth's indicated altitude. ILOOP2's 5.3 ft was a step in
  X-Plane's pressure field (its README), so the two 60 s holds are not comparable.

## What t1 and t2 found

Each stop was the sequence's own guard or limit. In both, the attitude side caught the airplane
and the session ended normally.

- **t1: hands off, X-Plane's SR22 rolls away at about 1.5 deg/s.** The first roll input was a
  3-2-1-1 of 0.02, too small. It was flown again at 0.04, open loop, with 6 s of free response
  each. The wings went unheld for 13 s, and the bank reached the 30 deg guard. The fix: one 1-2-1
  input (no net area, so it leaves the bank where it found it), starting at 0.06, with 2 s of free
  response. Each fit also now starts from the rate the airframe already had, not from zero. On a
  stand-in rolling off at 1.5 deg/s, that took the roll fit's r-squared from 0.76 to 0.999.
  `tests/ilbox/test_tune.py::test_an_airframe_rolling_off_hands_off_still_tunes` holds it.
- **t2: the transit to Vy swung undamped.** The pitch command followed only the integral of the
  speed error. The SR22 swung between 89 and 111 KIAS every 32 s, with the pitch from -2 to +13
  deg, and the 150 s limit stopped it. The pitch now follows the error and its integral. dV/dt is
  about -g dtheta, so that puts the speed loop at 0.15 rad/s with damping 0.9, whatever the drag.
  t3 settled at Vy in 25 s (the chart above).
- **Both: an LVL at the air start's hand-over was released "Air data lost" about 6 s in, with true
  air data.** That is AIRLAG1 (maos-workspace BACKLOG): the guidance computer's air-data check
  starts its lagged reference at the flight path while the VSI is still behind. The trim step
  presses LVL again; its second attempt held in every run. The kit also hands the airplane over
  with no gap, so no later engage starts in a transient. ILOOP3's result does not depend on that
  fix.

## X-Plane's SR22 against CI's model of it

The sequence's fits on X-Plane differ from `tests/sr22_surface.py`, the model CI flies, scaled to
the same 146 KTAS. On X-Plane the elevator is 1.6 times as effective, the aileron 2.6 times, and the
roll damping 3.4 times. That model's roll mode came from a fit with an r-squared of 0.43
(`../iloop2/fit_surface.py`), and its reach was 154 to 168 KTAS with small ratios. t3's record could
refit it. That is not done here: CI's model stays ILOOP2's, and the tune sequence passes section 8
on it too.

## What was not tested

- **Only one airframe on X-Plane, one session to the end.** That session was the third, after two
  changes the first two forced.
- **Section 8's rows** that ILOOP2 flew only on the model were flown only on the models here too:
  LVL from 26 deg nose down (wings level and at 45 deg of bank), the pilot holding the yoke, a power
  cut, the injected faults, and engaging in a climb. See `tests/ilbox/test_flight.py`, on all
  three airframes.
- **A servo's own dynamics.** The surfaces are X-Plane's ratios. The gain margin is the fitted
  model's, with the fitted delay plus the host's step, and was not measured by a gain injection.
- Also not tested: the AOA limit (no calibrated vane), wind and turbulence, and flaps.

## Regenerate

```sh
cd doc/evidence/iloop3
python3 tune_report.py t3/tune.json.gz > t3/tune.md
python3 tune_report.py t3/tune.json.gz --png t3/tune.png
python3 ../iloop2/analyze.py t3 > t3/table.md
# a rehearsal, here, against the stand-in X-Plane (the SR22 model behind UDP, with its roll-off):
PYTHONPATH=<tree>:<tree>/src python3 standin_xp.py 49120 &
XP=127.0.0.1 XP_PORT=49120 PY=python3 sh ../iloop2/gateway.sh <tree> home_attitude attitude
XP=127.0.0.1 XP_PORT=49120 PY=python3 sh ../iloop2/gateway.sh <tree> home_core core
python3 iloop3_flight.py --out reh --src <tree>/src --home home_core --xp 127.0.0.1 --xp-port 49120 &
touch reh/GO      # once reh/READY appears
# a session, from the agent container, with the bench free:
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh t4
```
