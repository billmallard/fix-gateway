# TFCNET6 run sheet: the aircraft-to-aggregator hop, on the Pi 5

Brief: [doc/internet_traffic_spike.md](../../internet_traffic_spike.md), section 3.
Item: fix-gateway#660. Field row: TFCNET6F.

**What it measures.** For 12 minutes the Pi 5 records two things on one clock:
every GDL90 datagram the FlightBox sends, and adsb.fi's traffic round the
bench, polled every 2 s. The analysis then matches the same ICAO addresses. It
finds where adsb.fi puts each aircraft at the moment the FlightBox heard it
there, and reports two figures. `hop` is how much later the aggregator stamps
that position. `behind` is how much later the gateway first holds it from the
internet. TFCNET1 measured only the part after the aggregator (1.15 s median).

**Time:** about 20 minutes, 12 of them unattended. Nothing on the glass changes.

## Before

1. The FlightBox is powered beside the Pi 5, with its antenna on and a GPS fix
   (its web page at http://10.110.10.169 shows traffic and a position).
   A window or an outside antenna helps: the run needs aircraft that both the
   FlightBox and adsb.fi hear, ideally a dozen or more in 12 minutes.
2. On the Pi, as `wpballard`, check the FlightBox is reachable and nothing
   holds UDP 4000:

   ```sh
   curl -s -m3 http://10.110.10.169/getStatus | head -c 200; echo
   ss -ulnp | grep ':4000 ' || echo "port 4000 free"
   timedatectl | grep synchronized          # must say yes
   ```

   **`STRATUX` stays off for the run.** The capture and fixgw's stratux plugin
   both need UDP 4000, and only one can have it; GDL1 captured the same way.
   On the Pi it is off already (`STRATUX: false` in
   `~/makerplane/fixgw/config/preferences.yaml`). If `ss` shows a holder, set
   it false and `systemctl --user restart fixgw.service` for the run.
3. Fetch the script without touching the bench checkout:

   ```sh
   mkdir -p ~/bench-scratch/tfcnet6 && cd ~/bench-scratch/tfcnet6
   git -C ~/fix-gateway fetch -q origin +refs/heads/dev:refs/remotes/origin/dev
   git -C ~/fix-gateway show origin/dev:doc/evidence/aer-8412-tfcnet1/measure_latency.py > measure_latency.py
   ```

## Run

The query is centred on the FlightBox's own GPS position, 60 nm round it:

```sh
cd ~/bench-scratch/tfcnet6
set -- $(curl -s -m3 http://10.110.10.169/getSituation |
    python3 -c 'import json,sys; s=json.load(sys.stdin); print(s["GPSLatitude"], s["GPSLongitude"])')
LAT=$1 LON=$2
echo "$LAT $LON"                          # not 0 0: the FlightBox has a fix
python3 measure_latency.py --lat "$LAT" --lon "$LON" --nm 60 --minutes 12 \
    --only adsbfi --gdl90-port 4000 --out tfcnet6_run1.jsonl
```

It prints nothing and returns after 12 minutes. If it stops at once with
`Address already in use`, step 2's port check was skipped. `--only adsbfi`
keeps OpenSky out: its terms forbid redistributing the file.

## After

1. Check the file holds both sides:
   `grep -c '"gdl90"' tfcnet6_run1.jsonl; grep -c '"adsbfi"' tfcnet6_run1.jsonl`
   (thousands of datagrams; about 360 polls).
2. Attach `tfcnet6_run1.jsonl` to the TFCNET6F field item. That moves the row,
   and AVIONICS gets a short issue to run the analysis and fill in the brief.
3. If you set `STRATUX` false for the run, set it back and restart fixgw.

## The analysis (AVIONICS, in a fix-gateway checkout)

```sh
python3 doc/evidence/aer-8412-tfcnet1/analyse_latency.py tfcnet6_run1.jsonl
```

The last section, `local receiver vs adsbfi`, carries `hop` and `behind`.
Read them with two caveats:

- A Stratux sends each target once a second, so a local stamp can trail the
  radio by up to one send period (`update` under `local receiver`). The true
  hop is longer than `hop` by that, half a second on average.
- Both stamps are wall-clock times on the Pi (timesyncd; root distance was
  35 ms on 2026-12-23), so the clock adds tens of milliseconds at most.

Only new, non-extrapolated ADS-B reports with an ICAO address, from aircraft
above 100 kt and within 0.2 nm of adsb.fi's track, are counted. The analysis
prints how many reports were left out and why.
