# ATTX1: the guidance computer flies X-Plane through pitch and bank

Bill ruled on 2026-12-26 that the inner-loop seam moves from targets to commanded pitch and bank (`doc/flight_guidance.md` section 3.6, decision D9). This is the first slice, flown the same day: the guidance computer's own laws command the attitude, and X-Plane's servos fly it. No ArduPlane is in the path.

![Altitude, vertical speed, heading and bank, pitch and trim through the flight](attx1_flight.png)

Grey is the autopilot off. The labels along the top are `APLAT | APVERT`.

## Setup

X-Plane 12.4.4-r2, Cirrus SR22 (G1000), 2026-12-26 16:09Z, a hand run of xplane-bench on the bench workstation in daytime (`20261226T160832Z`), with Bill's go. An external-controller session: an air start near RZS, X-Plane's autopilot off, the throttle hold released (the lever stayed at 0.58 to 0.59), the guards on. A gateway of this branch ran on the same machine with `XPLANE`, `GUIDANCE` and `XPLANE_INNER` on and the `xplane` plugin's `autopilot:` block off. The flight was commanded only as the panel commands it: `APCMD`, `ALTSEL`, `VSSEL` and `HEADBUG`, over netfix. Truth is the script's own RREF socket at 20 Hz; `fix.jsonl` is the bus at 5 Hz.

At the hand-over the aircraft was unguided: pitch -9 deg, -1,900 fpm, 95 KIAS.

## Results

| Step | What was asked | What flew |
|---|---|---|
| `LVL` | pressed with the autopilot off | engaged in 0.4 s; level in 4 s. The recovery overshot: +1,100 fpm, then -550, then level |
| `ALT` | pressed at 7,881 ft | taken in 0.4 s; held 7,863 to 7,883 ft |
| `VS` -500 to `ALTSEL` 7,400 | from 7,883 ft | taken in 0.4 s; 90% of the rate in 2.5 s; -507 to -527 fpm (mean -517); the capture began 95 ft above; captured with 0 ft overshoot; held 7,401 to 7,408 ft |
| `VS` +500 to `ALTSEL` 7,800 | from 7,401 ft | taken in 0.3 s; 90% in 3.0 s; **429 to 445 fpm (mean 442): 12% short**; captured with 0 ft overshoot; held 7,793 to 7,799 ft |
| `HDG`, bug +60 | 030 to 090 | taken in 0.3 s; on the bug in 33 s; 26.7 deg of bank at most (limit 25); 0.7 deg short at the end; altitude within 6 ft |
| `HDG`, bug -90 | 090 to 359 | on the bug in 51 s; 26.8 deg of bank at most; 1.4 deg past; altitude within 7 ft |
| `VS` -1,000 | `ALTSEL` far below | 90% in 2.4 s; -1,040 to -1,054 fpm (mean -1,047); IAS 155 to 175 |
| `ALT` | pressed at 7,207 ft, descending at 1,050 fpm | reference 7,210; 41 ft below it at the lowest; 12 ft low after 15 s |
| `AP` (disconnect) | | off in 0.2 s; the override cleared and X-Plane's servos off at once; `APDISC` `PILOT` |
| `AP` (engage again) | the flight director still on | engaged in 0.4 s, into its `HDG` and `ALT` |
| `DISC` | | off in 0.3 s; X-Plane released at once |

- **No message and no alert in the whole flight.** `APMSG` and `ILMSG` stayed empty, and `APMISTRK`, `APMISCMP` and `APLIMIT` stayed false.
- **The aircraft flew the command.** Over 1,693 samples engaged, pitch flown was within 0.2 deg of `FDPITCH` on average (standard deviation 1.3), and bank within 0.2 deg of `FDROLL` (0.9).
- **X-Plane's trim ran by itself** through every change (bottom panel).
- **The pilot owns speed.** IAS went from 95 KIAS at the hand-over to 175 in the -1,000 fpm descent, on a throttle nobody touched.

For comparison: on 2026-12-25, on ArduPlane pitch only, a selected -1,000 fpm flew between -120 and -900 fpm in waves, and THR0 measured 24 to 52% of the commanded rate with 26 to 57 s of lag (`makerplane/briefs/thr0_pitch_only_inner_loop_spike.md`). Speeds differ, so the two are not like for like.

## What it shows about the laws (for AERO)

The command is `laws.fd_pitch` and `laws.fd_roll` as they were written for the flight director: nothing was tuned for this flight.

1. **A steady rate error while the speed changes.** `fd_pitch` is the current pitch plus the flight path error. Closed through an attitude loop it has no integral of its own, so while the speed bleeds in a fixed-throttle climb the rate sits short (442 for 500), and while it builds in a descent the rate sits over (-517 for -500, -1,047 for -1,000).
2. **A large error is underdamped.** The `LVL` recovery from -1,900 fpm went to +1,100 fpm before it settled.
3. **The capture is slow by design.** `capture_lag_s` 5.8 is ArduPlane's lag; X-Plane's servos reach a pitch in about 3 s. The capture began 95 ft out at 500 fpm and took about 40 s.
4. **Bank went 1.7 deg past the 25 deg limit.** X-Plane holds about 1 deg past a commanded bank (XPB-034).

None of these needs the interface to change. They are a tuning item.

## What was not tested

A hardware yoke, turbulence, NAV, a speed protection bound, a command loss in flight (the unit tests cover it), speeds below 95 KIAS, another aircraft, the Beelink bench with the Tessera.

## What ran

- **`attx1_flight.py`:** starts the gateway and an xplane-bench external-controller session, then flies the steps over netfix. It uses `attprobe.py`'s RREF reader (ATTPROBE1, `doc/evidence/attprobe1/`).
- **`profile.yaml`:** the air start.
- **`plot_attx1.py`:** the figure.
- **`flight/`:** `truth.jsonl.gz` (20 Hz, each row tagged with the step), `fix.jsonl` (the bus), `steps.jsonl` (one record per step), the script's log and the driver's timeline. The driver's outcome reads `cancelled`: the script ends the session when its steps are done.

An earlier run the same day (`20261226T160436Z`) did not engage: the guidance computer refused `LVL` with "Monitor not independent: ROLL from the inner loop", because X-Plane is both the servos and the source of `ROLL`. The session ended on the bench's bank guard, unguided. That is why the X-Plane inner loop declares itself a simulator and the guidance computer does not make that check for one.

## Regenerate

```sh
cd doc/evidence/attx1
python3 plot_attx1.py flight attx1_flight.png
```

The flight, on the X-Plane machine, from xplane-bench's `driver` directory, with a gateway config that has the three plugins on:

```sh
python attx1_flight.py --profile profile.yaml --runs ../runs --driver . \
    --gateway-src <fix-gateway>/src --gateway-home <a home holding makerplane/fixgw/config>
```
