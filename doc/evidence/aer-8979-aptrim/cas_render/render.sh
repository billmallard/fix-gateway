#!/bin/sh
# APTRIM1 (AER-8979): the CAS page with AP TRIM up, off the live bench.
# A PRIVATE fixgw from this branch (CAS and netfix only, netfix 3597) and a
# PRIVATE pyEfis (dev, the bench's own panel config) on Xvfb :25. APTRIM is
# written over netfix as the guidance computer writes it; the CAS plugin
# raises its line from it, and pyEfis draws it. The CAS tab is clicked with
# xdotool. Nothing touches the live fixgw, pyefis.service, display :0, their
# config trees or the bench lock.
#   sh render.sh     (in the directory holding fgw.tar, pr.tar, REV-*)
set -u
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
N=25; P=3597
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/render.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
stop() {
    for p in pyefis xvfb fixgw; do
        alive "$D/$p.pid" && { kill -TERM "$(cat "$D/$p.pid")"; sleep 2; alive "$D/$p.pid" && kill -KILL "$(cat "$D/$p.pid")"; }
        rm -f "$D/$p.pid"
    done
    say "stopped; display :$N $([ -e /tmp/.X11-unix/X$N ] && echo STILL UP || echo gone)"
}
trap stop EXIT
[ -e /tmp/.X11-unix/X$N ] && { say "REFUSED: display :$N exists"; exit 1; }
cd "$D"
rm -rf fgw pr fcfg pcfg; mkdir fgw pr
tar -xf fgw.tar -C fgw; tar -xf pr.tar -C pr
cp -r fgw/src/fixgw/config fcfg
cat > fcfg/preferences.yaml.custom <<'Y'
# APTRIM1 CAS render: a private fixgw, CAS and netfix only.
enabled:
  DEMO: false
  XPLANE: false
  STATE_PERSIST: false
  COMPUTE: false
  FLIGHTPLAN: false
  NETFIX: true
  CAS: true
Y
sed -i "s/3490/$P/" fcfg/connections/netfix.yaml
cp -r ~/makerplane/pyefis/config pcfg
sed -i "s/FixPort: 3490/FixPort: $P/" pcfg/main/default.yaml
setsid sh -c "echo \$\$ > '$D/fixgw.pid'; exec env PYTHONPATH='$D/fgw/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg/default.yaml'" > "$D/fixgw.log" 2>&1 < /dev/null &
setsid Xvfb :$N -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb.log" 2>&1 < /dev/null &
echo $! > "$D/xvfb.pid"
sleep 8
alive "$D/fixgw.pid" || { say "fixgw did not start"; tail -5 "$D/fixgw.log"; exit 1; }
setsid sh -c "echo \$\$ > '$D/pyefis.pid'; cd '$D/pr'; exec env QT_QPA_PLATFORM=xcb DISPLAY=:$N PYTHONPATH='$D/pr/src' '$PY' pyEfis.py --config-file '$D/pcfg/default.yaml'" > "$D/pyefis.log" 2>&1 < /dev/null &
sleep 35
alive "$D/pyefis.pid" || { say "pyefis exited"; tail -5 "$D/pyefis.log"; exit 1; }
nfx() { "$PY" -c "import socket,sys; s=socket.create_connection(('127.0.0.1', $P), 5); f=s.makefile('rwb'); f.write((sys.argv[1]+'\n').encode()); f.flush(); print(f.readline().decode().strip())" "$1"; }
grab() { DISPLAY=:$N ffmpeg -loglevel error -y -f x11grab -i :$N -frames:v 1 "$D/$1.png"; say "frame $1"; }
# CAS TEST is up at every start: acknowledge it, as the pilot does.
nfx "@wCASACK;$(nfx '@rCASSEQ' | cut -d';' -f2)"
DISPLAY=:$N xdotool mousemove 1621 13 click 1; sleep 2
# APTRIM (tol 2 s) and HEAD rewritten at 2 Hz, as the guidance computer and
# a heading source do: a single write goes old before the line is seen.
echo 0 > "$D/aptrim.now"
setsid sh -c "echo \$\$ > '$D/feed.pid'; exec '$PY' -c '
import socket, time
s = socket.create_connection((\"127.0.0.1\", $P), 5); f = s.makefile(\"rwb\")
while True:
    v = open(\"$D/aptrim.now\").read().strip()
    for line in (\"@wAPTRIM;\" + v, \"@wHEAD;29\"):
        f.write((line + \"\\n\").encode()); f.flush(); f.readline()
    time.sleep(0.5)
'" > "$D/feed.log" 2>&1 < /dev/null &
sleep 4
for v in 2 1 0; do
    echo $v > "$D/aptrim.now"; sleep 4
    say "APTRIM $v: $(for k in 1 2 3; do nfx "@rCASMSG$k"; done | tr '\n' ' ')"
    grab "cas_aptrim_$v"
done
alive "$D/feed.pid" && kill "$(cat "$D/feed.pid")"; rm -f "$D/feed.pid"
