#!/bin/sh
# AER-8141 (MAPORIENT1) bench session on the Beelink. One phase per call,
# run under /tmp/pyefis-bench.lock:  sh s.sh <phase> [tag]
set -u
D=~/bench-scratch/aer8141; B=$D/bak; mkdir -p $B
F=~/makerplane/fixgw/config; P=~/makerplane/pyefis/config
CF=~/src/fix-gateway/src/fixgw/config
export DISPLAY=:0
fix() { python3 - "$@" <<'PY'
import socket, sys, time
s = socket.create_connection(("127.0.0.1", 3490), timeout=3)
for k in sys.argv[1:]:
    s.sendall(k.encode() + b"\n")
time.sleep(0.6)
print(s.recv(65536).decode(errors="replace").strip())
PY
}
grab() { ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0.0+0,0 -frames:v 1 $D/$1.png && echo "frame $D/$1.png"; }
status() { fix "@xstatus" | python3 -c "
import sys,json
t=sys.stdin.read(); j=json.loads(t[t.index(';')+1:]) if ';' in t else {}
def walk(o,p=''):
    if isinstance(o,dict):
        for k,v in o.items(): walk(v,p+'/'+k)
    else:
        if any(x in p for x in ('Page','page','Accept','accept','Connected','connected')): print(p,'=',o)
walk(j)" 2>&1 | head -12; }
press() { python3 - "$1" <<'PY'
import os, sys
fd = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
os.write(fd, ("AD_PRESS %s\n" % sys.argv[1]).encode()); os.close(fd)
PY
}
restart() {
  sudo systemctl restart fixgw.service; sleep 6
  systemctl --user restart pyefis.service; sleep 30
  systemctl is-active fixgw.service; systemctl --user is-active pyefis.service
}
case $1 in
setup)
  for f in $F/database/variables.yaml $F/tessera/map.yaml $F/connections/tessera.yaml; do
    [ -e $B/fixgw-$(basename $f) ] || cp -p $f $B/fixgw-$(basename $f); done
  for f in $P/databindings/default.yaml $P/screens/managed.yaml; do
    [ -e $B/pyefis-$(basename $f) ] || cp -p $f $B/pyefis-$(basename $f); done
  ls -la $B
  # The shipped copies replace the session's lines (they differ only in comments).
  cp $CF/database/variables.yaml $F/database/variables.yaml
  cp $CF/tessera/map.yaml $F/tessera/map.yaml
  cmp $CF/database/variables.yaml $F/database/variables.yaml && cmp $CF/tessera/map.yaml $F/tessera/map.yaml && echo "shipped copies in place"
  # Drop the session binding, so the stock one on TSBTN{id}66 is the one under test.
  python3 - $P/databindings/default.yaml <<'PY'
import sys, re
p = sys.argv[1]; s = open(p).read()
i = s.index("  # Session 2026-12-15 (bench): the Tessera map page ORIENT key")
j = s.index('    args: "MAPORIENT, 1, 2"\n', i) + len('    args: "MAPORIENT, 1, 2"\n')
open(p, "w").write(s[:i] + s[j:])
PY
  grep -c "TSBTN{id}66" $P/databindings/default.yaml
  # MAP first on the rail, so AD_PRESS reaches the map page at fixgw start.
  sed -i -e 's#- file: tessera/page.yaml#- file: tessera/MAPSWAP#' -e 's#- file: tessera/map.yaml#- file: tessera/page.yaml#' -e 's#- file: tessera/MAPSWAP#- file: tessera/map.yaml#' $F/connections/tessera.yaml
  grep -n -- "- file:" $F/connections/tessera.yaml | head -3
  ;;
restart) restart ;;
restore)
  for f in database/variables.yaml connections/tessera.yaml; do :; done
  cp -p $B/fixgw-tessera.yaml $F/connections/tessera.yaml && cmp $B/fixgw-tessera.yaml $F/connections/tessera.yaml && echo rail restored
  cp -p $B/pyefis-managed.yaml $P/screens/managed.yaml && cmp $B/pyefis-managed.yaml $P/screens/managed.yaml && echo managed restored
  ;;
ndoff)
  sed -i 's/^          nd_mode: expanded$/          nd_mode: "off"/' $P/screens/managed.yaml; grep -n 'nd_mode' $P/screens/managed.yaml ;;
state) fix "@rMAPORIENT" "@rMAPNDMODE" "@rTSBTN166"; status ;;
press) press 15; sleep 2; fix "@rMAPORIENT"; status ;;
grab) grab ${2:-frame} ;;
*) echo "phase?"; exit 2 ;;
esac
