# STALLPROF1 bench evidence (AER-8909, fix-gateway#693, PR #697)

The definition of done asks for this: on the Beelink, with its installed
aircraft profile and no `stall_vs_kias`, a coupled flight short of power
shows the minimum-speed message, with a screenshot.

The bench's profile is the configurator's `init_data/aircraft.ini`:
`IAS.Vs = 65`, `Vs0 = 60`, `Vne = 205`. The bench gateway serves those values
over netfix (`@rIAS.Vs;65.0`, checked 2026-12-25), and its
`connections/guidance.yaml` states no `stall_vs_kias`. The minimum is
1.3 x 65 = 84.5 KIAS wings level, so APMSG should read
"Min speed: holding 85 kt". The bench's low-airspeed guard is 78 KIAS, about
6 kt below that.

## The kit

| File | What it is |
|---|---|
| `drive.py` | The pilot's side, from `aer-8757-sitlbench1/drive.py`. Before GO it records the `IAS` aux as served and refuses to fly if `guidance.yaml` states a stall speed. Then: AP, HDG and ALT on the Tessera; ALT SEL 3,000 ft up, VS SEL `--vs` (700), VS on the Tessera; the throttle to `--short` (0.40). It waits for `APSPD` 1 and "Min speed: holding" on APMSG, grabs the kiosk, watches the hold for `--hold-s` (120 s), grabs again, then power back and ALT. Then an idle cut in ALT, which FHA AP-7's Cat cell also asks for: the hold, frame and watch again, power back, and AP (the disconnect) |
| `orchestrate.sh`, `profile.yaml` | The session, run from the agent container: `aer-8757-sitlbench1/orchestrate.sh` with this kit's paths and issue |

## Running it (sim window, 05:00-12:00 UTC)

1. The bench gateway on a tree with #697: after the merge, a plain
   `bench-deploy.sh --owner AVIONICS --issue AER-8909`; before it,
   `--ref aer-8909/stall-profile`. Read "heads now".
2. This tree at `~/bench-scratch/AER-8909/fgw` on the Beelink, the service on
   `ours` (`cat ~/sitlbench/mode`).
3. `KEY=<beelink key> sh orchestrate.sh sp1` in the background, with a timeout
   of at least 5,400 s. `DRIVE_ARGS="--short 0.35"` changes the throttle.

Results go in `sp1/` beside this file.

## Results, 2026-12-26 (Beelink, X-Plane 12 SR22, standing ArduPlane SITL)

Every run: the bench's installed profile (`IAS.Vs` 65, `Vs0` 60, `Vne` 205, read
over netfix before GO), no `stall_vs_kias` (checked in the served
`guidance.yaml`), and ILALT1's `sr22.parm` (fix-gateway#732) installed by
`session.sh` once the session held. The values were confirmed from the boot's
dataflash (`parmcheck.py`: AIRSPEED_MIN 40, AIRSPEED_STALL 33.4,
TECS_SINK_MAX 10), and the old file was put back after each run.

| Run | Gateway | Result |
|---|---|---|
| `sp1/` | dev `e7e97343` | Not a test of the protection. A hardware throttle axis on the X-Plane machine wrote 0.586 every frame; each of the driver's writes held for one truth sample. The SR22 held 124 kt in the climb and 140 kt at "idle" |
| `sp2/` | dev `e7e97343`, with `override_throttles` | The throttle took. At 0.25 the speed fell 121 to 78 KIAS in 30 s, and the bench's 78 KIAS guard ended it. `APSPD` was 3 throughout: the AOA cross-check, newly on because the profile gave it a stall speed, used `default.ini`'s AOA calibration and read 195 kt at cruise (defect, fixed in this branch) |
| `sp3/` | `aer-8909/aoa-cal-owner` `f9ac61ed` | Both cases held: VS climb, worst 83.9 KIAS; idle in ALT, worst 82.9 KIAS, 2,441 ft given up |
| `sp4/` | `aer-8909/aoa-cal-owner` `f9ac61ed` | Both cases held, with frames of the autopilot panel. **VS +700 at throttle 0.25:** "Min speed: holding 85 kt" at 91 KIAS, `APSPD` 1; held 84.6 KIAS for 2 min, worst 84.1. **Idle cut in ALT:** the same message at 94 KIAS; held 84.5, worst 83.2, 2,508 ft given up at about 1,180 fpm; ALT stayed the mode shown |

The minimum is 1.3 x 65 = 84.5 KIAS wings level. The worst readings are 0.4
and 1.3 kt under it, within the 2 kt the protection's integral allows at
entry (`speed.py`). The bench guard at 78 KIAS never tripped in sp3 or sp4.

Frames (sp4): `min_speed_holding_autopilot_tab.png` and
`idle_alt_min_speed_autopilot_tab.png` show the APMSG line on the autopilot
panel. `drive.py` clicks the kiosk's Autopilot tab (`xdotool`), grabs the
frame, then clicks back to Map. The other frames are the Map tab, where only
the master CAUTION shows.

Bench state after each run: fix-gateway back to dev (`--restore=fix-gateway`),
the other run's pyEfis claim (AER-8978) put back byte for byte,
`override_throttles` 0 sent, the old `sr22.parm` back.
