# WXNET1 bench evidence: wx_online on both benches (AER-7252)

On each bench, under the bench lock, `run_bench.sh` ran a private fix-gateway
from this branch beside the bench's own gateway. It used the branch's shipped
config with only `NETFIX` (on port 3499) and `WX_ONLINE` enabled. The script
asked that gateway the three weather requests (`query.py`), then painted
pyEfis's real `MovingMap` (radar layer on) and `WeatherPage` offscreen
against it, through the real `pyefis.weather_client`. The pyEfis code is the
bench-independent `dev` (`4e77ebc6`) and the renderers are the WXD2/WXD4
evidence ones (`render_radar.py` reuses WXD4's `build` and `settle` at a
chosen position).

The bench's own gateway, pyEfis, checkouts and active config were not
touched or restarted. The script prints their SHAs and an md5 of the active
config tree before and after:

| Bench | fix-gateway | pyEfis | Active config md5 | Run (UTC) |
|---|---|---|---|---|
| Beelink 10.110.10.241 | `070d8be` dev, before and after | `a5459874` dev, before and after | `4a43f49375fe`, before and after | 2026-12-03 22:14:46-22:14:55 |
| Pi 5 10.110.10.199 | `142f57b0` dev, before and after | `3625d7d0` dev, before and after | `a8403a3578c5`, before and after | 2026-12-03 22:15:28-22:15:38 |

The private gateway answered with a full set of fetches about 4 s after it started
(`run.txt`). `wx_online from .../bench-scratch/aer7252/fgw/src/...` in each
`run.txt` shows the plugin was this branch's code, not an installed copy.

## What the gateway answered (`*/replies.json`, `*/run.txt`)

- `@xweather` for KMEM, KDFW, KORD and MEM: `"source":"internet"`,
  `"fisb":null`, `"internet":{"last_fetch":...,"fetching":true}`. The METAR and
  TAF are current, PIREPs are under MEM, and there are 5 area products
  (SIGMETs).
- `@xstations`: `"source":"internet"`. 3,096 stations on the Beelink and 3,101
  on the Pi a minute later, with flight categories.
- `@xnexrad;30,-100,40,-85`: `"source":"internet"`, 1,635 blocks, 1,519 of
  them with something the display draws. Both products are present, the
  highest level is 7, and every block was observed `2026-12-03T22:15:00Z`.

## Frames

| File | Shows |
|---|---|
| `*/radar_80nm.png` | the map at 80 NM track-up, 34.75N 91.6W, heading east: the convective line over Arkansas from the 22:15Z image, legend `RADAR 032215Z` |
| `*/radar_20nm.png` | the same at 20 NM: the regional 1.5' x 1' bins |
| `*/live_KMEM_800x480.png` | the weather page for KMEM. Beelink: the 21:54Z METAR (RA, lightning distant south). Pi, a minute later: the 22:12Z SPECI that replaced it |

The footer reads `FIS-B reception: not available`. That is today's pyEfis
wording for a reply whose `fisb` is `null`: it never shows `NO FIS-B`, but it
still names FIS-B. Naming the internet source there is WXNET2 (pyEfis#735).

These are offscreen paints of the real widgets on each bench's own Qt, fonts
and terrain, not grabs of the kiosk glass. Neither bench's active screens have
a radar map or the weather page, and the Pi has no screenshot path at all
(bench_deploy.md).

IEM stamped the image 22:15:00Z, and it was fetched at 22:14:47Z on the
Beelink. IEM's valid time is the nominal 5-minute mark, and it can lead the
clock by a minute or so. The 30-minute age counts from that stamp.

## Regenerate

```
# bundle: this branch's src/, pyEfis dev's src/ tools/ tests/mock_db
# tests/instruments/weather/data and the two render_evidence.py, plus the
# three files here, unpacked into ~/bench-scratch/aer7252 on the bench
flock -w 600 /tmp/pyefis-bench.lock sh run_bench.sh ~/bench-scratch/aer7252 \
    <fixgw venv python> <pyefis venv python> <fix-gateway checkout> \
    <pyEfis checkout> ~/makerplane/fixgw/config \
    /data/makerplane-data/terrain/tiles 34.75 -91.6
```

Beelink: both venvs are `~/pyefis-venv/bin/python`, checkouts `~/src/...`.
Pi 5: `~/fix-gateway/.venv/bin/python` and `~/pyEfis/.venv/bin/python`,
checkouts `~/fix-gateway` and `~/pyEfis`. The scratch directories were deleted
afterwards.
