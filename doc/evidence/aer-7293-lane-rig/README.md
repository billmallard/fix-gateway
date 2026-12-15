# AER-7293 (LRIG0): two lanes, each on its own aircraft protocol, one misleading

CERT13a (`../aer-6243-two-lanes`) proved takeover, but both lanes read the same X-Plane
datarefs through the `xplane` plugin, so nothing could make one lane wrong while the other
was right. Here each lane's gateway runs the plugin it uses in the aircraft, fed by
`fixgw.tools.lanesim` from one truth, with faults on one lane:

| Protocol | Gateway plugin | What lanesim sends | Keys it reaches |
|---|---|---|---|
| MAVLink (ArduPilot) | `mavlink`, options `ahrs`, `airspeed`, `pressure`, `accel` | ATTITUDE, VFR_HUD, SCALED_PRESSURE, SCALED_IMU, GLOBAL_POSITION_INT; HEARTBEAT and SYS_STATUS at 1 Hz | ROLL, PITCH, YAW, ROT, IAS, TAS (= IAS, the plugin's choice), VS, ALT, ALAT, HEAD, AGL |
| ONSPEED sentence | `onspeed`, `attitude`, `airspeed`, `altitude` on | the 10 Hz sentence, through the plugin's copy of the firmware format | AOA, PITCH, ROLL, IAS, ALT |
| DroneCAN | `dronecan`, rig map `src/fixgw/tools/lanesim/dronecan_air_data.yaml` | IndicatedAirspeed, TrueAirspeed, StaticPressure, StaticTemperature, AngleOfAttack; NodeStatus at 1 Hz | IAS, TAS, AIRPRESS, OAT, AOA |

The bus between the lanes is the CERT13a pty hub; the recorder is CERT13a's, given the
scenario's keys. `bench/run_scenario.py` starts it all, runs one scenario and judges it
against the criteria in the scenario file, which is copied into the run directory before
anything starts.

## Scenarios

| File | Lane 1 (truth) | Lane 2 (faulted) | Fault |
|---|---|---|---|
| `scenarios/mavlink_roll_drift.yaml` | onspeed | mavlink | roll drifts 0.1 deg/s from 20 s, valid |
| `scenarios/onspeed_alt_lag.yaml` | mavlink | onspeed | pressure altitude 10 s late (CERT13h2), valid |
| `scenarios/dronecan_ias_bias_health.yaml` | onspeed | dronecan | IAS +8 kt from 20 to 50 s with health OK; NodeStatus ERROR from 60 to 75 s with sane values |

## Runs

- `synthetic/`: the three scenarios on the Beelink, 2026-12-04 16:06 to 16:12 UTC, branch
  commit `452a842`, truth from the synthetic `gentle` profile. All three pass. Each
  `<name>/summary.md` is the judge's verdict; each `<name>.png` is the run plotted (top: the
  judged key on both lanes and truth; bottom: lane 2 minus lane 1 against the scripted
  deviation; faults shaded; lane 2 samples flagged bad or old drawn hollow).
- `xplane/`: the same three scenario files, unchanged, with truth from X-Plane (read-only
  RREF on the Beelink's UDP 49073), 2026-12-05 05:17 to 05:23 UTC, sim bench session
  `29715695ca88` (profile `fp8-ksmx-rnav30-missed`, outcome `complete`), commit `9a5f164`,
  run by `bench/session.sh` under `sim_follow.py`. All three pass:

  | Scenario | Judge, X-Plane truth | What X-Plane was doing |
  |---|---|---|
  | `mavlink_roll_drift` | lane 2 - lane 1 +6.004 deg against +6.000; lane 1 within 0.084 deg of truth | wings level on course: roll -0.7 to +0.1 deg, so the roll tracking check is weak here (the synthetic run banks +-15 deg) |
  | `onspeed_alt_lag` | lane 2 tracks truth 10 s late within 4.3 ft; up to 104 ft from current altitude | descending 2,201 to 1,307 ft at about 600 ft/min: a steady 100 ft lag |
  | `dronecan_ias_bias_health` | +8.003 kt against +8; IAS bad for all 140 samples of 61-75 s, valid again by 78 s | IAS 89 to 101 kt |

  The synthetic and X-Plane runs used the same scenario files, so the same criteria.

A rehearsal in the agent sandbox, before the bench runs, failed `onspeed_alt_lag` on its
own criteria: lane 1's ALT was 6.5 ft from truth against a 5 ft tolerance. That was the
criterion, not the rig: ALT is indicated at the schema's BARO of 29.92 inHg, 1.2 ft from
ISA's 29.92126, and 0.3 s of path timing at the profile's 14 ft/s climb is 4 ft more. The
tolerance went to 10 ft, and a `departs` criterion was added (lane 2 must be more than 30 ft
from current altitude somewhere), so the scenario proves the lag is there, not only that it
is tolerated. The bench runs used the corrected file.

## What this does not prove

- **Real sensors.** Every byte on each lane's link comes from lanesim. It is the protocol
  each plugin reads, encoded by the same library or format the plugin decodes with
  (pymavlink, the plugin's copy of the ONSPEED `sprintf`, the dronecan library's
  transport), not by ArduPilot, OnSpeed or a DroneCAN node. Message rates, ordering, and
  what each unit does under its own failures are lanesim's guesses.
- **Real CAN.** The DroneCAN lane and the CAN-FIX bus are ptys in python-can's `serial`
  framing. No transceiver, bit timing, arbitration or bus error is involved.
- **Power.** Nothing here removes power from anything.
- **Pneumatics.** No pitot or static system: air data is numbers.
- **The X-Plane runs' truth is X-Plane's flight model**, read over RREF, not an aircraft.
- The comparator: nothing in the gateway notices a misleading lane today. These runs
  show the lanes disagreeing while both read valid, which is the case CERT13c has to catch.

## Reproduce

On the Beelink, as `pyefis`:

```sh
S=~/bench-scratch/aer7293; mkdir -p $S && cd $S
git clone -q --reference ~/src/fix-gateway https://github.com/billmallard/fix-gateway.git fgw
git -C fgw checkout <commit>
~/pyefis-venv/bin/python -m pip install -q --target $S/deps dronecan==1.0.27   # the bench venv lacks it
E=fgw/doc/evidence/aer-7293-lane-rig
PYTHONPATH=$S/deps ~/pyefis-venv/bin/python $E/bench/run_scenario.py \
    $E/scenarios/mavlink_roll_drift.yaml runs/synthetic/mavlink_roll_drift \
    --python ~/pyefis-venv/bin/python [--xp 10.110.10.167]
python3 $E/bench/plot_run.py runs/synthetic/mavlink_roll_drift ROLL roll mavlink_roll_drift.png
```

The committed runs carry `truth.csv.gz`; `gunzip -k` it before plotting one again.

The other two: `onspeed_alt_lag` plots `ALT palt`, `dronecan_ias_bias_health` plots
`IAS ias`. `bench/session.sh` is the start/stop hook `sim_follow.py` runs for the X-Plane
session. The gateway logs (`*.log`) are not committed (the repo ignores them). Each ends
with a few `CAN send failure: writing to closed port` lines for QVOTE: written while the
gateway stops, after canfix has closed its bus and before quorum stops voting. A run
watched live had none until the stop (sandbox rehearsal, 2026-12-04); it is the gateway's
shutdown order, not the lane rig.
