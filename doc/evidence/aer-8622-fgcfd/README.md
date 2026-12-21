# FGCFD evidence (AER-8622, fix-gateway#622)

The flight director on alone, its bars from the guidance computer's own laws
(`doc/flight_guidance.md` section 5, `doc/plugins/guidance.md` "The flight
director"), flown by hand; then the autopilot engaging into the flight director's
modes, and the flight director staying on after the disconnect.

## The kit

SITLAP1's (`doc/evidence/aer-8434-sitlap1/`): the same private gateway (mavlink as
the inner loop, guidance, netfix), SITL, sensors from a writer that is not the
inner loop, and parameter files. What differs is the sequence and the pilot.

| File | What it is |
|---|---|
| `session.py` | One run. With the autopilot off, ArduPlane sits in FBWA, its hand-flown attitude mode, where the stick sets a bank and a pitch. The pilot is a thread that holds the stick where the bars are (`FDROLL`, `FDPITCH`, scaled by ArduPlane's own `ROLL_LIMIT_DEG`, `PTCH_LIM_MAX_DEG` and `PTCH_LIM_MIN_DEG`, read at start) at 10 Hz, only in FBWA, and lets go while `APENG` is true or the bars are not fresh. It reads nothing else, so the airplane follows a mode only if the bars lead it there. Which way the pitch channel moves the nose is read from the airplane (stick 1700 for 3 s), not assumed. The pilot's requests are `APCMD` lines and the `HEADBUG`, `ALTSEL`, `VSSEL` settings over netfix |
| `strips.py` | Five panels: bank against `FDROLL`, pitch against `FDPITCH`, heading against the bug, altitude against ALT SEL with the capture, VS against the VS box; the autopilot's engaged span shaded, the FMA's state across the top |
| `orchestrate.sh`, `profile.yaml` | The X-Plane session from the container, as SITLAP1's: AFC8b's air start, external controller, submit, hold, start the kit on the Beelink, release, follow, collect |

The sequence: FD on (`ROL`, `VS` at the current rate synced to `VSSEL`, `ALT`
armed); 10 s on the bars in ROL; HDG by hand through a right turn (+60) and a left
(-90); VS 400 by hand to a preselect 300 ft up, with the capture, and ALT held by
hand; `AP` pressed with the flight director in HDG / ALT, then a 30 deg bug change
flown coupled; `DISC`, the flight director still on in HDG / ALT, a 45 deg bug
change flown by hand again; FD off.

## `sitl-reh1/`: ArduPlane SITL's own plane model (2026-12-21)

ArduPlane 4.7.2 official SITL (the AFC7/AFC8 binary), its own `plane` model, stock
`plane.parm` plus SITLAP1's `sitlap1.parm`, the pilot's lever at 75%, this branch at
`05eab9bc` plus this kit:

```sh
touch reh1/GO
PYTHONPATH=<fix-gateway>/src:<pymavlink 2.4.42> python3 doc/evidence/aer-8622-fgcfd/session.py . reh1 \
  --binary arduplane --params plane.parm,doc/evidence/aer-8434-sitlap1/sitlap1.parm \
  --model plane --throttle 75 --hold-s 30 --instance 13 --netfix-port 3497 --go-file reh1/GO
python3 doc/evidence/aer-8622-fgcfd/strips.py reh1 reh1/strips.png "<title>"
```

Every step passed on the first run (`summary.json`):

| Step | Result |
|---|---|
| APCAPS | `AP,FD,LVL,HDG,VS,ALT,DISC` |
| FD on | `FDENG` true, `APENG` false; ROL / VS +400, `ALT` armed; `VSSEL` 400 |
| Bars against attitude, by hand (10 s each: ROL, HDG +60, HDG -90, after DISC) | bank within 0.6 deg worst, pitch within 0.6 deg worst; means 0.1-0.2 deg |
| HDG +60, then -90, by hand | bugs 97 and 7, reached (within 5 deg, wings level) at 94 and 9 deg, in 29 s and 43 s |
| VS 400 to ALT SEL 2,600, by hand | captured with a 0 ft overshoot; ALT 2600 |
| ALT hold by hand, 30 s | worst 37 ft |
| AP into the flight director's modes | engaged HDG / ALT, `APALTREF` 2600, the flight director's own |
| A 30 deg bug, coupled | 37, reached at 34 |
| DISC | `PILOT`; the flight director stayed on in HDG / ALT |
| A 45 deg bug by hand after DISC | 352, reached at 355 |
| FD off | `FDENG` false, no modes |
| The comparison (section 7.2's last row), while coupled | no mistrack |

The pilot here is FBWA tracking the stick, so the bars-against-attitude numbers show
that the bars are flyable and lead the airplane where the mode says. They are not a
measure of a human pilot's tracking.

![FGCFD rehearsal strips](sitl-reh1/strips.png)
