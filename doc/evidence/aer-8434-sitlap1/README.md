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
