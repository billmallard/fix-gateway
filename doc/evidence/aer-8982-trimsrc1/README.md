# AER-8982 (TRIMSRC1): X-Plane's trim on the bus, on live X-Plane

The item's bench check: run X-Plane's trim end to end, and see `TRIMP`,
`TRIMR` and `TRIMY` move end to end, the right way. This directory holds the
harness and its output.

## What runs

One process on the Beelink, beside the bench's own stack, not instead of it:

- `probe.py`: this branch's database and xplane plugin, with only the trim
  adapter (no GPS steering, so it never writes `override_gps`), on `udp_in`
  49034 and no netfix. The bench's fixgw, its config, its checkouts and pyEfis
  are not touched, and nothing restarts. Once the sim has flown 5 s with the
  keys fresh, it checks each axis, pitch first, in about 12 s:
  - **direction:** X-Plane's own trim commands
    (`sim/flight_controls/pitch_trim_up` and `_down`, `aileron_trim_right`
    and `_left`, `rudder_trim_right` and `_left`) for 3 s each way. Each must
    move the key at least 1 the way the command says, without reversing.
  - **range:** the trim dataref written to 1 and then -1 by DREF. The key must
    read 100 and -100.
  - the sim's starting ratio is written back.
  An axis stops early, with its trim put back, if pitch leaves +/-15 deg or
  VS +/-1500 fpm. Then the probe cancels its own subscriptions, so the sim
  goes silent for this gateway, and checks that the keys go old and come
  back.

  Why not stop to stop by command: X-Plane runs its trim slowly by UDP
  command (run 1: about 1.4 percent of travel a second), so a full run would
  take minutes per axis. A session may end 90 s after it starts, as run 1 did.

`session.sh` is the `sim_follow.py` start/stop hook. `profile.yaml` is the
sim-bench flight: V27 from 3 nm before HENER at 7,000 ft, en route only, so
the driver sends no autopilot command after it engages.
`fake_xplane.py` is a stand-in sim for dry runs only. It is not evidence of
X-Plane's behaviour. With `--no-cmnd` it ignores the commands.

## The runs

| Run | Session | UTC | Result |
|---|---|---|---|
| `run1/` | `43ab26553372` | 2026-12-26 05:01 | Cut short. The session errored after 95 s, `autopilot did not couple: servos=1.0 hmode=1.0`, which every profile session hit that night. What it showed: X-Plane answered from 05:02:38. `TRIMP` read 23.9 in cruise, the SR22's nose-up cruise trim. Under `aileron_trim_right`, `TRIMR` went from 0 to 11.54 in about 8 s, rising the whole time. At about 05:03:19 the sim went silent and all three keys read old within a second. Every step after that failed on a silent sim. |
| `run2/` | `b2682e3c9fa4` | 2026-12-27 05:00 | Failed, and not on the keys. The session errored after 118 s, `autopilot did not couple: servos=0.0 hmode=1.0`. When the trim keys went fresh at 05:01:27, X-Plane's autopilot was off, all three trims read 0, and the SR22 was already diving: pitch -8.4 deg, VS -1,000 fpm, getting steeper. The probe's upset guard (VS past 1,500 fpm) stopped each axis at once, and the trim was put back each time. Under `pitch_trim_up`, in the 1.4 s before the guard tripped, `TRIMP` went from 0 to 1.34, nose-up as commanded. The silence step failed: the plugin's own 5 s re-subscribe landed inside its window, so the replies never stopped. The probe now holds that re-subscribe off. At the session's end, at 05:02:08, all three keys read old. |
| `run3/` | `56a03c610730`, `fc0c68f4336c`, `b62fd79eac8b` | 2026-12-27 10:22-10:35 | **Passed**, in two halves, on external-controller sessions with `any_time`, which need no X-Plane autopilot to couple. **`hold/`** (`56a03c610730`, sim held): by DREF, each trim at 1 read 100 and at -1 read -100, on all three keys, and each was put back. In the silence step the keys read old 0.97 s after the replies stopped, then fresh again once they resumed. The trim commands did nothing while the sim was held. **`released/`** (`b62fd79eac8b`, sim released, nobody flying): 1.5 s of each command, every one the right way, none reversing. `pitch_trim_up` moved `TRIMP` from 0 to 1.22, then `pitch_trim_down` took it to -0.90. `aileron_trim_right` moved `TRIMR` from 0 to 2.21, and `_left` brought it back to 0.05. `rudder_trim_right` moved `TRIMY` from 0 to 1.94, and `_left` brought it back to 0.08. Each session ended on the bench's bank guard (61 deg) with nobody flying. `fc0c68f4336c` was spent: the probe's relative `--go` path was never found. |

Run 1 had the old probe: a 30 s wait, then each command run stop to stop.
In run 3, `hold/keys.csv` and `hold/steps.jsonl` end with the lines of a second
probe that found the first one's STOP file and exited at once. That is the
second header row and the last "keys old after the session" step.
Run 3's released half used `--direction-only --cmd-s 1.5 --go out/GO`. GO was
written at the release, because the released SR22 reaches the 60 deg bank guard
in well under a minute.

## Output

`out/keys.csv` holds the three keys with their old and fail flags, plus PITCH,
VS and IAS, at 10 Hz. `out/steps.jsonl` holds each step's pass or fail.
`out/probe.log` is the run's log.

## Reproduce

```sh
# on the QNAP: this tree and the kit onto the Beelink
B=bench-scratch/aer8982
ssh pyefis@10.110.10.241 "mkdir -p $B/fgw"
git archive <sha> src | ssh pyefis@10.110.10.241 "tar xf - -C $B/fgw"
echo <sha> | ssh pyefis@10.110.10.241 "cat > $B/fgw/HEAD_SHA"
scp doc/evidence/aer-8982-trimsrc1/{probe.py,session.sh,fake_xplane.py} pyefis@10.110.10.241:$B/

# dry run on the Beelink, loopback only
ssh pyefis@10.110.10.241 "cd $B && (~/pyefis-venv/bin/python fake_xplane.py --port 49187 &) && \
  ~/pyefis-venv/bin/python probe.py fgw dry --xp 127.0.0.1 --xp-port 49187 --udp-in 49188 --max-s 125"

# the flight: submit, then arm the follower on the Beelink
sim-session.sh submit doc/evidence/aer-8982-trimsrc1/profile.yaml AER-8982
ssh pyefis@10.110.10.241 "setsid nohup ~/sim_follow.py --sid <sid> --dir $B/follow \
  --on-start 'sh $B/session.sh start' --on-end 'sh $B/session.sh stop' > $B/follow.out 2>&1 &"
```
