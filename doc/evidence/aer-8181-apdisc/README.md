# AER-8181 (APDISC1): who disconnected the autopilot, on live X-Plane

The item's bench check has two parts. First, disconnect from the head and
watch the latch drop after about 5 s. Second, force an automatic disconnect
by failing the autopilot in X-Plane, and watch it hold until the switch's
stand-in is pressed. This directory holds the harness that runs that check,
and its output.

## What runs

Two processes run on the Beelink, beside the bench's own stack, not instead of
it:

- `gateway.py`: this branch's database and xplane plugin, with the autopilot
  adapter on and `disc_switch: BTN30` standing in for the stick's disconnect
  switch. It uses `udp_in` 49033 and a netfix server on `127.0.0.1:3491`. The
  bench's fixgw, its config, its checkouts and pyEfis are not touched, and
  nothing restarts.
- `drive.py`: the pilot. It logs `APENG`, `APDISC`, `APDISCSRC`, `APLAT`,
  `APVERT`, `APMSG` and `BTN30` at 10 Hz (`keys.csv`), and makes three
  disconnects, re-engaging with `APCMD AP` between them:
  - A: `APCMD DISC` while engaged.
  - B: BTN30 pressed while engaged.
  - C: X-Plane's autopilot computer failed (`sim/operation/failures/rel_otto`
    6). The alert is held for 20 s, then BTN30 is pressed once with the
    autopilot disengaged. The failure is then removed.

  Before any disconnect, `drive.py` turns off the xplane-bench plugin's servo
  guard (`xpbench/guard/watch_servos` 0). With the guard on, the first
  disconnect pauses the sim and ends the session (run 1). The driver arms the
  guard only once it sees the autopilot couple, so `drive.py` first waits to
  read the guard at 1. A 0 written before that is overwritten (run 2). The
  driver's own external-controller session kind turns the same guard off. The
  low-airspeed and ground guards stay on.

`session.sh` is the `sim_follow.py` start/stop hook. `profile.yaml` is the
sim-bench flight: V27 from 3 nm before HENER at 7,000 ft, en route only, so
the driver sends no autopilot command after it engages. `fake_xplane.py` is a
stand-in sim for dry runs only and is not evidence of X-Plane's behaviour. It
arms the servo guard 1.5 s after the engage, as the driver does. The
run 1 `drive.py` trips that guard as run 2 did, and the current one passes
13/13.

## The runs

| Run | Session | UTC | Result |
|---|---|---|---|
| `run1/` | `8b9dcf6d0965` | 2026-12-16 05:55 | A latched `PILOT`; the servo guard ended the session 2.4 s later |
| `run2/` | `52a33377c3d2` | 2026-12-16 10:24 | the same: the guard was cleared before the driver armed it |
| `run3/` | `d96e787e8ac8` | 2026-12-17 10:27 | all 13 steps passed; the session ran to `max_s` |

Run 3, from `run3/keys.csv` (SR22, fix-gateway at this branch):

| UTC | Event | `APENG` | `APDISC` | `APDISCSRC` |
|---|---|---|---|---|
| 10:28:38.9 | the driver engages X-Plane's autopilot | True | False | "" |
| 10:28:53.5 | A: head sends `APCMD DISC` | | | |
| 10:28:53.7 | X-Plane reports the servos off | False | True | PILOT |
| 10:28:58.7 | cleared itself, 5.0 s later, no request | False | False | "" |
| 10:29:00.8 | re-engaged with `APCMD AP` | True | False | "" |
| 10:29:05.9 | B: BTN30 pressed while engaged; servos off | False | True | PILOT |
| 10:29:11.0 | cleared itself, 5.1 s later, no request | False | False | "" |
| 10:29:13.1 | re-engaged with `APCMD AP` | True | False | "" |
| 10:29:18.2 | C: `rel_otto` 6; X-Plane drops the servos | False | True | AUTO |
| 10:29:38.3 | still latched 20 s later; BTN30 pressed | False | True | AUTO |
| 10:29:38.4 | cleared by that press | False | False | "" |
| 10:29:40.6 | failure removed, re-engaged | True | False | "" |

`steps.jsonl` has each step's pass or fail, with the time it took.
`session.json`, `timeline.jsonl` and `truth.jsonl` are the sim-bench
driver's record of the same flight.

## Reproduce

```sh
# on the QNAP: this tree, the hooks and the follower onto the Beelink
B=bench-scratch/aer8181
ssh pyefis@10.110.10.241 "mkdir -p $B/fgw"
git archive <sha> src | ssh pyefis@10.110.10.241 "tar xf - -C $B/fgw"
echo <sha> | ssh pyefis@10.110.10.241 "cat > $B/fgw/HEAD_SHA"
scp doc/evidence/aer-8181-apdisc/{gateway.py,drive.py,session.sh,fake_xplane.py} \
    <maos-workspace>/makerplane/processes/paperclip/scripts/sim_follow.py pyefis@10.110.10.241:$B/
sh sim-session.sh submit doc/evidence/aer-8181-apdisc/profile.yaml AER-8181   # -> <sid>
ssh pyefis@10.110.10.241 "cd $B && setsid nohup python3 sim_follow.py --sid <sid> --dir . \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop' > follow.out 2>&1 < /dev/null &"

# a dry run instead, against the stand-in sim on the bench's loopback
ssh pyefis@10.110.10.241 "cd $B && (~/pyefis-venv/bin/python fake_xplane.py --port 49100 &) && \
    XP=127.0.0.1 XP_PORT=49100 sh session.sh start"   # then: sh session.sh stop
```
