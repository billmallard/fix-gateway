# ILMON1 on X-Plane: the contract, with the words on the glass

Backlog `ILMON1` (fix-gateway#820). The design is `doc/flight_guidance.md` 9.13.
X-Plane 12, Cirrus SR22, one xplane-bench external-controller session a run, on the autopilot
epic's any-time pass (pyEfis#651), 2026-12-30 in daytime. Run `b3` passed all five steps.

## The kit

APMON1's (`../../apmon1/`), unchanged except for the parts below:
- `push.sh` puts this tree on the Beelink.
- `gateway.sh` runs a private gateway beside the bench's, with xplane, guidance, xplane_inner,
  compute and CAS. It sets no `monitoring_tier`, so the setting is `soft_ifr`, the default.
- `inject.py` holds the plants.
- `../../apmon1/glass.sh` runs a private pyEfis on Xvfb `:28`.
- `orchestrate.sh` submits the session, holds the bench lock, releases it and collects.

X-Plane's provider meets Soft IFR as built. It declares `BOUNDS,LIMITS,INERTIALV,SIM` and is a
simulator's, so nothing is said and nothing is refused. To show the refusals with a live provider,
`inject.py` plants what a box that is not a simulator's would declare, while `<run>/PLANT` holds:
- `none`: nothing;
- `noatt`: `BOUNDS,LIMITS,INERTIALV`, with no attitude sensor of its own.

Each plant also turns `SIMULATOR` off, and takes 7.2's writer check as passed (run `b2`, below).
While `<run>/TIER` holds `hard_ifr`, the engage is held against Hard IFR. `ilmon1_flight.py` then
flies these steps:

| Step | Setting | Declared on `ILMON` | Press | Engaged | `APMSG` on the glass |
|---|---|---|---|---|---|
| met | Soft IFR | `BOUNDS,LIMITS,INERTIALV,SIM` (as built) | AP | yes | (nothing) |
| none | Soft IFR | (nothing, planted) | AP | no | "AP refused: servo controller has no limits of its own" |
| none-lvl | Soft IFR | (nothing, planted) | LVL | no | "LVL refused: servo controller has no limits of its own" |
| noatt | Soft IFR | `BOUNDS,LIMITS,INERTIALV` (planted) | AP | no | "AP refused: servo controller has no attitude sensor of its own" |
| hard | Hard IFR | `BOUNDS,LIMITS,INERTIALV,SIM` (as built) | AP | yes | "AP on, not Hard IFR equipped: no backup computer, +2" |

The rows are from `b3/steps.jsonl`. The "+2" stands for own attitude sensor and own air data:
X-Plane's provider takes both from the same program as the bus.

![The private pyEfis's Autopilot tab in run b3, after AP was pressed on a planted declaration of nothing: "AP refused: servo controller has no limits of its own"](b3/frames/none-crop.png)

The crops in `b3/frames/` are x 1258 to 1920, y 0 to 330 of the 1920x1080 frame, at native scale:
`met`, `none`, `noatt` and `hard`. `none-autopilot-tab.png` is the full screen. The tab's message
line wraps each of these 52 to 63 character messages onto two rows, and the top of the first row
runs into the bottom of the key row. The words all read, but the layout clips them. That is the
pyEfis message line, not this item.

## The runs

| Run | Tree | Result |
|---|---|---|
| `b1` | c4b1e39b | did not fly: another run (AER-9375) held the bench lock for 5 min; cancelled |
| `b2` | c4b1e39b | met and hard passed; the three planted refusals said "Monitor not independent: ROLL from the inner loop" |
| `b3` | 13f1f04b | 5 of 5 |

**b2's finding.** With `SIMULATOR` off, X-Plane's provider writes under the same plugin as the
display's `ROLL` and `PITCH` (`xplane`), so 7.2's writer check refused it first. That is the right
refusal for that wiring. A box that reads the display's attitude over the bus comes under another
writer, passes the writer check, and meets ILMON1's refusals. That is the case they exist for (9.13,
"The 8.3.2 gap"). From `b3` on, the plant takes the writer check as passed.

## Regenerate

```
KEY=<beelink key> sh doc/evidence/ilmon1/bench/push.sh
KEY=<beelink key> sh doc/evidence/ilmon1/bench/orchestrate.sh <run>     # XPBENCH_TOKEN set
```

The orchestrator runs where `XPBENCH_TOKEN` is set. The gateway, the glass and the flight run on the
Beelink. The bench's own fixgw and pyEfis are not touched, because the session is listed in
`~/sitlbench/flythrough`.
