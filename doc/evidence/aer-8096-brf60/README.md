# AER-8096 (BRF60): can X-Plane's autopilot in NAV fly guidance from outside the sim?

fix-gateway#477, the crossfill brief's open question 4 (`makerplane/briefs/xplane_fpl_sync.md`, 6.3 and 10).
Yes. X-Plane 12's SR22 autopilot was coupled in NAV with the HSI on GPS. It followed all four ways of writing guidance in from outside, and it stayed in NAV for each one.

![One column per override step: roll, heading and CDI against what was written](brf60_override_steps.png)

`brf60_override_steps.png` has one column per step. The shaded band is the time the override flag was set.
- **Top row:** the aircraft's roll (blue) against the flight director's bank command (orange).
- **Middle row:** the aircraft's magnetic heading against the course or heading that was written.
- **Bottom row:** the deflection X-Plane's HSI shows (blue) against `gps_hdef_dot` (orange). They are the same line: the HSI showed exactly what was written.

## Results

Session `81efd51bce43`, 2026-12-15 05:00Z, X-Plane 12 SR22 (G1000), XPNavData 2611, pilotless sim bench, V27 HENER-VTU at 7,000 ft, about 120 kt ground speed. The driver's outcome was `complete`. Every step started on the straight HENER-VTU leg, 10 to 15 nm from VTU.

| Step | Override flag | Written for 20 s | What the aircraft did | Verdict |
|---|---|---|---|---|
| `gps_dev` | `override_gps` | `gps_hdef_dot` +1.5 dots, course unchanged (134.1) | Rolled right within 1.8 s, peaked at 20 deg of bank, and turned from 131 to 163 deg: about a 30 deg intercept heading toward the needle, held | FOLLOWED |
| `gps_crs` | `override_gps` | `gps_course_degtm` 159.1 (leg + 25), CDI 0 | Turned from 124 to 157.6 deg and was still closing on 159.1 when released | FOLLOWED |
| `nav_steer` | `override_nav_heading` | `nav_steer_deg_mag` 147.5 (heading + 25) | Turned from 122.5 to 146.8 deg | FOLLOWED |
| `fd_roll` | `override_flightdir_roll` | `flight_director_roll` 12 deg for 8 s, then 0 for 4 s | Held 12 to 13 deg of bank, then rolled level | FOLLOWED |

Across all four steps:
- The autopilot stayed in NAV (`heading_mode` 2) with the servos on.
- `gpss_status` and `heading_is_gpss` read 0 for the whole flight. X-Plane's NAV mode here flies the CDI and course. It is not GPSS roll steering from the FMS.
- After each flag was cleared, the autopilot rolled back onto X-Plane's own path within 15 to 30 s.

**While `override_gps` was set, X-Plane's own GPS outputs stopped.** `gps_dme_distance_nm` and `gps_xtk` held their values to four decimal places for the whole 20 s. In `gps_dev`, for example, DME held at 15.0769 and XTK at -0.0420. When the flag cleared, both jumped to live values. The other two overrides left the GPS computing (XPB-030).

Not tested:
- whether X-Plane's FMS sequences while `override_gps` is set (every step was far from a fix);
- the overridden guidance through a turn;
- the GNS 430/530 aircraft;
- what X-Plane's G1000 PFD drew. Only the datarefs were read.

## Recommendation (to Bill)

A later item is worth it, and the first version should be the brief's own route. While `GPSSRC` is 0, the `xplane` plugin would set `override_gps` and write the engine's course and deviation (`FPLCRS`, `FPLCDI`) into `gps_course_degtm` and `gps_hdef_dot`. In the cockpit: fly V27 with the glass's GPS leading and NAV engaged. Today the airplane flies X-Plane's line, and the needle shows our engine's. Through a fly-by turn, the two differ by up to about 0.2 of full scale (brief 6.3). With the item, X-Plane's autopilot flies our needle, and X-Plane's own HSI shows the same needle as the glass.

Why this route first:
- It stays on the navigator's side of the line. A GPS outputs a course and a deviation, and the autopilot closes the loop, as a non-GPSS autopilot does on a real GPS.
- It needs no new FIX key: `FPLCRS` and `FPLCDI` exist.

What the item must carry:
1. **X-Plane goes blind while it steers (XPB-030).** `EXTCRS`, `EXTCDI` and X-Plane's DME and XTK freeze, so the X-Plane comparison (the XPB register, the FPLX5 alignment) can't run on a session that steers. FMS sequencing under the override is unknown, and the item's first bench step should settle it.
2. **A stuck override is the hazard.** The flag lives in X-Plane. If the gateway dies with it set, the autopilot flies the last needle until X-Plane restarts. The plugin must clear the flag when `FPLCDI` goes old and when it stops. Only an in-sim component (the crossfill plugin) can clear it after a crash.
3. **Turns.** A needle-following law flies a fly-by turn as a course step and an intercept, the way a non-GPSS autopilot does. That is untested here, and a bench strip through VTU should come before the item is called done.

**The alternative is roll steering:** `override_nav_heading` with a heading to fly. It also works, it leaves X-Plane's GPS computing, and it would fly our arcs the way GPSS does. But it needs a heading-to-fly or roll-steering key from the engine, which no engine publishes today. That is the flight guidance computer, which the autopilot brief keeps out of scope. I would leave it until that scope opens.

**Not recommended:** writing the flight director's roll. It works, but then we would be the autopilot's lateral loop (gains, bank limits) instead of its navigator.

## What ran

- **`profile.yaml`:** the sim-bench profile, BRF58's route. The driver only flies.
- **`session.sh`:** the bench hook. The sim-bench follower ran it on the Beelink when the session started and stopped. It starts `xpgs60.py` and nothing else. No gateway is started, and the bench's own fixgw and pyEfis are not touched.
- **`xpgs60.py`:** the probe. It keeps its own RREF subscription at 10 Hz (`session/truth.jsonl.gz`), independent of the driver and of every gateway. It waits for a steady coupled leg (roll under 4 deg, CDI under 0.5 dot, more than 3 nm from the active fix), then runs the steps. Each step sets its flag and rewrites the guidance at 10 Hz. Afterwards it clears every flag and waits for the autopilot to settle. Each step is judged in two parts:
  - **Did the write take?** The written dataref must read back at the written value. Without the override, the sim rewrites it every frame.
  - **Did the autopilot follow?** Roll and track must each move at least 5 deg toward the command, with NAV and the servos engaged.

  A step whose write does not take is reported DID_NOT_TAKE, not "not followed". Results are in `session/steps.jsonl`, one record per step, with a 2 Hz series.
- **`fake_xp.py`:** the stand-in X-Plane the hook was rehearsed against, on the Beelink, the day before. It honours two overrides and ignores one, so all three verdicts fired in the rehearsal (3 FOLLOWED, 1 DID_NOT_TAKE). The rehearsal also showed every flag cleared at exit and at stop.
- **`session/driver_timeline.jsonl`:** the driver's own timeline (coupling, sequences, outcome).
- **`session/xpgs60.log`:** the probe's log.

## Regenerate

The figure:

```sh
cd doc/evidence/aer-8096-brf60
python3 plot_brf60.py session/truth.jsonl.gz session/steps.jsonl brf60_override_steps.png
```

The flight. Submit `profile.yaml` to xplane-bench (`sim-session.sh submit profile.yaml <ISSUE>`). Copy this directory to the Beelink and arm the follower there:

```sh
python3 sim_follow.py --sid <id> --dir . --on-start 'sh session.sh start' --on-end 'sh session.sh stop'
```

`sim_follow.py` and `sim-session.sh` are in maos-workspace, `makerplane/processes/paperclip/scripts/`.

The rehearsal, with no sim:

```sh
python3 fake_xp.py 49100 &
python3 xpgs60.py <dir> --xp 127.0.0.1 --port 49100
```
