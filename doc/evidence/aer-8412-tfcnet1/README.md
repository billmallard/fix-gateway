# AER-8412 (TFCNET1) evidence: internet traffic on the Beelink map

Brief: [doc/internet_traffic_spike.md](../../internet_traffic_spike.md).
Captured 2026-12-18 on the Beelink (simulator bench): fix-gateway `dev` @
`31a35c4f` and pyEfis `dev` @ `8e56feca`, as deployed. Nothing was staged.
STRATUX and DEMO were off, so no plugin wrote the TFC block.

Traffic data: adsb.fi open data, https://adsb.fi (personal, non-commercial
use; the block dumps below are adsb.fi data).

| File | What it is |
|---|---|
| `tfcnet1_map_t40_t70.png` | The map pane, 40 s (left) and 70 s (right) after the prototype started, 1:1 crops of the SIGUSR1 grabs |
| `tfcnet1_glass_t70.png` | The whole screen at 70 s |
| `block_t40.txt`, `block_t70.txt` | The TFC block read back over netfix at each frame: per slot TGT, CS, LAT, LON, ALT, GS, VS, TRK, TTYP, EXTR, AIR, NIC, NACP, CAT, ATYP, each `value;aobfs` |
| `proto_bench.log` | The prototype's poll log for that run |
| `tfcnet_proto.py` | The throwaway prototype: adsb.fi v3 client, readsb-to-TFC mapper, the stratux `TrafficWriter` driven over netfix |
| `measure_latency.py`, `analyse_latency.py` | The 12-minute latency measurement and its analysis |
| `latency_summary.txt` | The analysis output the brief quotes |

The raw capture (`run1.jsonl`, 12.7 MB) is not committed: it holds OpenSky
state vectors, and OpenSky's terms forbid redistribution.

## What to see

- Live targets round the parked ownship, each with its altitude relative to
  ownship in hundreds of feet, and a trend arrow above 500 fpm.
- Between the frames the targets move along their tracks, and their altitudes
  change: `+80` climbing to `+90`, `+276` descending to `+267`.
- Nothing labels the traffic as internet-sourced. That is the gap the brief's
  `TFCSRC` key and `TFC (NET)` chip fill.
- `block_t70.txt` slot 28 reads `old` (`01000`): its newest adsb.fi position
  was more than 6 s old, so the writer stopped re-reporting it.
- Slot 5 is on the ground: `ALT` and `VS` bad (`00100`), `AIR` false.
- `TFCCOUNT` reads 32: the 40 nm query filled the block, and the nearest-kept
  rule of the stratux writer chose the 32.

## What the capture did on the bench, and what was put back

- **Parked ownship stand-in.** The sim bench has no position outside its
  flying window. `--hold-ownship` wrote `LAT`/`LONG` (35.966, -83.265, the
  last position on the bench's bus) and `ALT` 1300 once a second. The compute
  stage then derived `PALT` from `ALT` and the pilot's `BARO`. The PFD showed
  1300 ft and ALT ALERT while it ran. All three keys went `old` when the
  prototype stopped.
- **pyEfis restarted** after each run, under the bench lock, to clear the
  `TFC FAIL` latch: the block had been live and then stopped. The restart put
  the map at its start-up 10 NM; before the session it was at 20 NM.
  `MAPRANGE` is not persisted, and pyEfis publishes it rather than following
  it.
- **The block was emptied** (`TFCkTGT` -1, `TFCCOUNT` 0) before the restart.
  Afterwards the glass showed `NO POS` and no traffic, as before.

## Reproduce

On the Beelink, as `pyefis`, in a scratch directory holding the three scripts.
The prototype needs `requests`, which the pyEfis venv lacks, so it runs on the
system Python with the bench checkout's `fixgw` on the path:

```sh
# latency (no bench lock needed: it writes nothing to the bus)
python3 measure_latency.py --lat 35.966 --lon -83.265 --nm 60 --minutes 12 --out run1.jsonl
python3 analyse_latency.py run1.jsonl > latency_summary.txt

# the map frames, under the bench lock
flock -w 300 /tmp/pyefis-bench.lock sh -c '
  PYTHONPATH=$HOME/src/fix-gateway/src python3 tfcnet_proto.py \
    --lat 35.966 --lon -83.265 --nm 40 --hold-ownship --minutes 2.5 \
    --log proto_bench.log &
  sleep 40
  kill -USR1 "$(pgrep -f -n "pyefis-venv/bin/python /home/pyefis/pyefis-venv/bin/pyefis")"
  sleep 3; cp /tmp/pyefis_screenshot.png usr1_t40.png
  sleep 30
  kill -USR1 "$(pgrep -f -n "pyefis-venv/bin/python /home/pyefis/pyefis-venv/bin/pyefis")"
  sleep 3; cp /tmp/pyefis_screenshot.png usr1_t70.png
  wait
  python3 -c "import socket,time; s=socket.create_connection((\"127.0.0.1\",3490),5); [s.sendall((\"TFC%dTGT;-1;0000\n\" % n).encode()) for n in range(1,33)]; s.sendall(b\"TFCCOUNT;0;0000\n\"); time.sleep(1)"
  systemctl --user restart pyefis.service'
```

The crops are `Image.crop((1248, 0, 1920, 1080))` of the two grabs, pasted
side by side with an 8 px gap (PIL). An `ffmpeg -f x11grab` frame taken with
each grab showed the same targets.

The prototype also runs against a private gateway (no bench). This is how it
was checked first:

```sh
cp -r src/fixgw/config /tmp/cfg
sed -i 's/    port: 3490/    port: 34981/' /tmp/cfg/connections/netfix.yaml
printf 'enabled:\n  FLIGHTPLAN: false\n  STATE_PERSIST: false\n  DEMO: false\n  XPLANE: false\n' > /tmp/cfg/preferences.yaml.custom
PYTHONPATH=src python3 fixGw.py --config-file /tmp/cfg/default.yaml &
PYTHONPATH=src python3 doc/evidence/aer-8412-tfcnet1/tfcnet_proto.py \
  --lat 35.966 --lon -83.265 --port 34981 --minutes 0.5 --hold-ownship
```
