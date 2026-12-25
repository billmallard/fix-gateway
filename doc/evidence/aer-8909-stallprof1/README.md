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
