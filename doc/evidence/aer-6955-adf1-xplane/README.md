# AER-6955 (ADF1): the ADF wiring against a live X-Plane

Status: armed for sim-bench session (see the PR for its id); results go here
once it has flown.

## What runs

- `profile.yaml`: the driver flies PRB, KHGT, KKIC at 7,500 ft, starting 15 nm
  before KHGT. Hunter Liggett NDB (HGT, 209 kHz, NASR 2613) is about 2 nm
  south-east of KHGT, so the needle swings from ahead to the tail.
- `session.sh`: `sim_follow.py`'s start and stop hooks on the Beelink.
- `capture.py`: runs this branch's database, `xplane` plugin (ADF adapter on,
  `udp_in` 49031) and `compute` plugin in one process. The bench's own fixgw,
  config, checkout and pyEfis are not touched. It tunes the ADF **through the
  bus** (`ADF1FREQ = 209`), steps the sim's ADF through ON, ANT, OFF, ON and a
  detune to 400 kHz, then logs station passage. It writes `out/capture.csv` at
  5 Hz: X-Plane's own indicator datarefs (`adf1_relative_bearing_deg`,
  `adf1_bearing_deg_mag`, frequency, power, ident bytes), position, and the
  bus (`ADF1RB`, `ADF1BRG`, `ADF1FREQ`, `ADF1MODE`, `HEAD`, `BRG2` at
  `BRG2SRC = 4`) with flags. It also logs the great-circle bearing to HGT from
  the NASR position.

## Reproduce

```sh
# on the QNAP, in a fix-gateway checkout of this branch
B=bench-scratch/aer6955
tar czf - src | ssh pyefis@10.110.10.241 "mkdir -p $B/fgw && tar xzf - -C $B/fgw"
git rev-parse HEAD | ssh pyefis@10.110.10.241 "cat > $B/fgw/HEAD_SHA"
scp doc/evidence/aer-6955-adf1-xplane/{capture.py,session.sh} sim_follow.py pyefis@10.110.10.241:$B/
sh sim-session.sh submit doc/evidence/aer-6955-adf1-xplane/profile.yaml AER-6955   # -> <sid>
ssh pyefis@10.110.10.241 "cd $B && setsid nohup python3 sim_follow.py --sid <sid> --dir . \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop' > follow.out 2>&1 < /dev/null &"
```

A dry run against a fake X-Plane (`--xp 127.0.0.1 --xp-port <port> --hold-scale 0.08`)
drives every phase; it proves the harness, not the sim.
