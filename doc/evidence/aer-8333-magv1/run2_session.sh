#!/bin/sh
# AER-8333 (MAGV1) run 2: the handover itself, with no restart.  fixgw is
# already running on dev (fix 8994647 included) when the session starts, so
# compute writes MAGVAR first and X-Plane takes it over, as on 2026-12-17.
# start: wait for that handover line in the RUNNING fixgw's journal, then read
# MAGVAR/TRACKM with flags and grab the glass at +30 s, +3 min and +8 min.
set -u
D=~/bench-scratch/aer8333/run2
mkdir -p $D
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
prov() {
  echo "$(date -u +%FT%TZ) $1"
  for r in ~/src/fix-gateway ~/src/pyEfis; do echo "  $r $(git -C $r rev-parse --abbrev-ref HEAD) $(git -C $r rev-parse --short HEAD)"; done
  git -C ~/src/fix-gateway merge-base --is-ancestor 8994647 HEAD && echo "  fix 8994647 in the checkout" || echo "  fix 8994647 NOT in the checkout"
  echo "  fixgw $(systemctl show -p MainPID -p ActiveEnterTimestamp fixgw.service | tr '\n' ' ')"
  echo "  pyefis $(systemctl --user show -p MainPID -p ActiveEnterTimestamp pyefis.service | tr '\n' ' ')"
}
reads() {
  echo "$(date -u +%FT%TZ) $1"
  echo "  netfix: $(fix @rMAGVAR @rTRACKM @rTRACK @rLAT | tr '\n' ' ')"
  for k in MAGVAR TRACKM; do echo "  fixgwc read $k: $(timeout 8 ~/pyefis-venv/bin/fixgwc -x read $k 2>&1 | tr '\n' ' ')"; done
}
case ${1:-} in
start)
  prov start
  PID=$(systemctl show -p MainPID --value fixgw.service)
  n=0
  until journalctl _PID=$PID --no-pager 2>/dev/null | grep -q "MAGVAR has a second writer: xplane now writes it, compute already did"; do
    n=$((n+5)); [ $n -gt 600 ] && { echo "$(date -u +%FT%TZ) no compute->xplane MAGVAR handover in 600 s"; break; }
    sleep 5
  done
  journalctl _PID=$PID --no-pager | grep -i "MAGVAR\|magvar:" | sed 's/^/  /'
  sleep 30; prov "+30 s"; reads "+30 s"; grab h30s
  sleep 150; reads "+3 min"; grab h3min
  sleep 300; reads "+8 min"; grab h8min
  echo "$(date -u +%FT%TZ) start done"
  ;;
stop) prov stop ;;
esac
