#!/bin/sh
# AER-8333 (MAGV1) bench check, run by sim_follow.py while our X-Plane session
# flies.  start: A = fixgw restarted on the bench's checkout (dev), B = the
# fix staged and fixgw restarted; MAGVAR/TRACKM read with their flags and one
# x11grab frame each.  stop: fix-gateway back to dev.
set -u
D=~/bench-scratch/aer8333
BR=aer-8333/bench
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
  echo "  fixgw $(systemctl show -p MainPID -p ActiveEnterTimestamp fixgw.service | tr '\n' ' ')"
  echo "  pyefis $(systemctl --user show -p MainPID -p ActiveEnterTimestamp pyefis.service | tr '\n' ' ')"
}
restart() {
  sudo systemctl restart fixgw.service; sleep 6
  systemctl --user restart pyefis.service; sleep 30
  echo "fixgw $(systemctl is-active fixgw.service) pyefis $(systemctl --user is-active pyefis.service)"
}
reads() {  # reads <label>
  echo "$(date -u +%FT%TZ) $1"
  echo "  netfix: $(fix @rMAGVAR @rTRACKM @rTRACK @rLAT | tr '\n' ' ')"
  for k in MAGVAR TRACKM; do echo "  fixgwc read $k: $(timeout 8 ~/pyefis-venv/bin/fixgwc -x read $k 2>&1 | tr '\n' ' ')"; done
  echo "  MAGVAR writers in the journal since the restart:"
  journalctl -u fixgw --since "$(systemctl show -p ActiveEnterTimestamp --value fixgw.service)" --no-pager \
    | grep -i "MAGVAR\|magvar:" | sed 's/^/    /'
}
phase() {  # phase <label>: restart, wait, read, grab, read again later
  restart; sleep 120
  prov "$1 +2 min"; reads "$1 +2 min"; grab "$1_2min"
  sleep 240
  reads "$1 +6 min"; grab "$1_6min"
}
case ${1:-} in
start)
  sleep 90
  prov start
  flock -w 900 /tmp/pyefis-bench.lock sh -c ". $D/session.sh fns; phase A_dev"
  sh $D/bench-deploy.sh --ref fix-gateway=$BR --owner AVIONICS --issue AER-8333; echo "bench-deploy --ref exit $?"
  flock -w 900 /tmp/pyefis-bench.lock sh -c ". $D/session.sh fns; phase B_fix"
  echo "$(date -u +%FT%TZ) start done"
  ;;
stop)
  sh $D/bench-deploy.sh --restore=fix-gateway --owner AVIONICS --issue AER-8333; echo "bench-deploy --restore exit $?"
  prov stop
  ;;
dry)  # no restarts: the reads and a frame on whatever is running now
  prov dry; reads dry; grab dry
  ;;
fns) ;;  # sourced for the functions only
esac
