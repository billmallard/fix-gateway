#!/bin/sh
# Regenerates the evidence in this directory (BRF55, AER-7863, fix-gateway#472).
# 1. The real gateway from a copy of the shipped config, with demo (on in the
#    shipped config) as the data source and aircraft_page and data_recorder
#    turned on in preferences.yaml.custom as a user would, on loopback, for
#    about a minute of flying.  The flight's G3X CSV is downloaded from the
#    page, and /recordings is rendered in headless Chrome at a phone's width.
# 2. A 24-minute SYN1 flight (demo9 climb-out profile, nav keys only)
#    converted with the command line.
# 3. Both CSVs read by g3xtools (G3XTOOLS=<a checkout>, see README.md).
# Run from the repository root:
#   CHROME=/path/to/chrome-headless-shell G3XTOOLS=/path/to/g3xtools \
#     sh doc/evidence/aer-7863-g3x-csv/capture.sh
set -eu
HERE=doc/evidence/aer-7863-g3x-csv
WORK=$(mktemp -d /tmp/g3x-csv.XXXXXX)
cp -r src/fixgw/config "$WORK/config"
python3 - "$WORK/config" <<'PY'
import sys, yaml
cfg = sys.argv[1]
for name, port in (("aircraft_page", 18101), ("fpl_exchange", 18181), ("netfix", 13591)):
    path = "%s/connections/%s.yaml" % (cfg, name)
    c = yaml.safe_load(open(path))
    c[name]["port"] = port
    c[name]["host"] = "127.0.0.1"
    if name == "aircraft_page":
        c[name]["pack_status"] = cfg + "/no-pack-status.json"
        c[name]["aircraft_ident"] = "N123MP"
    yaml.safe_dump(c, open(path, "w"))
open(cfg + "/preferences.yaml.custom", "w").write(
    "enabled:\n  AIRCRAFT_PAGE: true\n  DATA_RECORDER: true\n")
PY
env -u INVOCATION_ID PYTHONPATH=src python3 -c "
import sys, fixgw.server as s
sys.argv = ['fixGw.py', '--config-file', '$WORK/config/default.yaml']
s.run(s.main_setup())" > "$WORK/gateway.log" 2>&1 &
GW=$!
trap 'kill $GW 2>/dev/null || true; rm -rf "$WORK"' EXIT
P=http://127.0.0.1:18101
i=0; until curl -sf $P/api >/dev/null; do i=$((i+1)); [ $i -lt 60 ] || exit 1; sleep 1; done
# About a minute, past several of the recorder's 10 s flushes.
sleep 100
"$CHROME" --headless --no-sandbox --hide-scrollbars --force-device-scale-factor=2 \
  --window-size=390,700 --screenshot="$HERE/recordings.png" $P/recordings >/dev/null 2>&1
curl -s $P/api/recordings > "$HERE/api_recordings.json"
CSV=$(python3 -c "import json;print([f for f in json.load(open('$HERE/api_recordings.json'))['files'] if f['g3x']][0]['g3x']['name'])")
curl -s -D "$WORK/headers.txt" -o "$HERE/demo_flight.csv" $P/flights/$CSV
grep -i -E "^(HTTP|Content-Type|Content-Disposition)" "$WORK/headers.txt" | tr -d '\r' > "$HERE/demo_flight_headers.txt"
kill $GW; wait $GW 2>/dev/null || true
# 2. SYN1
PYTHONPATH=src python3 -m fixgw.sim generate src/fixgw/sim/profiles/demo9-ksmx-rw30-climb-out-gvo.yaml \
  -o "$WORK/syn.json" --frequency-ms 200
mkdir -p "$WORK/syn/2026/12/11"
sed '1s/2026-01-01T00:00:00/2026-12-11T14:00:00/' "$WORK/syn.json" > "$WORK/syn/2026/12/11/2026-12-11.14-00-00.000.json"
PYTHONPATH=src python3 -m fixgw.plugins.data_recorder.g3x "$WORK/syn/2026/12/11/2026-12-11.14-00-00.000.json" \
  --ident N123MP --utc-offset=-08:00 -o "$HERE/syn1_demo9_flight.csv"
# 3. What filled, what stayed blank, and what g3xtools makes of each
python3 "$HERE/check.py" "$G3XTOOLS" "$HERE/demo_flight.csv" "$HERE/syn1_demo9_flight.csv" > "$HERE/check.txt"
