# WXNET3 on the Beelink: radar retries over 2 h 20 min (#808, #823)

The definition-of-done run for the `wx_online` retry and connect-error fix
(fix-gateway #823, merged as 5e9c471a).

## How it was run

When the run started (2026-12-28 16:02Z) the bench stage was held by another
review and an X-Plane session was flying. Staging the branch would have been
refused, and a fixgw restart would have cut the flight. So the branch's plugin
ran as its own process on the Beelink, beside the bench gateway, with the
shipped `connections/wx_online.yaml` settings and the bench's network:

```sh
git archive --format=tar e64dd026 src | ssh pyefis@10.110.10.241 \
  'D=~/bench-scratch/aer-9262; mkdir -p $D/tree && tar -x -C $D/tree'
scp run_plugin.py pyefis@10.110.10.241:bench-scratch/aer-9262/
# on the Beelink
cd ~/bench-scratch/aer-9262
PYTHONPATH=$PWD/tree/src setsid nohup ~/pyefis-venv/bin/python3 \
  run_plugin.py 8400 $PWD/run.log </dev/null >out.txt 2>&1 &
```

`run_plugin.py` logs the plugin's warnings as the gateway journal would show
them (first line: the module path, which proves the branch was the one
imported), and the radar status line every 5 minutes. The bench gateway's
own journal over the same window is `bench_journal_radar.txt`. It ran
`dev` from before the fix until its 17:27:22Z restart, and the merged fix after
that.

`map_pane.png` is an x11grab of the live glass at 18:36:36Z, cropped to the map
pane. The bench was then on fix-gateway 3b38952f (contains 5e9c471a) and pyEfis
`dev`. `legend_x3.png` is its legend, enlarged 3x nearest-neighbour:

```sh
ssh pyefis@10.110.10.241 'DISPLAY=:0 ffmpeg -nostdin -y -f x11grab -draw_mouse 0 \
  -video_size 1920x1080 -i :0 -frames:v 1 ~/bench-scratch/aer-9262/glass.png'
python3 -c "from PIL import Image; im=Image.open('glass.png'); \
  im.crop((1256,0,1920,1080)).save('map_pane.png'); c=im.crop((1610,945,1910,1035)); \
  c.resize((c.width*3,c.height*3),Image.NEAREST).save('legend_x3.png')"
```

## Results

### The branch's plugin, 16:04:46Z to 18:24:52Z (`run_plugin_log.txt`)

- 48 radar fetches: 27 tries on the normal schedule and 21 retries.
- **13 radar fetches failed on the first try**, every one an IPv4 connect
  timeout, logged as `timed out (tried 129.186.90.1: timed out;
  2610:130:108:480::81ba:5a01: [Errno 101] Network is unreachable)`.
- **11 recovered on a retry**, 19 to 120 s after the failure (1 to 3 failed
  tries). One (18:04:24) failed all three retries and recovered on the next
  scheduled try, 292 s later. The last (18:24:51) was still open when the run
  ended.
- **The longest gap between successful radar fetches was 601 s** (the 18:04
  outage). The next longest was 427 s; the rest were 326 to 366 s. The display
  counts reception as lost after 660 s, so no gap raised the banner.
- The text feeds (METAR, TAF, PIREP, advisories) had no failures.

| Failed | Recovered | After | Failed tries | Gap since last success |
|---|---|---|---|---|
| 16:20:01 | 16:20:25 | 24 s | 1 | 327 s |
| 16:30:27 | 16:31:24 | 57 s | 2 | 366 s |
| 16:41:33 | 16:41:52 | 19 s | 1 | 326 s |
| 16:51:59 | 16:52:57 | 58 s | 2 | 366 s |
| 17:03:06 | 17:03:28 | 22 s | 1 | 326 s |
| 17:08:32 | 17:10:32 | 120 s | 3 | 427 s |
| 17:30:40 | 17:31:37 | 57 s | 2 | 366 s |
| 17:41:46 | 17:42:08 | 22 s | 1 | 326 s |
| 17:47:12 | 17:48:09 | 57 s | 2 | 366 s |
| 17:58:18 | 17:59:15 | 57 s | 2 | 366 s |
| 18:04:24 | 18:09:16 | 292 s (scheduled try) | 4 | 601 s |
| 18:14:25 | 18:14:46 | 21 s | 1 | 326 s |
| 18:24:51 | open at the end of the run | | | |

### The bench gateway over the same window (`bench_journal_radar.txt`)

- **Before the fix (16:00 to 17:27Z, 19 starts, from agent deploys):** 8 radar
  failures. Seven were logged as `[Errno 101] Network is unreachable` and one as
  `HTTP 404`. None was retried: each one held until the next 300 s cycle or the
  next restart. Six were the first fetch after a restart, which shows "no fetch
  since the gateway started" for at least 5 minutes.
- **With the fix (17:27 to 18:30Z, 5 starts):** 5 radar failures, all logged
  as an IPv4 timeout, all recovered on a retry. Two were the first fetch after
  a restart (18:02:34, 18:18:19), and each recovered about 60 s later
  (`fetching after 2 failed tries since the start`), not after 300 s. The
  longest gap was 366 s.

### Map legend

![The map legend on the Beelink at 18:36Z, enlarged 3x: RADAR (NET) 281835Z, no banner](legend_x3.png)

`map_pane.png` is the whole map pane: no NO NET WX banner. `TFC FAIL` is the
internet traffic source, which this change does not touch.

## What this shows, and what it does not

- The retry turns a failed radar fetch from a lost 5-minute cycle into a 20 to
  60 s delay in 11 of 12 resolved outages, and the log now names the timeout.
- The radar host ignored the first connection in about half of all scheduled
  cycles here (13 of 27). That is more often than the 16-hour count in #808
  (50 failures), but the bench gateway also fetched from the same address over
  the same window, so some failures could come from that doubled rate. Nothing
  here tells which.
- The ladder (15, 30, 60 s) ends 105 s into a cycle plus the timeouts. One
  outage outlasted it, and its 601 s gap came within 59 s of the 660 s banner
  threshold.
