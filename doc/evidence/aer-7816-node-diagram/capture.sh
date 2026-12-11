#!/bin/sh
# Regenerates the screenshots in this directory (WEB1b, AER-7816).
# Runs the real gateway from a copy of the shipped config with two engines
# of four cylinders and three tanks, canfix on python-can's virtual bus fed
# by three simulated CAN-FIX nodes (gateway.py), demo off, rpi_bmp085 on
# (it fails to load off a Pi, which shows a failed plugin) and the aircraft
# page on loopback.  Then renders the home page in headless Chrome at a
# phone's width (390 CSS px, device scale 2): first with no aircraft profile
# on the box, then with profile.json in place.  Needs python-can and
# python-canfix on PYTHONPATH.  Run from the repository root:
#   CHROME=/path/to/chrome-headless-shell sh doc/evidence/aer-7816-node-diagram/capture.sh
set -eu
HERE=doc/evidence/aer-7816-node-diagram
WORK=$(mktemp -d /tmp/node-diagram.XXXXXX)
cp -r src/fixgw/config "$WORK/config"
python3 - "$WORK" <<'PY'
import re, sys, yaml
work = sys.argv[1]
cfg = work + "/config"
v = open(cfg + "/database/variables.yaml").read()
for name, n in (("e", 2), ("c", 4), ("t", 3)):
    v = re.sub(r"^(  %s:) \d+" % name, r"\1 %d" % n, v, count=1, flags=re.M)
open(cfg + "/database/variables.yaml", "w").write(v)
for name, change in (("aircraft_page", {"port": 18000, "host": "127.0.0.1", "pack_status": work + "/none.json",
                                        "profile": work + "/aircraft_profile.json"}),
                     ("netfix", {"port": 13490, "host": "127.0.0.1"}),
                     ("canfix", {"interface": "virtual", "channel": "vcan0"})):
    path = "%s/connections/%s.yaml" % (cfg, name)
    c = yaml.safe_load(open(path))
    c[name].update(change)
    yaml.safe_dump(c, open(path, "w"))
open(cfg + "/preferences.yaml.custom", "w").write(
    "enabled:\n  AIRCRAFT_PAGE: true\n  CANFIX: true\n  DEMO: false\n  RPI_BMP085: true\n")
PY
env -u INVOCATION_ID PYTHONPATH="src:${PYTHONPATH:-}" python3 $HERE/gateway.py "$WORK/config" > "$WORK/gateway.log" 2>&1 &
GW=$!
trap 'kill $GW 2>/dev/null; rm -rf "$WORK"' EXIT
i=0; until curl -sf http://127.0.0.1:18000/api >/dev/null; do i=$((i+1)); [ $i -lt 60 ] || exit 1; sleep 1; done
# Until all three nodes have written.
i=0; until [ "$(curl -s http://127.0.0.1:18000/api/graph | grep -c '"kind": "canfix_node"')" = 3 ]; do
  i=$((i+1)); [ $i -lt 60 ] || exit 1; sleep 1; done
sleep 2
shot() {  # name height url
  "$CHROME" --headless --no-sandbox --hide-scrollbars --force-device-scale-factor=2 \
    --window-size=390,"$2" --screenshot="$HERE/$1.png" "$3" >/dev/null 2>&1
}
shot home-no-profile 720 http://127.0.0.1:18000/
curl -s http://127.0.0.1:18000/api/graph > "$HERE/api_graph_no_profile.json"
cp $HERE/profile.json "$WORK/aircraft_profile.json"
shot home-profile 720 http://127.0.0.1:18000/
curl -s http://127.0.0.1:18000/api/graph > "$HERE/api_graph_profile.json"
shot keys-node-0x40 400 "http://127.0.0.1:18000/keys?node=canfix%3A0x40"
shot keys-engine-1 640 "http://127.0.0.1:18000/keys?node=engine%3A1"
