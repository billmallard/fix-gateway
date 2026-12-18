# AER-8339 (XPSTEER1): X-Plane's autopilot in NAV flies our engine's needle

fix-gateway#572. While `GPSSRC` is 0 the `xplane` plugin's `steer` adapter sets
`sim/operation/override/override_gps` and writes `FPLCRS` to `gps_course_degtm` and
`FPLCDI` x 2.5 to `gps_hdef_dot`, so X-Plane's autopilot in NAV on GPS flies the
glass's needle (XPB-029). This directory holds the bench kit that proves it on
X-Plane, and the session's output once it has flown.

## Result

Session `9de926cb6b47`, 2026-12-18 05:54-06:16 UTC, X-Plane 12 SR22 (G1000), KSBA RZS GVO V27 AVOLS KSMX at
7,000 ft, about 120 kt ground speed. The private gateway ran fix-gateway `60b8164`. All 9 of xs1.py's steps passed
(`session/steps.jsonl`). The driver ended the session with "flying away from EXERT for 60 s while coupled", 0.7 s
after the residual's clear (below).

![The whole session: course, CDI, our engine's cross-track, roll, and the flag with X-Plane's FMS entry](xs1_strips.png)

`xs1_strips.png`, top to bottom: X-Plane's GPS course (thick orange) under our engine's `FPLCRS` (black) and the
aircraft's magnetic track (blue); X-Plane's HSI deviation (orange) under `FPLCDI` x 2.5 (black); our engine's
`FPLXTK`; roll; `override_gps`, NAV mode and X-Plane's FMS entry. Dotted lines are our engine's sequences, dashed lines
the edit, the kill and the clear. Shaded: the flag off.

![Each turn: our engine's cross-track and the aircraft's roll, from 45 s before our engine's sequence](xs1_turns.png)

`xs1_turns.png`: one column per sequence of our engine, cross-track above and roll below, against seconds from the
sequence.

| Event | What X-Plane's autopilot did | Peak \|FPLXTK\| | Peak roll |
|---|---|---:|---:|
| DEANO (collinear) | stayed on the needle | 0.002 nm | 0.2 deg |
| HENER, V27's 61 deg fly-by turn | turned onto our needle in NAV, on track 6.5 s after our engine's sequence | 0.017 nm | 20.1 deg |
| XSTR1 inserted after VTU, in flight | our engine kept its active leg (VTU, slot 8); the crossfill said `XP HELD IN FLIGHT`, so X-Plane's plan was not edited | | |
| VTU, now a 35 deg turn onto XSTR1 | turned onto the new needle, on track 3.8 s after the sequence; X-Plane's own plan went straight on to EXERT | 0.028 nm | 20.1 deg |
| XSTR1, 62 deg turn back to EXERT | turned onto our needle, on track 6.3 s after the sequence | 0.026 nm | 19.7 deg |

For scale, the crossfill brief (6.3) measured the glass's needle and X-Plane's own path up to about 0.2 of full scale
apart through a fly-by turn. Here the aircraft stayed within 0.028 nm of our engine's path, arcs included. Through
the whole session X-Plane's HSI showed the needle the glass shows (the second strip; the two lines coincide).

**The residual.** 45 s into XSTR1-EXERT the private gateway was SIGKILLed. For the next 60 s `override_gps` stayed 1,
X-Plane's GPS held the last course (107.6) and deviation (-0.015 dot), and the autopilot flew that straight line at
track 118.7 true, wings level. Had the leg ended, it would have flown on past EXERT: nothing turns a frozen needle.
Then xs1.py wrote `override_gps` 0, as an in-sim heartbeat would (XPSTEER2), and the flag read 0 0.3 s later. X-Plane's
navigator took the needle back on the leg its FMS had sequenced to (VTU-EXERT), 3.4 nm left of the aircraft: full-scale
deflection, course 134.

**XPB-030's sequencing question** (`src/fixgw/sim/XPLANE_BEHAVIORS.md`): X-Plane's FMS kept sequencing with the flag
set. Its entry went 5, 6, 7, 8 on position, while `gps_dme_distance_nm` held 3.912 and the GPS ident held DEANO for
the whole 1,208 s. At the clear the distance jumped to 7.927, and the driver's "flying away" guard, which reads that
distance, ended the session on the jump. The 90 s planned after the clear were not recorded.

`session/` holds xs1.py's output (`strip.csv`, `steps.jsonl`, `events.log`, `bus.csv`, `xp.jsonl`, `plugin.jsonl`,
`session.log`) and the driver's (`session.json`, `timeline.jsonl`, `truth.jsonl`). The relay's raw log and the
gateway's log are not committed, because X-Plane's read-backs carry its licensed nav data (XPB-021).

The figures:

```sh
python3 kit/plot_xs1.py session "X-Plane 12 SR22, autopilot in NAV on GPS, steered by fix-gateway 60b8164: session 9de926cb6b47, V27, 2026-12-18" xs1
```

## The session (`kit/`)

`kit/xs1.yaml` is the sim-bench flight: KSBA RZS GVO V27 AVOLS KSMX in the SR22
G1000, from 4 nm before DEANO at 7,000 ft, ending after DOYLE. On the Beelink,
beside the bench's own gateway (not touched), `kit/session.sh` starts:

- **A private gateway** from this branch (`fgw/`, a `git archive` of the commit in
  `FGW_SHA`): netfix on 127.0.0.1:3496, the flight plan engine, and the `xplane`
  plugin with its crossfill, RREF rows (`kit/overrides/`) and the GPS steering,
  which has no setting. `udp_in` 49017.
- **`kit/xs1.py`**, the probe. It reuses FPLX5's probe (`xf5f.py`, with `nfx.py`
  and `nfxdb.py`, from `../aer-8026-fplx5-bench/follow/kit/`) for the relay to the
  in-sim plugin, the plan commit through pyEfis's FixBridge (the FPL page's writer)
  and the activation on X-Plane's leg with `GPSSRC` 0. Then it judges, live:
  - **steering**: the flag set, X-Plane's GPS holding `FPLCRS` and `FPLCDI` x 2.5,
    and `EXTCRS` old (XPB-030's echo masked);
  - **each turn** of our engine: NAV and the servos held, the magnetic track
    within 10 deg of the new `FPLCRS` within 90 s, the turn's peak `|FPLXTK|` and
    roll, and X-Plane's FMS destination index around it (XPB-030's sequencing
    question). HENER is V27's real fly-by turn, 61 deg;
  - **the edit**: on HENER-VTU a user waypoint, XSTR1, is inserted after VTU
    (7 nm down VTU-EXERT, 5 nm right of it) and committed as the FPL page commits
    one. VTU, collinear on V27, becomes a 35 deg turn onto the new needle, and
    XSTR1 a 62 deg turn back to EXERT. X-Plane's own plan is not edited;
  - **the kill**: 45 s into XSTR1-EXERT the private gateway is SIGKILLed. For 60 s
    the strip shows the residual, then the probe clears the flag itself, as an
    in-sim heartbeat would, and records X-Plane taking the needle back.

  `strip.csv` (5 Hz) logs X-Plane's position, roll, track, heading, variation,
  autopilot mode and servos, the flag, the GPS course and deviation, the HSI
  deviation, the FMS destination index, GPS distance and cross-track, beside our
  engine's `FPLCRS`, `FPLCDI`, `FPLXTK`, active leg and `EXTCRS` with its flags.
  Whatever happens, the probe and the stop hook write `override_gps` 0.
- **`kit/fake_xs1.py`**: the day-time stand-in (X-Plane, the in-sim plugin, the
  driver), FPLX5's `fake_xp5.py` plus the override: it applies DREF writes, freezes
  its GPS distance while the flag is set, and flies a NAV law on the written needle.
  Plumbing only: it says nothing about what X-Plane does.
- **`kit/plot_xs1.py`**: the strips from a run directory.

## Commands

```sh
# on the QNAP: this tree and the kit onto the Beelink
B=bench-scratch/aer8339
git archive <sha> src | ssh pyefis@10.110.10.241 "mkdir -p $B/fgw && tar xf - -C $B/fgw"
echo <sha> | ssh pyefis@10.110.10.241 "cat > $B/FGW_SHA"
tar cf - -C doc/evidence/aer-8339-xpsteer1/kit . | ssh pyefis@10.110.10.241 "tar xf - -C $B"
# plus xf5f.py, nfx.py, nfxdb.py and r1.fms from ../aer-8026-fplx5-bench/follow/kit/,
# and a pyEfis tree at $B/pyefis (src/pyefis) for FixBridge
sh sim-session.sh submit kit/xs1.yaml AER-8339       # prints the session id
# on the Beelink, in a run directory holding a copy of session.sh:
python3 sim_follow.py --sid <sid> --dir . --on-start 'sh session.sh start' \
    --on-end 'sh session.sh stop' --deadline <UTC>
sh sim-session.sh fetch <sid> <dir>
python3 kit/plot_xs1.py <dir> "<title>"
# by day, against the stand-in:
python3 fake_xs1.py --mode en --port 49851 --xp-port 49110 --speed 4 --start-dest 5 --start-before 4
XP=127.0.0.1 XPPORT=49110 XS1_ARGS="--plugin-port 49851" sh session.sh start
```
