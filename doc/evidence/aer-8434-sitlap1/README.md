# SITLAP1 evidence (AER-8434, fix-gateway#594)

The guidance computer (`fixgw.plugins.guidance`, `doc/plugins/guidance.md`) flies
ArduPlane SITL as its inner loop, commanded only the way the pilot's controls
command it: `APCMD` lines and the `HEADBUG`, `ALTSEL` and `VSSEL` settings over
netfix. No MAVLink command reaches the autopilot from the driver. A second MAVLink
link is the pilot's hands only: the throttle lever, the stick for the bank before
LVL, and FBWA (the hand-flown wing-leveler) while the autopilot is off.

## The kit

| File | What it is |
|---|---|
| `session.py` | One run: SITL, the AFC7 pty bridge (`tools/mavlink_sitl/bridge.py`, tlogs of both directions), a private gateway from this tree (mavlink as the inner loop, guidance, netfix), the EFIS's sensors from a writer that is not the inner loop, and the driver. Writes `session.log`, `gateway.log`, `keys.csv` (every key at 5 Hz), `fc.tlog`/`gcs.tlog`, `summary.json` |
| `sitlap1.parm` | `TECS_SPDWEIGHT 0`: ArduPlane holds height on pitch alone, the pilot on the throttle |
| `sr22_afc8b_tune.parm` | AFC8b's AUTOTUNE gains for the X-Plane SR22 |
| `orchestrate.sh`, `profile.yaml` | The X-Plane session from the container: external controller, AFC8b's air start; submit, hold, start the kit on the Beelink, release, follow, collect |
| `fake_xplane.py` | A stand-in X-Plane answering the gateway's RREFs, for a dry run on the Beelink |
| `render_fma.py` | The FMA strip (`ap_annunciator`) over the attitude indicator with cross-pointer FD bars, pyEfis's own widgets offscreen, seeded from one `keys.csv` row per frame, and a captioned sheet |
| `strips.py` | The strips: heading against the bug, altitude against ALT SEL with the captures, VS against the VS box, bank against the FD bars' bank; the FMA's modes across the top |

The sequence: engage (ROL, VS at the current rate synced to VSSEL); HDG through
two turns (+90, then -120); VS 500 to a preselect 500 ft up, with the capture;
ALT hold 30 s (60 s on X-Plane); DISC; the pilot banks past 25 deg in FBWA and
presses LVL; DISC.

## `sitl-reh8/`: SITL's own plane model (2026-12-20)

ArduPlane 4.7.2 official SITL (`arduplane`, firmware.ardupilot.org
`Plane/stable/SITL_x86_64_linux_gnu`, the AFC7/AFC8 binary), its own `plane`
model, stock `plane.parm` plus `sitlap1.parm`, the pilot's lever at 75%:

`sitl-reh8/fma/` are the FMA and FD frames (pyEfis `dev` 19f0319d):

```sh
QT_QPA_PLATFORM=offscreen FONTCONFIG_FILE=<DejaVu fonts.conf> PYTHONPATH=<pyEfis>/src \
  python3 doc/evidence/aer-8434-sitlap1/render_fma.py <pyEfis> reh8 reh8/fma 15 85 185 228
```

The run:

```sh
PYTHONPATH=<pymavlink 2.4.42> python3 doc/evidence/aer-8434-sitlap1/session.py . reh8 \
  --binary arduplane --params plane.parm,doc/evidence/aer-8434-sitlap1/sitlap1.parm \
  --model plane --throttle 75 --hold-s 30 --go-file reh8/GO      # GO touched beforehand
python3 doc/evidence/aer-8434-sitlap1/strips.py reh8 reh8/strips.png "<title>"
```

Every step passed (`summary.json`): APCAPS `AP,LVL,HDG,VS,ALT,DISC`; engaged ROL /
VS +400 with ALT armed; HDG to bugs 126 and 6, each reached
(within 3 deg, wings level) at 123 and 9 deg as the driver checked; captures at 2,000 and 2,500 ft with 0 ft overshoot; ALT hold worst 25 ft;
DISC `PILOT`; LVL taken at 69 deg of bank (the toy model rolls hard on a full
stick) and level held within 2 s; the pilot's alert cleared itself.

Seven rehearsals before it found and fixed, in order: the pilot's RC override
was ignored (a GCS id other than 255), the link's backlog gave the inner loop's
altitude datum a stale first reading (now: 2 s of agreeing readings), AP was
offered before that datum existed (now: no vertical target in `ILCAPS` until it
does), LVL's 0 fpm target followed a climb (now: fixed at the press), and a
mistrack was said on every wobble of its number (now: once per kind).

## `xplane-xp3/`: X-Plane 12's SR22 (2026-12-20, daylight, Bill present)

Session `98c2d4cb316d`: an external-controller session from AFC8b's air start
(8,000 ft near RZS), ArduPlane 4.7.2 SITL as the inner loop on the Beelink (the
patched binary, `--defaults plane.parm,sr22.parm`, then `sr22_afc8b_tune.parm` and
`sitlap1.parm` set over the pilot link), the pilot's throttle fixed at 70%, this
branch's gateway at `f8e339b2`. The driver commanded only through `APCMD`, `HEADBUG`,
`ALTSEL` and `VSSEL` over netfix.

```sh
KEY=<beelink key> OUTD=xp3 sh orchestrate.sh xp3
python3 strips.py xp3 xp3/strips.png "<title>"
python3 render_fma.py <pyEfis dev 19f0319d> xp3 xp3/fma 25 140 182 220 272
```

Every step passed (`summary.json`):

| Step | Result |
|---|---|
| APCAPS | `AP,LVL,HDG,VS,ALT,DISC` |
| AP | ROL / VS -200, synced to VSSEL from the descent at engage |
| HDG +90, then -120 | bugs 120 and 359; X-Plane's own heading at the end of each turn 119.2 and 359.2 (`truth.jsonl`), true track 130.8 and 10.8 with 11.6 deg east variation; bank 22 deg (the lesser of 25 and standard rate at about 130 KTAS) |
| VS +500 to ALT SEL 8,300 | 490-508 fpm; captured with a 9 ft overshoot |
| ALT hold, 60 s | worst 21 ft |
| DISC | `PILOT`; the alert cleared itself |
| LVL from a bank | the pilot's stick banked 24-27 deg in FBWA; LVL took it and was level within about 1 s, both axes |
| DISC | `PILOT` |

The gateway's ALT agrees with X-Plane's truth within 1.6 ft while engaged, and its
HEAD within 5 deg (sample timing in turns). IAS 122-140 kt engaged; no bench guard
tripped.

**One mode not flown: VS -200 at engage.** The airplane was descending at about 140
fpm when AP was pressed; D2 synced VS -200, and the airplane levelled instead
(`VS mistrack: +4 fpm, not -200` on APMSG, from 15 s). A pitch-only ArduPlane stops
a descent short: TECS's throttle demand is clipped at idle and its height demand
held (FGCCI's finding, AER-8561; THR0's to measure). The mistrack check caught it,
as built.

`fma/`: the FMA strip and the cross-pointer FD bars, pyEfis's own widgets, at five
moments: HDG / VS -200 in the turn; HDG / VS +500 with ALT armed; HDG / ALT CAP;
HDG / ALT 8300; LVL / LVL.

## `xplane-xp1-failed/`: the first two sessions (2026-12-20)

Session `298d89343f3d` failed in this kit. SITL panicked ("Failed to load defaults")
2 s after X-Plane connected, at the reload it makes then, with a four-file
`--defaults` list; the stand-in X-Plane never triggered that reload. The kit wrote
READY although its wait for AP had timed out, the sim was released with no
controller, and it flew unguided for 18 s (last truth sample 4,075 ft, 186 KIAS, 129
deg bank, -55 deg pitch) until cancelled. No autopilot request was ever taken. The
second session (`xp2_orch.log`), with the files merged into one, panicked the same
way, and the new gate cancelled it before release. The third session used AFC8b's
own `--defaults` pair and set the rest over the pilot link.
