# AER-6955 (ADF1): the ADF wiring against a live X-Plane

Flown 2026-11-30, 07:32-07:49 UTC: sim-bench session `96b118bae7d7` (SR22,
X-Plane nav cycle 2611, outcome `timeout` at the profile's `max_s` 960, as
planned, about 13 nm past HGT). The bench copy of the branch was 64cf955; the
code has not changed since. The first submission, `54316ee2f968`, never flew:
the driver resolves route points from X-Plane's earth_fix.dat and earth_nav.dat,
not airports, and refused `KHGT`.

![bus vs X-Plane's ADF indicator](run/bearing.png)

Top: X-Plane's `adf1_relative_bearing_deg` (grey) and the bus `ADF1RB` (blue).
Middle: X-Plane's `adf1_bearing_deg_mag`, the bus `ADF1BRG`, and the NASR
bearing to HGT plus MAGVAR (red, dashed). Bottom: `ADF1RB`'s flag. Phases
left to right: probe, tune, adf, ant, off, adf2, detune, pass. Samples at 5 Hz.

## Results (`run/summary.txt`)

| Check | Result |
|---|---|
| Frequency units | `adf1_frequency_hz` reads **kHz** (210.0 at start): `frequency_scale: 1.0` is right |
| Tune through the bus | `ADF1FREQ = 209` on the bus: the sim read 209.0 within a second; 400 and back the same |
| `ADF1RB` against X-Plane's relative bearing | median 0.00 deg, max 0.20 deg over 4,511 valid rows. X-Plane's value is signed (-3.2); the bus wraps it (356.8) |
| ANT, OFF | `ADF1MODE` 1, 0; `ADF1RB`, `ADF1BRG` and `BRG2` all `fail` for every row. X-Plane parks its needle at 90 deg |
| No station (400 kHz) | `ADF1RB` `bad` for every row of the phase (`adf1_nav_id` empty). X-Plane parks its needle at 90 deg here too |
| Station heard | `bad` clears in the same 0.2 s sample in which the sim shows 209, under 1 s after the bus write |
| `BRG2` at `BRG2SRC = 4` | equal to `ADF1BRG` on every row, flags included |
| `ADF1BRG` against X-Plane's `adf1_bearing_deg_mag`, steady | median 0.11, max 0.32 deg (4,085 rows) |
| `ADF1BRG` against NASR geometry (HGT, 2613) + MAGVAR, steady | median 0.31, max 0.49 deg |
| Station passage | closest 0.06 nm; the relative bearing swings from 0 to 180 deg, the sim and the bus together |
| Sim gone | at the end every key goes old |

"Steady" leaves out 10 s after each retune or power-on, the first row (before
the harness had a heading) and the passage within 1 nm. Over all rows the bus
and `adf1_bearing_deg_mag` differ by up to 127 deg. That gap is X-Plane's own:
`ADF1BRG` equals X-Plane's `mag_psi` plus its `adf1_relative_bearing_deg` (p99
0.09 deg), and those two differ from `adf1_bearing_deg_mag` by the same 127 deg.
X-Plane's magnetic-bearing dataref lags for about 4 s after a retune or
power-on, and swings late through station passage. The relative bearing, which
is what the receiver plugin reads, does not.

The sim's ADF was put back by DREF after X-Plane had already quit, so those
restore packets went nowhere. Nothing persists: the driver starts X-Plane fresh
each session.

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
sh sim-session.sh fetch <sid> run/      # session.json
```

`run/capture.csv`'s `utc` column has a formatting slip from this run: second
54 plus 0.8 reads `540.8Z`. The first 19 characters are right, and that is all
`analyze.py` reads; `capture.py` is fixed for the next run.

Score it: `python3 analyze.py run/capture.csv run` (writes `summary.txt` and
`bearing.png`; matplotlib for the plot).

A dry run against a fake X-Plane (`--xp 127.0.0.1 --xp-port <port> --hold-scale 0.08`)
drives every phase; it proves the harness, not the sim.
