#!/bin/sh
# Regenerates the evidence in this directory (WEB2, AER-7815).
# Runs the real gateway from a copy of the shipped config, with demo (on in
# the shipped config) as the data source and aircraft_page, fpl_exchange and
# data_recorder turned on in preferences.yaml.custom as a user would, all on
# loopback.  One change from the shipped config: the root logger's level is
# INFO, not WARNING, so the recent log has more than a handful of records.
# Each page is rendered in headless Chrome at a phone's width (390 CSS px,
# device scale 2).  Run from the repository root:
#   CHROME=/path/to/chrome-headless-shell sh doc/evidence/aer-7815-recordings-log/capture.sh
set -eu
HERE=doc/evidence/aer-7815-recordings-log
WORK=$(mktemp -d /tmp/aircraft-page-web2.XXXXXX)
cp -r src/fixgw/config "$WORK/config"
python3 - "$WORK/config" <<'PY'
import sys, yaml
cfg = sys.argv[1]
for name, port in (("aircraft_page", 18100), ("fpl_exchange", 18180), ("netfix", 13590)):
    path = "%s/connections/%s.yaml" % (cfg, name)
    c = yaml.safe_load(open(path))
    c[name]["port"] = port
    c[name]["host"] = "127.0.0.1"
    if name == "aircraft_page":
        c[name]["pack_status"] = cfg + "/no-pack-status.json"
    yaml.safe_dump(c, open(path, "w"))
d = open(cfg + "/default.yaml").read()
assert d.count("      level: WARNING\n") == 1
open(cfg + "/default.yaml", "w").write(d.replace("      level: WARNING\n", "      level: INFO\n"))
open(cfg + "/preferences.yaml.custom", "w").write(
    "enabled:\n  AIRCRAFT_PAGE: true\n  FPL_EXCHANGE: true\n  DATA_RECORDER: true\n")
PY
# An hourly file from before segments, so the listing shows both kinds.
mkdir -p "$WORK/fdr/2026/12/10"
printf '{"frequency":"500","starttime":"2026-12-10T09:00:00"}\n{}\n' > "$WORK/fdr/2026/12/10/2026-12-10.09.json"
env -u INVOCATION_ID PYTHONPATH=src python3 -c "
import sys, fixgw.server as s
sys.argv = ['fixGw.py', '--config-file', '$WORK/config/default.yaml']
s.run(s.main_setup())" > "$WORK/gateway.log" 2>&1 &
GW=$!
trap 'kill $GW 2>/dev/null; rm -rf "$WORK"' EXIT
P=http://127.0.0.1:18100
i=0; until curl -sf $P/api >/dev/null; do i=$((i+1)); [ $i -lt 60 ] || exit 1; sleep 1; done
i=0; until curl -s $P/api/status | grep -q '"State": "flying"'; do i=$((i+1)); [ $i -lt 180 ] || exit 1; sleep 1; done
# Past two of the recorder's 10 s flushes.
sleep 25
shot() {  # name height url
  "$CHROME" --headless --no-sandbox --hide-scrollbars --force-device-scale-factor=2 \
    --window-size=390,"$2" --screenshot="$HERE/$1.png" "$3" >/dev/null 2>&1
}
shot recordings 900 $P/recordings
shot log 2400 $P/log
shot log-filtered 900 "$P/log?level=INFO&logger=fixgw.data_recorder"
curl -s $P/api/recordings > "$HERE/api_recordings.json"
curl -s "$P/api/log?logger=fixgw.aircraft_page" > "$HERE/api_log_filtered.json"
curl -s "$P/log.txt" > "$HERE/recent.log"
# The download against the file on disk.  The open segment grows between
# the two reads, so it must be a prefix; the closed hourly file must match.
NAME=$(python3 -c "import json;print(json.load(open('$HERE/api_recordings.json'))['recording'])")
FILE=$(find "$WORK/fdr" -name "$NAME")
{
  curl -s -o "$WORK/dl.json" $P/recordings/$NAME
  python3 -c "
d = open('$WORK/dl.json', 'rb').read(); f = open('$FILE', 'rb').read()
print('open segment %s: downloaded %d bytes, on disk now %d, download is a prefix: %s' % ('$NAME', len(d), len(f), f.startswith(d)))"
  curl -s -o "$WORK/dl2.json" $P/recordings/2026-12-10.09.json
  cmp -s "$WORK/dl2.json" "$WORK/fdr/2026/12/10/2026-12-10.09.json" && echo "hourly file 2026-12-10.09.json: byte-identical (cmp)"
  for path in "/recordings/../config/default.yaml" "/recordings/%2e%2e%2fconfig%2fdefault.yaml" \
      "/recordings/$WORK/config/default.yaml" "/recordings/2026/12/10/2026-12-10.09.json"; do
    curl -s -o /dev/null -w "GET $path -> %{http_code}\n" --path-as-is "http://127.0.0.1:18100$path"
  done
  curl -s -o /dev/null -w "POST /recordings/$NAME -> %{http_code}\n" -X POST -d x $P/recordings/$NAME
} | sed "s#$WORK#<WORK>#g" > "$HERE/downloads.txt"
