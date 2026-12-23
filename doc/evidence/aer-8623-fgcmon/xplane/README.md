# FGCMON on the X-Plane bench (AER-8623, fix-gateway#621)

The guidance computer's monitors in the X-Plane SR22, with ArduPlane 4.7.2 SITL
as the inner loop (the AFC8b kit), and their CAS lines on the bench's own glass.
Two things are judged:

1. **No nuisance trips** (Bill's note on the D5 card, 2026-12-22): at least
   30 minutes of coupled flight in wind and turbulence over HDG, VS, ALT and
   NAV, with every monitor verdict and every AP line on CAS logged. A healthy
   run has none. A trip comes back to Bill on a card, never as a quiet retune.
2. **The CAS lines from planted faults** (the definition of done): AP
   MISCOMPARE, AP MISTRACK and AP LIMIT, each from a bias added to an EFIS key
   as X-Plane's value is written. ArduPlane reads X-Plane on its own port and
   never sees the plant.

## The kit

| File | What it is |
|---|---|
| `session.py` | SITLNAV1's session (`doc/evidence/aer-8624-sitlnav1/session.py`) plus: the CAS plugin with the shipped catalogue; netfix on 127.0.0.1:3490, the bench pyEfis's `FixPort`, so the glass draws this gateway while the bench gateway is stopped; the plant hook (`BIAS`, on `database.plugin_write`); the weather writes and their RREF read-back; the trip watcher; taps on the glass's CAS tab (`xdotool`) and frames (`ffmpeg x11grab`) |
| `orchestrate.sh`, `profile.yaml` | The session from the container (it holds `XPBENCH_TOKEN`): submit, wait for the hold, stop the bench gateway, start SITL and the private gateway on the Beelink, release, GO, follow, collect, start the bench gateway again |
| `fake_xplane.py`, `dry.sh` | The rehearsal on the Beelink against a stand-in X-Plane that does not fly (`--no-manoeuvres`: the soak only waits). It proves the plumbing, the plants and the glass, not the monitors in turbulence |
| `analyse.py` | The results table from a run directory |

The sequence and every limit are in `session.py`'s docstring. The air start is
6 nm before RZS at 10,000 ft. The lowest the sequence flies is 9,000 ft, above
every peak within reach (Mt Pinos is 8,831 ft). Wind is 270/15 and X-Plane's
region turbulence is 0.3 on all 13 layers, re-written every 60 s.

**The tree it flies.** NAV is SITLNAV1's (fix-gateway#651, a draft), not on
`dev`. To soak NAV, the session flies a tree made for it alone: this branch
merged with `aer-8624/sitlnav1` at `9b06e8ae`. The merge conflicted in
`guidance/computer.py`, in four places where both sides added fields beside
each other. The resolution keeps both, and puts `lat_arm` before the verdicts
in the published state tuple, because SITLNAV1 reads it at index 10. On that
tree, `tests/plugins/guidance` and `tests/plugins/cas` passed (191), and so did
the monitor sequence on the stand-in.

## Running it

```sh
# the session tree, on the Beelink
git archive <tree> | ssh pyefis@10.110.10.241 'mkdir -p ~/bench-scratch/AER-8623/fgw && tar -x -C ~/bench-scratch/AER-8623/fgw'
# the rehearsal, under the bench lock
ssh pyefis@10.110.10.241 'cd ~/bench-scratch/AER-8623 && RUN=dry2 flock -w 300 /tmp/pyefis-bench.lock sh fgw/doc/evidence/aer-8623-fgcmon/xplane/dry.sh'
# the session, from the container
OUTD=$PWD/xp1 KEY=<beelink key> sh orchestrate.sh xp1
python3 analyse.py xp1 > xp1/results.md
```

## The rehearsal (`dry2`, 2026-12-22 03:30Z)

Every step passed: the weather written and read back (region turbulence 0.30,
wind 7.72 m/s from 270), no trip in a 30 s wait, AP MISCOMPARE in 2.21 s,
AP MISTRACK in 5.23 s ("VS mistrack: climbing the wrong way"), AP LIMIT in
2.21 s with an AUTO disengage, the inner loop released and the heartbeat held
for 2 s, cleared by DISC, with the heartbeat running again. Each line was on
the glass's CAS tab. The first rehearsal found that VS refuses 0 fpm ("VS
refused: no vertical speed set"), so the mistrack plant now runs in a
-300 fpm descent and reads as climbing the wrong way.

## The sessions (2026-12-22, X-Plane 12 SR22, ArduPlane 4.7.2 SITL)

Both flew the session tree above. Wind 270/15 and turbulence 0.3 were read back
at the aircraft (`sim/weather/aircraft/turbulence` 0.30, wind 15.0 kt) for the
whole of each soak. Each `xpN/` holds `results.md` (from `analyse.py`), the
steps (`summary.json`), every verdict, APMSG and AP CAS change (`trips.jsonl`),
the weather read-back and load factor (`weather.jsonl`), the bus at 5 Hz
(`keys.csv.gz`), X-Plane's own truth (`truth.jsonl.gz`) and the logs.

### `xp3/` (session `7677985008c4`, 2026-12-23 00:25-00:59Z): the soak after the ruling

Flown on a new session tree: this branch at `9f9b8d7a` (the moving-target rule,
FGCFD merged in, its comparison raising AP MISTRACK) merged with SITLNAV1 at
`174dcdea`. The kit had the MAGVAR fix. Same profile, weather and sequence as
xp2.

| | |
|---|---|
| Soak | 30.2 min coupled (100% engaged); load factor spread within each second median 0.23 g, 90th percentile 0.35 g |
| Lateral | HDG 77% (every fill turn now on heading, through true headings past 180), NAV 23%: capture from 0.9 nm, turns at B, C and D (worst cross-track 0.91, 0.24, 0.20 nm), NAV lost past E |
| Vertical | ALT 86%, VS 14%: -500 at 45% and +500 at 90%, both captured |
| Miscompare margin | EFIS bank against the inner loop's own: median 0.25 deg, 99th percentile 2.13 deg |
| **Trips** | **none**: no verdict and no AP line on CAS in the soak. The capture that tripped in xp2 flew clean, and FGCFD's comparison said nothing |
| Plants | all pass: AP MISCOMPARE 2.21 s, AP MISTRACK 5.22 s, AP LIMIT 2.21 s with the AUTO disengage, the inner loop released and the heartbeat held |
| Glass | the bench's pyEfis drew this gateway throughout: the CAS tab empty at the soak's end, then each line (`frames/`) |

### `xp2/` (session `a1c244272025`, 05:39-06:13Z): the soak

| | |
|---|---|
| Soak | 30.2 min coupled (100% engaged); load factor spread within each second median 0.23 g, 90th percentile 0.36 g |
| Lateral | HDG 77%, NAV (GPS) 23%: capture from 1.0 nm, turns at B, C and D (worst cross-track 0.91, 0.27, 0.17 nm), NAV lost past E |
| Vertical | ALT 86%, VS 14%: -500 at the pilot's 45% to ALT SEL 1,000 ft down, captured; +500 at 90% back up, captured |
| Miscompare margin | EFIS bank against the inner loop's own: median 0.29 deg, 99th percentile 2.43 deg; never over 3 deg for more than 0.8 s (the rule: 5 deg for 2 s) |
| **Trips** | **one**: AP MISTRACK at NAV's capture, "GPS mistrack: 11 deg off", 4.4 s (05:52:42Z). NAV wound its intercept track from 101 deg back toward the 45 deg course at about 1 deg/s; the airplane followed in a steady 9 deg bank toward it, lagging 9 to 11 deg, and cross-track closed smoothly to 0 with no overshoot. The hold rule (10 deg off for 10 s) judged a moving target. A nuisance trip: on the card on AER-8623 |
| Plants | all pass: AP MISCOMPARE 2.21 s, AP MISTRACK 3.42 s, AP LIMIT 2.21 s with the AUTO disengage, the inner loop released and the heartbeat stopped; each on the bus's CAS list |
| Glass | **not shown**: the bench's pyEfis never reconnected to the private gateway in this run (GATEWAY LINK LOST from the first frame, `frames_contact.png`). Run xp1 is the glass evidence |
| Kit faults | "HDG fill" 1, 3 and 5 failed: the kit's MAGVAR came from the `YAW` key, clamped to +/-180, so past a true heading of 180 it ran to 30 deg and HDG flew the bug 30 deg off. The guidance computer flew its (wrong) target exactly and no monitor tripped. Fixed after the run: MAGVAR now comes from `psi` and `mag_psi` on the kit's own RREF socket |

### `xp1/` (session `d18ce974e32e`, 05:01-05:36Z): the glass

The bench's own pyEfis drew all three lines on its CAS tab (`frames/`):
AP MISCOMPARE (red, 2.21 s), AP MISTRACK (amber, 5.21 s) and AP LIMIT (red,
2.21 s, the AUTO disengage, the heartbeat held), with the planted 45 deg bank
on the attitude indicator. The CAS window cuts "AP MISCOMPARE  HANDS ON THE
CONTROLS" to "...CONTRO" at this width (`frames/miscompare.png`).

Its soak is not the evidence for nuisance trips; three script faults spoiled it:
an HDG press in HDG (toggling it to ROL, so NAV never captured), the VS press
re-syncing a +500 climb to +100, and a -500 descent asked at cruise power. That
descent was not flown: the SR22 sat at 135 to 139 kt against the kit's
`AIRSPEED_MAX` 72 m/s (140 kt) and TECS held height. AP MISTRACK was raised 25 s
after the request ("+174 fpm, not -500", then "target not echoed") and held
for the 6.6 minutes it was not flown, with the autopilot on: a true trip.
To reach the plants inside the session, NAV was finished by hand over netfix
(ALT, HDG, two direct-tos and NAV; `manual_presses.log`). The inner loop also
logged 22 "refused: no heartbeat" requests over the flight, each a single
resend; the 2 Hz stream carried on.
