#!/bin/sh
# WXNET1 bench run: a private fix-gateway from the branch, with only netfix
# (port 3499) and wx_online on, beside the bench's own gateway; the three
# weather requests asked of it; pyEfis's real map and weather page painted
# offscreen against it.  The live gateway, pyEfis, checkouts and config are
# not touched or restarted; their SHAs and config md5 are printed before and
# after.  Run under the bench lock:
#
#   flock -w 900 /tmp/pyefis-bench.lock sh run_bench.sh <scratch> <fixgw venv python> \
#       <pyefis venv python> <fixgw checkout> <pyefis checkout> <active fixgw config> \
#       <tiles> <lat> <lon>
set -u
S=$1 PY=$2 QPY=$3 LIVE_FGW=$4 LIVE_PYEFIS=$5 LIVE_CFG=$6 TILES=$7 LAT=$8 LON=$9
cd "$S" || exit 2
state() {
  echo "fix-gateway $(git -C "$LIVE_FGW" rev-parse --short HEAD) $(git -C "$LIVE_FGW" rev-parse --abbrev-ref HEAD)"
  echo "pyEfis $(git -C "$LIVE_PYEFIS" rev-parse --short HEAD) $(git -C "$LIVE_PYEFIS" rev-parse --abbrev-ref HEAD)"
  echo "active fixgw config md5 $(find "$LIVE_CFG" -type f -not -name '*.bak*' -print0 | sort -z | xargs -0 md5sum | md5sum | cut -c1-12)"
}
echo "== before $(date -u +%FT%TZ)"; state

# the branch's own shipped config, with only netfix and wx_online on
rm -rf cfg && cp -r fgw/src/fixgw/config cfg
sed -i "s/^\( *\)port: 3490$/\1port: 3499/" cfg/connections/netfix.yaml
grep -q 'port: 3499' cfg/connections/netfix.yaml || { echo "netfix port not set"; exit 3; }
"$PY" - <<'PYEOF'
import yaml
p = yaml.safe_load(open("cfg/preferences.yaml"))
custom = {"enabled": {k: (k in ("NETFIX", "WX_ONLINE")) for k in p["enabled"]}}
yaml.safe_dump(custom, open("cfg/preferences.yaml.custom", "w"))
PYEOF

PYTHONPATH="$S/fgw/src" setsid timeout 600 "$PY" -c "from fixgw.server import main; main()" \
  --config-file "$S/cfg/default.yaml" > fixgw.out 2>&1 < /dev/null &
GW=$!
echo "== private fixgw pid $GW, waiting for the first fetches"
i=0
while [ $i -lt 90 ]; do
  sleep 2; i=$((i + 2))
  if "$PY" - <<'PYEOF' 2>/dev/null
import json, socket, sys
s = socket.create_connection(("127.0.0.1", 3499), 5)
s.sendall(b"@xnexrad;30,-100,40,-85\n")
b = b""
while not b.endswith(b"\n"):
    c = s.recv(262144)
    if not c:
        break
    b += c
r = json.loads(b.decode().split(";", 2)[2])
sys.exit(0 if r["blocks"] and r["internet"]["fetching"] else 1)
PYEOF
  then echo "   ready after ${i}s"; break; fi
done
"$PY" -c "import sys; sys.path.insert(0,'$S/fgw/src'); import fixgw.plugins.wx_online as w; print('wx_online from', w.__file__)"

echo "== netfix replies"
"$PY" query.py 3499 replies.json "30,-100,40,-85" KMEM KDFW KORD MEM

echo "== pyEfis renders"
cd pyefis
QT_QPA_PLATFORM=offscreen PYTHONPATH=src "$QPY" ../render_radar.py ../radar_80nm.png 800x480 \
  127.0.0.1:3499 "$LAT" "$LON" 90 80 --tiles "$TILES"
QT_QPA_PLATFORM=offscreen PYTHONPATH=src "$QPY" ../render_radar.py ../radar_20nm.png 800x480 \
  127.0.0.1:3499 "$LAT" "$LON" 90 20 --tiles "$TILES"
QT_QPA_PLATFORM=offscreen PYTHONPATH=src "$QPY" docs/aer-6957-evidence/render_evidence.py .. 800x480 \
  --live 127.0.0.1:3499 KMEM
cd ..

echo "== private fixgw: wx_online lines"
grep -i "wx_online\|Traceback\|Error" fixgw.out | head -20
kill $GW 2>/dev/null; sleep 1; pkill -f "config-file $S/cfg/default.yaml" 2>/dev/null
sleep 1
pgrep -f "config-file $S/cfg/default.yaml" && echo "PRIVATE GATEWAY STILL RUNNING" || echo "private gateway stopped"
echo "== after $(date -u +%FT%TZ)"; state
