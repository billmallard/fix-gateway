#!/bin/sh
# AER-8256 (NDNUP1) bench session on the Beelink. One phase per call, run
# under the bench lock:  flock -w 900 /tmp/pyefis-bench.lock sh session.sh <phase>
set -u
D=~/bench-scratch/aer8256; B=$D/bak; mkdir -p $B
F=~/makerplane/fixgw/config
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
press() { python3 - "$1" <<'PY'
import os, sys
fd = os.open("/dev/tessera", os.O_WRONLY | os.O_NOCTTY)
os.write(fd, ("AD_PRESS %s\n" % sys.argv[1]).encode()); os.close(fd)
PY
}
prov() {
  echo "$(date -u +%FT%TZ) $1"
  for r in ~/src/fix-gateway ~/src/pyEfis; do echo "  $r $(git -C $r rev-parse --abbrev-ref HEAD) $(git -C $r rev-parse --short HEAD)"; done
  echo "  fixgw $(systemctl show -p MainPID -p ActiveEnterTimestamp fixgw.service | tr '\n' ' ')"
  echo "  pyefis $(systemctl --user show -p MainPID -p ActiveEnterTimestamp pyefis.service | tr '\n' ' ')"
}
keys() { fix "@rMAPORIENT" "@rMAPNDMODE" | tr '\n' ' '; echo; }
step() {  # step <tessera key> <frame name>
  press $1; sleep 3; echo "press $1 -> $(keys)"; grab $2
}
case $1 in
setup)
  [ -e $B/fixgw-tessera.yaml ] || cp -p $F/connections/tessera.yaml $B/fixgw-tessera.yaml
  # MAP first on the rail, so AD_PRESS reaches the map page at fixgw start.
  sed -i -e 's#- file: tessera/page.yaml#- file: tessera/MAPSWAP#' -e 's#- file: tessera/map.yaml#- file: tessera/page.yaml#' -e 's#- file: tessera/MAPSWAP#- file: tessera/map.yaml#' $F/connections/tessera.yaml
  grep -n -- "- file:" $F/connections/tessera.yaml | head -3
  ;;
restart)
  sudo systemctl restart fixgw.service; sleep 6
  systemctl --user restart pyefis.service; sleep 35
  systemctl is-active fixgw.service; systemctl --user is-active pyefis.service
  ;;
cycle)
  prov start
  echo "initial $(keys)"
  # Track up first: ORIENT from N UP, the state Bill left (N UP over ARC).
  if fix "@rMAPORIENT" | grep -q ";1;"; then step 15 t0_trkup; else grab t0_trkup; fi
  # Hold ARC to begin each cycle.
  n=0; while ! fix "@rMAPNDMODE" | grep -q ";1;" && [ $n -lt 3 ]; do press 16; sleep 3; n=$((n+1)); done
  echo "track up, ARC held: $(keys)"; grab t1_arc
  step 16 t2_ctr; step 16 t3_off; step 16 t4_arc
  # ORIENT to N UP with ARC held: kept, drawn as the rose, key grey.
  step 15 n0_arc_held
  step 16 n1_ctr; step 16 n2_off; step 16 n3_ctr; step 16 n4_off
  # Back to the state found: TRK UP, ARC, then N UP over ARC.
  step 15 r0_trkup_off; step 16 r1_arc; step 15 r2_nup_arc
  prov end
  ;;
status) fix "@xstatus" | head -c 3000; echo ;;
restore)
  cp -p $B/fixgw-tessera.yaml $F/connections/tessera.yaml && cmp $B/fixgw-tessera.yaml $F/connections/tessera.yaml && echo rail restored
  ;;
*) echo "phase?"; exit 2 ;;
esac
