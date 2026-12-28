# APMON1: an early caution when the airplane diverges from the mode's vertical target

Backlog item APMON1 (fix-gateway#815, AER-9301). The design is `doc/flight_guidance.md` 7.2 (the two
early rows), 9.11 (the cases re-counted) and 9.12 (APMUH1's basis). The code is
`src/fixgw/plugins/guidance/monitor.py` (`Diverge`, `Arrest`), and the tests are
`tests/plugins/guidance/test_divergence.py`.

![X-Plane run m3, the private pyEfis 0.7 to 1.4 s after the caution: the PFD's CAS marker at CAUTION, the CAS tab's AP MISTRACK line, and the Autopilot tab's message "ALT mistrack: diverging -499 fpm, check pitch"](apmon1_m3_caution.png)

The figure is cropped from `m3/frames/3c-autopilot-tab.png` (x 900-1245, y 680-970: the PFD's
annunciators and CAS marker), `m3/frames/3b-cas-tab.png` (x 1258-1920, y 0-300) and
`m3/frames/3c-autopilot-tab.png` (x 1258-1920, y 0-310), at native scale. `CAS TEST` is the
gateway's own test line, not this item's.

## What it is

Two rows on the response monitor, read from the EFIS's `ALT`, `VS` and `PITCH`, never from the
law's output, so they judge a wrong law at either level. Both are said once on `APMSG` and raised as
`AP MISTRACK` (`APMISTRK`), the existing caution: it never disengages. No key or CAS line is new.

- **Divergence** (ALT, LVL holding its altitude, VS including `VS 0`): the rate away from the held
  altitude, or from the target's rate, over 300 fpm and grown by 100 fpm over the last 1 s, for
  0.7 s; or over 300 fpm and not closed by 50 fpm over the last 1 s, for 3 s. Not while the pitch has
  moved 0.3 deg or more against it over that second, and not before the rate away has first been
  under 300 fpm since the target was set.
- **LVL's arrest**: from 500 fpm or more at the press, 200 fpm less than the worst since, within 4 s
  of the bank coming under 30 deg, held so for 1 s. Held off while the pitch moves toward level
  (0.3 deg over 1 s) and the rate no longer grows 150 fpm a second, but not past 7 s; an arrest that
  grows back past the worst is judged again.

## On the model (ATTSIM1's fitted SR22)

APMEAS1's script re-run with the caution in, `ac23_17c_loss_after.md` (APMEAS1's own table before it
is `../apmeas1/ac23_17c_loss.md`). **In calm air** the caution comes at or a little before the "VSI
500" rows:

| Case, -10 deg law | Caution | Loss from it, AC delay, 0.25 g | "VSI 500" row | Before APMON1 |
|---|---|---|---|---|
| ALT hold, 145 KTAS (3 s) | 3.4 s, 16 ft below | 141 ft | 3.5 s, 147 ft | release at 10.6 s, 517 ft |
| VS -500, 145 KTAS (3 s) | 3.3 s | 177 ft | 3.3 s, 177 ft | `AP MISTRACK` at 12.2 s, 542 ft |
| VS -1,000, 145 KTAS (3 s) | 3.2 s | 197 ft | 3.2 s, 197 ft | 12.5 s, 483 ft |
| ALT at 95 KIAS (1 s) | 3.8 s | 51 ft | 4.0 s, 58 ft | release at 11.3 s, 402 ft |
| VS -500 at 95 KIAS (1 s) | 3.8 s | 75 ft | 4.0 s, 82 ft | 12.6 s, 419 ft |
| LVL from ATTX1's hand-over (1 s) | 4.0 s, 203 ft below the press | 368 ft | (refused as a cue) | release, 644 ft (bounds alone) |
| LVL, the law at -2.5 deg | none: the descent is arrested partway | - | | release at 20.6 s, 406 ft |

The tests for each of these cases fail on clean `dev` (31cedbb7): "not within 4 s: AP MISTRACK".

**Turbulence and the wrong laws, `sweep.md`** (`sweep.py`): 32 flights of 10 min in MIL-F-8785C's
second-order vertical gust (`test_divergence.Turbulent`, after AERO's review: the first-order form
first used under-priced the 1 s change by about 20%) through the model's lift. Four cells by sigma
and scale: 0.77 and 1.54 m/s over 152 m (low altitude, 0.1 x W20 at 15 and 30 kt), 1.5 and 3.0 m/s
over 533 m. By peak load (0.15 to 0.63 g at the 99th percentile) that is **light to low-moderate**,
not moderate. ALT and VS at 145 KTAS and 95 KIAS. At the shipped values: **no trip in 320 min**.
Without the pitch gate, 3 to 169 trips per 20 min cell, up to one every 7 s. 250 fpm with a 0.5 s
hold would say each calm-air wrong law 0.4 s sooner and trips 6 times. A pause in place of a reset
of the holds (at 0ae750ce, since removed) moved no time, calm or turbulent. A law within about 1 deg
of the pitch that trimmed the case is not caught, and need not be: it flies close to the target.

**A wrong law in turbulence** (`sweep.md`'s last table; `turbulence_loss.md`, Safety and
Compliance's probe). Out of ALT the -10 deg law was said at 2.0 to 11.8 s across six seeds a level
(medians 4.2 to 8.0 s). A gust can hold the airplane up against the law, and nothing diverges on
the sensors until it lets go; in the two late seeds traced the caution came within about a second of
the sink starting to grow. The loss from the caution is larger than calm air's: twice it passed
500 ft in 4 of 18 cruise seeds (to 584 ft) and 200 ft in 6 of 18 approach seeds (to 318 ft). In LVL
from ATTX1's hand-over (the tests' LVL probe, 24 seeds a level): 69 of 72 -10 deg laws said, 63 at
4.0 s and the rest by 10 s, three released by the system first; no healthy LVL of 72 said.

**Nuisance cases flown in the tests**, none raising it: sigma 3 m/s turbulence in ALT and in VS (300 s
each); sustained drafts of +/-5 and +/-8 m/s ramped over 1 s and 4 s and held 30 s, in ALT and VS at
both speeds (AERO); the max-speed protection handing back to VS -2,000 1,500 fpm short, at both
levels (AERO); healthy LVLs in sigma 3 m/s turbulence, 12 seeds; VS -500 to -1,500 to -300 to 0 to -800 at both speeds; captures from 1,000 fpm down and up; ALT
pressed at +1,500, -1,500 and -2,000 fpm; the throttle to full and to 0.3 in ALT; FGCSPD at idle in
ALT, giving up height and climbing back; LVL from ATTX1's hand-over, from it at 60 deg of bank,
from -3,000 fpm at 45 deg, from +2,000 and from -700 fpm; and at both inner-loop levels, a target
change, a capture and an ALT press on the plain stand-ins.

Idle power in ALT with no speed protection configured is not a nuisance case: the law reaches its
pitch limit and the airplane sinks away, and the caution comes 42 s in, 10 s before the release.

## On X-Plane

X-Plane 12, Cirrus SR22, one xplane-bench external-controller session per run with the autopilot
epic's any-time pass, 2026-12-28 in daytime. The kit is VSLIM1's (`../vslim1/`): `push.sh` puts this
tree on the Beelink, `gateway.sh` runs a private gateway beside the bench's with CAS on and
`inject.py`'s planted law, `glass.sh` a private pyEfis on Xvfb `:28`, `orchestrate.sh` submits,
holds the bench lock, releases and collects. `apmon1_flight.py` flies:

- **settle** 10 s on the yoke after the air start, then **AP** (ROL, VS at the rate: about -1,800 fpm).
- **alt**: ALT pressed in that descent, held 25 s.
- **slow** and **flaps**: in ALT the throttle from 0.62 to 0.30, then nudged to hold about 104 KIAS
  (it reached 0.90); flaps 50% for 30 s, up for 20 s.
- **power**: the throttle back to 0.62 for 20 s.
- **vs**: `VSSEL` -500 for 20 s, -1,500 for 20 s, -500 for 15 s, then ALT for 20 s.
- **wrong**: in ALT, the pitch law asking -10 deg (`inject.py`, while `WRONG` exists). The caution is
  waited for; 3 s later (AC 23-17C's delay in cruise) the law is put back and DISC pressed; the
  yoke pulls out to +2 deg.

| Run | Tree | Nuisance steps | Planted law | Lowest below the altitude |
|---|---|---|---|---|
| `m1/` | 53a941e5 | no `AP MISTRACK` (but see below) | **no caution in 8 s**, to -2,083 fpm | 235 ft, DISC at 8.4 s |
| `m2/` | 73ab30b6 | no `AP MISTRACK` from any row | **3.6 s**, 10 ft below, -897 fpm true: "ALT mistrack: diverging -504 fpm, check pitch" | 196 ft, DISC 3.9 s after the caution |
| `m3/` | c66f3dca | no `AP MISTRACK` from any row | **3.5 s**, 9 ft below, -851 fpm true: "ALT mistrack: diverging -499 fpm, check pitch" | 175 ft, DISC 3.4 s after the caution |

**m1 found a bug the model could not.** The row compared the rate away with the oldest sample in a
1 s window and judged only once that sample was a full second old. On the model's exact 0.1 s steps
it was; on the gateway's wall-clock cycle the oldest sample kept is always a little under, and the
row never judged. m1's nuisance steps prove nothing for that reason. The fix takes the newest sample
at least 1 s old (73ab30b6), with a test on a jittered cycle that fails on the old row; m1's own bus,
replayed through the fixed row at 5 Hz, says it at 3.6 s, 10 ft below, as m2 and m3 then did live.

In m2 and m3 the gateway's CAS raised the line (`CASTOP` 2) in the same 5 Hz bus sample as
`APMISTRK`. The losses there are a hand-flown pull-out to +2 deg on a P-D yoke loop, not the
constant-g pull-out of the model's count, and DISC came 3.4 to 3.9 s after the caution where the AC
counts 3 s; so they are not the AC 23-17C figure, and they are larger than the model's 141 ft.

## What it does not cover

- **Crediting the caution** (9.12): its own failure is not covered (no pre-engagement or continuous
  self-check, AC 23-17C para 3b(4)); the monitors still run in the guidance computer's gateway (9.6).
- **Turbulence on X-Plane** (Safety and Compliance C4). The 320 min are the model's gust through the
  model's law. The model's gust does not pitch the airplane; X-Plane's does. No X-Plane flight here
  was in turbulence.
- **The loss in turbulence** (C1): not under the limitation in every light and low-altitude moderate
  seed (above). The caution says the divergence when it happens; it cannot see a law a gust is
  hiding.
- **A law that sinks under 300 fpm**, or one that pitches the right way too weakly, is left to the
  hold row and the bounds. A -1 deg law out of ALT at 145 KTAS sank at under 200 fpm and was 149 ft
  below after 120 s, with no caution and no release.
- **LVL**: only a law that keeps the descent from reducing is caught, at 4 s in calm air; one an
  up-draft eases is caught only if the descent grows back past its worst, or is left to the release.
  LVL low is still not supported (9.12).
- **One CAS line for every response row**: a divergence while an earlier `AP MISTRACK` is up and
  acknowledged sounds nothing new.
- **A coded vertical path**: no mode flies one yet (section 12).
- The approach rows are the model at 95 KIAS and 8,000 ft with no flaps; X-Plane flew only ALT at
  cruise for the planted law. Flaps were flown in ALT on X-Plane as a nuisance case, at 104 KIAS.

## Regenerate

```sh
# the table with the caution in (about 10 s)
PYTHONPATH=.:src python3 doc/evidence/apmeas1/ac23_17c_loss.py doc/evidence/apmon1/ac23_17c_loss_after.md
# the sweep: record in parallel (a few minutes on a quiet host, 30 min loaded), then the table
for j in "turb:0.77:152:low-altitude light" "turb:1.5:533:light" "turb:1.54:152:low-altitude moderate" \
         "turb:3.0:533:moderate" wrong "wrongturb:1.5:533:light" \
         "wrongturb:1.54:152:low-altitude moderate" "wrongturb:3.0:533:moderate"; do
  PYTHONPATH=.:src python3 doc/evidence/apmon1/sweep.py record /tmp/apmon1 "$j" &
done; wait
PYTHONPATH=.:src python3 doc/evidence/apmon1/sweep.py table /tmp/apmon1 doc/evidence/apmon1/sweep.md
# the loss from the caution in turbulence (one process per level), then its table
for l in calm light low-altitude-moderate moderate; do
  PYTHONPATH=.:src python3 doc/evidence/apmon1/turbulence_loss.py $l > /tmp/apmon1/tl_$l.jsonl &
done; wait
PYTHONPATH=.:src python3 doc/evidence/apmon1/turbulence_loss.py --table /tmp/apmon1/tl_*.jsonl
# a flight, from the agent container (XPBENCH_TOKEN), the bench free:
KEY=<beelink key file> sh doc/evidence/apmon1/push.sh
KEY=<beelink key file> sh doc/evidence/apmon1/orchestrate.sh m4
```

Each run directory holds `truth.jsonl.gz` (X-Plane at 20 Hz, tagged with the step), `fix.jsonl.gz`
(the bus at 5 Hz), `steps.jsonl`, `flight.log`, `gateway.log`, `orch.log`, `session.json`,
`timeline.jsonl` and, for m2 and m3, `frames/` (the private pyEfis, with `flight.mp4`).
