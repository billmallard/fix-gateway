#!/bin/sh
# Regenerates the screenshots in this directory (WEB1, AER-7732).
# Runs the real gateway from a copy of the shipped config, with demo (on in
# the shipped config) as the data source, aircraft_page and fpl_exchange
# turned on in preferences.yaml.custom as a user would, both on loopback,
# then renders each page in headless Chrome at a phone's width (390 CSS px,
# device scale 2).  Run from the repository root:
#   CHROME=/path/to/chrome-headless-shell sh doc/evidence/aer-7732-aircraft-page/capture.sh
set -eu
HERE=doc/evidence/aer-7732-aircraft-page
WORK=$(mktemp -d /tmp/aircraft-page.XXXXXX)
cp -r src/fixgw/config "$WORK/config"
python3 - "$WORK/config" "$HERE/sample_status.json" <<'PY'
import sys, yaml
cfg, pack = sys.argv[1], sys.argv[2]
for name, port in (("aircraft_page", 18000), ("fpl_exchange", 18080), ("netfix", 13490)):
    path = "%s/connections/%s.yaml" % (cfg, name)
    c = yaml.safe_load(open(path))
    c[name]["port"] = port
    c[name]["host"] = "127.0.0.1"
    if name == "aircraft_page":
        c[name]["pack_status"] = pack
    yaml.safe_dump(c, open(path, "w"))
open(cfg + "/preferences.yaml.custom", "w").write("enabled:\n  AIRCRAFT_PAGE: true\n  FPL_EXCHANGE: true\n")
PY
env -u INVOCATION_ID PYTHONPATH=src python3 -c "
import sys, fixgw.server as s
sys.argv = ['fixGw.py', '--config-file', '$WORK/config/default.yaml']
s.run(s.main_setup())" > "$WORK/gateway.log" 2>&1 &
GW=$!
trap 'kill $GW 2>/dev/null; rm -rf "$WORK"' EXIT
i=0; until curl -sf http://127.0.0.1:18000/api >/dev/null; do i=$((i+1)); [ $i -lt 60 ] || exit 1; sleep 1; done
# demo generates its flight first; wait until it flies, then a few passes.
i=0; until curl -s http://127.0.0.1:18000/api/status | grep -q '"State": "flying"'; do i=$((i+1)); [ $i -lt 180 ] || exit 1; sleep 1; done
sleep 10
shot() {  # name height url
  "$CHROME" --headless --no-sandbox --hide-scrollbars --force-device-scale-factor=2 \
    --window-size=390,"$2" --screenshot="$HERE/$1.png" "$3" >/dev/null 2>&1
}
shot status 2400 http://127.0.0.1:18000/
shot keys-alt 1200 "http://127.0.0.1:18000/keys?q=ALT"
shot keys-written 2400 http://127.0.0.1:18000/keys
shot fpl-exchange-link 900 http://127.0.0.1:18080/
curl -s http://127.0.0.1:18000/api/status > "$HERE/api_status.json"
curl -s "http://127.0.0.1:18000/api/keys?q=ALT" > "$HERE/api_keys_alt.json"
curl -s http://127.0.0.1:18000/api/packs > "$HERE/api_packs.json"
curl -s -o /dev/null -w "POST / -> %{http_code}\n" -X POST -d x http://127.0.0.1:18000/ > "$HERE/post.txt"
curl -s -o /dev/null -w "POST /api/keys -> %{http_code}\n" -X POST -d x http://127.0.0.1:18000/api/keys >> "$HERE/post.txt"
