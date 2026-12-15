# WXSIM1 bench evidence: X-Plane 12's weather read from the LAN (AER-7253)

The evidence behind `doc/wxsim1_xplane_weather.md`. Three sim-bench sessions
were flown by the xplane-bench driver on 2026-12-04, all on the V27 profile
(HENER to DOYLE at 7,000 ft, SR22, X-Plane 12.4.4-r2). A probe on the Beelink
(10.110.10.241) read X-Plane at 10.110.10.167 over UDP on its own socket. It
restarted nothing, and the bench gateway's subscriptions were untouched.

| Prefix | Session | Probe steps (seconds after X-Plane's first reply) | Outcome |
|---|---|---|---|
| `s1_` | `8386a8f0d79e`, 05:00Z | 545: DREF region visibility 3 SM and one cloud layer, `update_immediately` 1 | complete (max_s) |
| `s2_` | `3c5f33993789`, 06:04Z | 120: `weather_preset` 6; 420: `weather_preset` 7 | error 30 s after the second step |
| `s3_` | `276251c8268d`, 06:14Z | 90: `rwx_time_source` 0, `change_mode` 7 | complete (max_s) |

## Files

- `wxprobe.py`: the probe used in sessions 2 and 3. `s1_wxprobe_v1.py` is session
  1's. Its RADR grid froze at a 200,000-cell cap after 182 s, so only its first
  minute (`s1_radr_points_60.json.gz`) is used.
- `datarefs.txt`: the 495 names subscribed, generated from Laminar's 12.4.4
  dataref list (the source is named in its header).
- `sN_profile.yaml`, `sN_session.sh`, `steps2.json`, `steps3.json`: what was
  submitted, and the hooks `sim_follow.py` (maos-workspace
  `processes/paperclip/scripts/`) ran around each flight.
- `sN_rref.jsonl.gz`: every dataref, one line per 5 s (`s` = seconds after the
  first reply, `v` = name to value, null before the first answer).
- `sN_radr.jsonl`: RADR statistics. Session 1's are cumulative and capped (see
  above); from session 2 on, each line covers one minute.
  `sN_radr_points_<s>.json.gz` holds whole minutes of points, each as
  `[lon, lat, base_m, tops_m, cloud_ratio, precip_ratio]`. `sN_radr_raw.txt`
  holds the first 40 packets in hex.
- `sN_writes.jsonl`: the probe's events and every DREF it sent.
- `sN_web.txt`: the web API probe from the Beelink.
- `sN_session.json`: the driver's record, with the sim PC's path prefix replaced
  by `<xplane-bench>`. `s2_truth.jsonl.gz` and `s3_truth.jsonl.gz` are the
  driver's 5 Hz truth logs, used to place the aircraft on the maps.
- `radr_ifr_preset.png`, `radr_real_weather.png`, `render_radr.py`: the maps in
  the brief, both on a 0-1 precipitation scale.
- `fakexp.py`: a fake X-Plane (RREF, RADR, DREF) for dry runs of the probe.

## Reproduce

The excerpt tables in the brief:

```sh
python3 - <<'PY'
import gzip, json
for f, s in (("s1_rref.jsonl.gz", 100), ("s2_rref.jsonl.gz", 160)):
    rows = [json.loads(l) for l in gzip.open(f, "rt")]
    r = min(rows, key=lambda r: abs(r["s"] - s))
    print(f, r["t"], {k: v for k, v in r["v"].items()
                      if k.startswith("sim/weather/region/") and "[" not in k})
PY
```

The maps:

```sh
python3 render_radr.py s2_radr_points_300.json.gz <(zcat s2_truth.jsonl.gz) 300 radr_ifr_preset.png "RADR, IFR Precision preset, session 2 at 300 s"
python3 render_radr.py s3_radr_points_240.json.gz <(zcat s3_truth.jsonl.gz) 240 radr_real_weather.png "RADR, X-Plane real weather, session 3 at 240 s"
```

A dry run of the probe, with no X-Plane:

```sh
python3 fakexp.py 40 & python3 wxprobe.py /tmp/out --xp 127.0.0.1 --port 49555 --max-s 30 --radr 5 --steps @steps3.json
```

A new session: submit an `sN_profile.yaml` with maos-workspace
`processes/paperclip/scripts/sim-session.sh submit`. Then arm `sim_follow.py` on
the Beelink with `--on-start 'sh session.sh start' --on-end 'sh session.sh stop'`,
as the hooks' header says.
