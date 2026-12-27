# XPSYNC1 bench evidence (AER-8975, fix-gateway#713)

The bench's `ours` position used to turn the xplane autopilot adapter off. That
also stopped `NAV1CRS`, `NAV2CRS`, `HEADBUG`, `ALTSEL`, `VSSEL`, `IASSEL` and
`BARO` from reaching X-Plane. With this branch, `ours` keeps the adapter on
with `commands: false`, which syncs the targets and nothing else. This folder
holds the kit for the definition of done on the Beelink, in `ours`:

1. Bill's table agrees. With NAV1CRS 088, NAV2CRS 094 and HEADBUG 114 on the
   panel, X-Plane's own dials read the same.
2. A `BARO` change moves `ALT`.
3. The VOR test on RZS, NAV1 and NAV2. The course goes through 360 degrees,
   the station is crossed, and one radial is flown inbound and one outbound.
   The numbers and HSI frames are recorded.

## The kit

- `drive.py` runs on the Beelink, beside the bench gateway (netfix 3490). It
  has its own RREF socket to X-Plane, so every "reached X-Plane" is X-Plane's
  dataref, not the bus.
  - **In the hold** (sim paused): both radios are tuned to RZS (114.90). Then
    each of the seven settings is written on the bus, read back from
    X-Plane's dial, and checked held on the bus. Next, X-Plane's dial is
    moved by DREF, as its knob would move it, and the bus must follow.
    `servos_on` and `flight_director_mode` are watched for the whole run and
    must stay 0.
  - **After the release**, our autopilot flies AP, HDG (toward RZS) and ALT.
    The heading bug is checked again, since X-Plane may not take knob steps
    while paused. Then `BARO` goes up 0.10 inHg: `ALT` must rise more than
    70 ft within 3 s, and `GPS1TALT` must move less than 30 ft.
  - **The course sweep**, on NAV1 and then NAV2, with the HSI on that radio.
    The course goes 000 to 350 in 10-degree steps. Each step is held 1.5 s
    after X-Plane's OBS shows it.
  - **The station crossing**, then the outbound radial for 240 s, then its
    reciprocal inbound for 240 s. The heading bug is steered by the needle, as
    a pilot flying HDG would do it (30 degrees of intercept at full scale).
    This is not VOR NAV mode, which is out of scope.
  - Frames of the kiosk are taken at the hold, at 000/090/180/270 in each
    sweep, after the crossing, and on each radial.
  - Outputs: `keys.csv` (the bus at 5 Hz), `xp.csv` (X-Plane at 5 Hz),
    `sync.json`, `sweep.csv` (every judged sample), `summary.json`, frames.
- **What each sample is judged against.** The airplane's `LAT`/`LONG`, and RZS
  from FAA CIFP 2611 (`SUSAD RZS`: N34 30 34.32, W119 46 15.56, declination
  E014.0). The radial is the true bearing from the station less 14 degrees.
  The sample is FROM when the radial is within 90 degrees of the course. The
  needle deviation is `course - radial` (FROM) or `radial + 180 - course`
  (TO), with right positive. The expected `NAVnCDI` is that over a 10-degree
  full scale, clamped to 1.
  - Judged: the side, and TO/FROM, except within 5 degrees of abeam and
    within 1 nm of the station.
  - Measured, not judged: the size of the needle error inside full scale,
    `cdi_err`. X-Plane's VOR full scale is not documented in `DataRefs.txt`,
    so its value is the result.
- `orchestrate.sh` runs in the agent container and holds XPBENCH_TOKEN.
  - It stages this branch with `bench-deploy.sh --ref`.
  - It installs this branch's `sitlbench.py` and the tagged `commands:` line,
    keeping backups, and restarts the service. It checks that `ours` loads
    `commands: false`.
  - It submits `profile.yaml` as an external-controller session, the id in
    `~/sitlbench/flythrough`. It runs `drive.py`, releases the hold, and
    follows the session.
  - Its teardown puts both files back from their backups, runs
    `--restore=fix-gateway`, and restarts the service.
- `add_commands.py`: the tagged line, as this branch's `install` adds it,
  without install's binary copy.
- `profile.yaml`: an air start 12 nm before RZS at 8,000 ft, inbound.

```sh
KEY=<beelink key> BD=<maos-workspace>/makerplane/processes/paperclip/scripts/bench-deploy.sh \
  sh orchestrate.sh x1
```

## Sandbox rehearsal (2026-12-25, no X-Plane)

`dry/fake_xplane.py` is a stand-in X-Plane. It models the seven dials, the
heading knob's commands, both NAV radios and a VOR at RZS. Its point flies at
150 kt from 6 nm east of RZS, westbound over the station. `dry/gateway.py` is
a private gateway from this branch, with the adapter targets only and the NAV
radios. The driver ran with `--dry`: no service checks, no autopilot, no
frames. The record is in `dry/run/`.

| step | result |
|---|---|
| both radios tuned to RZS | ok |
| each setting reaches X-Plane and comes back | ok, all seven |
| HEADBUG reaches X-Plane in flight | ok |
| BARO + 0.10 moves ALT | ok (+94 ft, TALT 0) |
| NAV1 / NAV2 course sweep | ok: 36/36 side and TO/FROM, each |
| the station crossed | ok |
| radial 256 outbound / 076 inbound | ok |
| X-Plane's autopilot never came on | ok |

The commands sent to the stand-in sim were `heading_up` and `heading_down`,
nothing else (`dry/run/xp_in.jsonl`).

The rehearsal proves the plumbing only. The stand-in computes its needle with
the same formula as the judge, so `cdi_err` is 0 by construction. The first
two rehearsals found two bugs in the driver, both fixed: `NAVnFREQ` is MHz on
the bus, and `LAT`/`LONG` need compute's position select.

## Bench run x1 (2026-12-26, session 194c0ac733d5, Beelink, ours)

The run staged this branch and loaded `commands: false`. `sitlbench.py status`
reported `"autopilot": true, "commands": false`. It flew 05:14-05:28Z. The
teardown restored the bench: `sitlbench.py` and `xplane.yaml.custom` from
their backups, fix-gateway on dev `e7e97343`, and AER-8978's pyEfis claim.
Everything is in `x1/`.

| step | result |
|---|---|
| both radios tuned to RZS 114.90 | ok |
| each setting reaches X-Plane and comes back, in the hold | ok, all seven (below) |
| our autopilot flies HDG and ALT | ok |
| HEADBUG reaches X-Plane in flight | ok (338 / 338.0) |
| BARO + 0.10 moves ALT | ok, but see the note below |
| NAV1 course sweep | 36/36 OBS reached, side and TO/FROM; worst needle error inside full scale 0.011 |
| NAV2 course sweep | 36/36; worst 0.012 |
| the station crossed | closest 0.1 nm; TO went FROM at 0.15 nm |
| radial 042 outbound | 60/60 FROM; needle within 0.05 of centre |
| radial 042 inbound (course 222) | 55/55 TO; within 0.28 while intercepting |
| X-Plane's autopilot never came on | ok: `servos_on` and `flight_director_mode` stayed 0 |

Bill's table, read from X-Plane's own datarefs, not from the bus:

| | panel | X-Plane | X-Plane knob moved to | bus after |
|---|---|---|---|---|
| NAV1CRS | 088 | 88.0 | 120 | 120.0 |
| NAV2CRS | 094 | 94.0 | 130 | 130.0 |
| HEADBUG | 114 | 114.1 | 140 | 140.0 |
| ALTSEL | 9000 | 9000 | 7000 | 7000 |
| VSSEL | 500 | 500 | -300 | -300 |
| IASSEL | 120 | 120 | 105 | 105 |
| BARO | 30.12 | 30.12 | 29.82 | 29.82 |

![The eight sweep frames: the HSI at 000/090/180/270 on NAV1 and on NAV2, each labelled with the computed and the measured needle and TO/FROM](x1/hsi_sweep_montage.png)

![The HSI in the hold, after the crossing, on the outbound radial and on the inbound course](x1/hsi_flight_montage.png)

**The needle's scale.** Inside full scale, `NAVnCDI` matched the computed
deviation over 10 degrees to within 0.012 (8 samples, `sweep.csv`). So
X-Plane's VOR full scale on this bench is 10 degrees, and the 0.4 scale on
`NAVnCDI` is right. All other sweep samples were at full scale, on the
expected side.

**The BARO step was short.** The driver set `BARO` back as soon as `ALT` had
risen 70 ft, so 30.02 was held for about 0.4 s. In that time `ALT` - `GPS1TALT`
went from -20 ft to +28 ft (`keys.csv`, t 31.6 to 32.1). That is +48 ft, while
0.10 inHg should settle near +92 ft. It shows that a `BARO` change on the
panel moves `ALT` now, where before it could not. It does not show the
settled size. In the hold, with X-Plane paused, `BARO` 30.12 did not move
`ALT`.

**X-Plane moved its own VS dial.** At t 25.4 s, 3 s after the release, with the
SR22 sinking about 3,000 fpm and its autopilot off, X-Plane's `vvi_dial_fpm`
went from 500 to -2800. Neither the driver nor the adapter wrote it, and the
session timeline shows nothing from xplane-bench then. The adapter copied it
to `VSSEL`, as a sim-side change, which is what "both ways" asks. It stayed
there for the rest of the flight. The other six dials never moved without a
write. Our guidance flies `VSSEL` on a VS press from another mode, so a VS
press would then have asked for -2800 fpm. Before this branch, `ours` never
synced `VSSEL`. This is on the PR for Bill: whether `VSSEL` (and `IASSEL`)
should come back from X-Plane in `ours`.

**Not shown.** `NAVnID` read empty in the hold. X-Plane fills it only while it
hears a station, and the NAV flag shows on the hold frame, so the paused sim
was not receiving. It was not re-read in flight.
