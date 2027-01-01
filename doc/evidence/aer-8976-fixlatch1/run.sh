#!/bin/sh
# FIXLATCH1 (AER-8976, fix-gateway#714) on the Beelink: does NAV engage after a
# test feed wrote GPS_FIX_TYPE once and stopped, before X-Plane filled slot 1?
#
# SITLNAV1's dry-run chain (doc/evidence/aer-8624-sitlnav1/dry.sh): the
# stand-in X-Plane (fake_xplane.py, which sends no fix type, like X-Plane),
# AFC8b's patched SITL as the inner loop, and a private gateway built from TREE,
# here with the shipped position select added (session.py in this directory).
# The order is the bench's on 2026-12-25:
#   1. every plugin but X-Plane's starts, the flight plan engine listening, and
#      nothing has filled a position slot yet;
#   2. GPS_FIX_TYPE 3 is written once by no position source (the feed;
#      session.py, FIXLATCH_STRAY=1), then 3 s of silence, past its tol (2 s);
#   3. the X-Plane plugin starts, its data fills slot 1, the select takes it;
#   4. AP, ALT, a plan, ACT 2, HDG, then NAV: it should arm from HDG.
# The stand-in X-Plane starts first: SITL waits for it before its heartbeat,
# and the kit waits for SITL before the gateway.
#
# Copy this tree to ~/bench-scratch/AER-8976/<label>/fgw (TREE is the gateway
# under test), then, under the bench lock, outside the sim window:
#   flock -w 300 /tmp/pyefis-bench.lock sh run.sh <label> <TREE>
LABEL=$1; TREE=$2
[ -n "$LABEL" ] && [ -d "$TREE/src/fixgw" ] || { echo "usage: run.sh <label> <tree>"; exit 2; }
KITDIR=$(cd "$(dirname "$0")" && pwd)
SITLNAV=$KITDIR/../aer-8624-sitlnav1
SITL=~/bench-scratch/AER-8093
OUT=$HOME/bench-scratch/AER-8976/run-$LABEL; rm -rf "$OUT" "$OUT.out"; mkdir -p "$OUT"; touch "$OUT/GO"
if ss -ulpn | grep -q "127.0.0.1:49000 "; then echo "UDP 49000 busy: another X-Plane stand-in runs"; exit 3; fi
nf() {  # one netfix exchange on the private gateway, printed
  ~/pyefis-venv/bin/python - "$@" <<'EOF'
import socket, sys, time
s = socket.create_connection(("127.0.0.1", 3492), timeout=3)
for line in sys.argv[1:]:
    s.sendall((line + "\n").encode())
time.sleep(0.5)
s.settimeout(0.5)
try:
    print(s.recv(65536).decode().strip())
except OSError:
    pass
s.close()
EOF
}
restore() { kill $SP $FX 2>/dev/null; sudo -n systemctl start fixgw; echo "fixgw: $(systemctl is-active fixgw)"; }
trap restore EXIT
sudo -n systemctl stop fixgw; echo "fixgw stopped: $(systemctl is-active fixgw)"
python3 "$SITLNAV/fake_xplane.py" 330 > "$OUT.fake.log" 2>&1 &
FX=$!
FIXLATCH_STRAY=1 ~/pyefis-venv/bin/python "$KITDIR/session.py" "$TREE" "$OUT" --binary $SITL/arduplane \
  --params $SITL/plane.parm,$SITL/sr22.parm \
  --set-params "$KITDIR/../aer-8434-sitlap1/sr22_afc8b_tune.parm,$KITDIR/../aer-8434-sitlap1/sitlap1.parm" \
  --xplane 127.0.0.1 --throttle 70 --leg-nm 5 --offset-nm 1.0 --skip-takeoff --go-file "$OUT/GO" > "$OUT.out" 2>&1 &
SP=$!
n=0; until grep -q "gateway up" "$OUT.out" 2>/dev/null || [ $n -gt 180 ]; do sleep 1; n=$((n+1)); done
grep -q "gateway up" "$OUT.out" || { echo "no gateway"; tail -20 "$OUT.out"; exit 4; }
sleep 3
echo "SLOT TAKEN: $(nf @rPOSUSED @rGPS_FIX_TYPE @rLAT @rFPLSTATE)"
n=0; until grep -q "STEP NAV arms\|FAILED\|Traceback" "$OUT.out" 2>/dev/null || [ $n -gt 90 ]; do sleep 5; n=$((n+1)); done
echo "AT NAV: $(nf @rPOSUSED @rGPS_FIX_TYPE @rGPSCRS @rXTRACK @rAPLAT @rAPLATARM @rAPMSG)"
touch "$OUT/STOP"; sleep 8
grep -E "STEP|EVENT|FAILED|Traceback|refused|NAV" "$OUT.out" | head -40
