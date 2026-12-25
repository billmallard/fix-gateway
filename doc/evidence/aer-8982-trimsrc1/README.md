# AER-8982 (TRIMSRC1): X-Plane's trim on the bus, on live X-Plane

The item's bench check: run X-Plane's trim end to end, and see `TRIMP`,
`TRIMR` and `TRIMY` move end to end, the right way. This directory holds the
harness and its output.

## What runs

One process on the Beelink, beside the bench's own stack, not instead of it:

- `probe.py`: this branch's database and xplane plugin, with only the trim
  adapter (no GPS steering, so it never writes `override_gps`), on `udp_in`
  49034 and no netfix. The bench's fixgw, its config, its checkouts and pyEfis
  are not touched, and nothing restarts. Once the sim has flown 30 s with the
  keys fresh, it runs each axis with X-Plane's own trim commands
  (`sim/flight_controls/aileron_trim_right` and `_left`, `rudder_trim_right`
  and `_left`, `pitch_trim_up` and `_down`) at 10 Hz. Each runs to the stop on
  one side, then to the other, and the sim's starting ratio is then written
  back. Roll and yaw go first, pitch last. An axis stops early, with its trim
  put back, if pitch leaves +/-15 deg or VS +/-1500 fpm. If a command does not
  move the trim at all, the axis is ramped by DREF instead. Then the probe
  cancels its own subscriptions, so the sim goes silent for this gateway, and
  checks that the keys go old and come back.

`session.sh` is the `sim_follow.py` start/stop hook. `profile.yaml` is the
sim-bench flight: V27 from 3 nm before HENER at 7,000 ft, en route only, so
the driver sends no autopilot command after it engages.
`fake_xplane.py` is a stand-in sim for dry runs only. It is not evidence of
X-Plane's behaviour. With `--no-cmnd` it ignores the commands, to dry-run the
ramp.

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
