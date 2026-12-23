#!/bin/sh
# SITLNAV1 dry run on the Beelink, off the sim window: the stand-in X-Plane
# (fake_xplane.py), the AFC8b patched SITL, and the real panel. Proves the
# hand-shake, the gateway, the plan and the panel press, not flight (the
# stand-in does not respond to the controls). Copy the tree to
# ~/bench-scratch/AER-8624/fgw first, then, under the bench lock:
#   flock -w 300 /tmp/pyefis-bench.lock sh dry.sh
cd ~/bench-scratch/AER-8624 || exit 1
RUN=${RUN:-dry2}; rm -rf $RUN $RUN.out; mkdir -p $RUN; touch $RUN/GO
if ss -ulpn | grep -q "127.0.0.1:49000 "; then echo "UDP 49000 busy: another X-Plane stand-in runs"; ss -ulpn | grep ":49000 "; exit 3; fi
KIT=~/bench-scratch/AER-8093
restore() { sudo -n systemctl start fixgw; echo "fixgw: $(systemctl is-active fixgw)"; }
trap restore EXIT
sudo -n systemctl stop fixgw; echo "fixgw stopped: $(systemctl is-active fixgw)"
python3 fgw/doc/evidence/aer-8624-sitlnav1/fake_xplane.py 330 > $RUN.fake.log 2>&1 &
FX=$!
~/pyefis-venv/bin/python fgw/doc/evidence/aer-8624-sitlnav1/session.py fgw $RUN --binary $KIT/arduplane --params $KIT/plane.parm,$KIT/sr22.parm --set-params fgw/doc/evidence/aer-8434-sitlap1/sr22_afc8b_tune.parm,fgw/doc/evidence/aer-8434-sitlap1/sitlap1.parm --xplane 127.0.0.1 --throttle 70 --tessera /dev/tessera --leg-nm 5 --offset-nm 1.0 --skip-takeoff --go-file $RUN/GO > $RUN.out 2>&1 &
SP=$!
n=0
until grep -q "STEP NAV arms\|FAILED\|Traceback" $RUN.out 2>/dev/null || [ $n -gt 60 ]; do sleep 5; n=$((n+1)); done
sleep 3
touch $RUN/STOP
sleep 8
kill $SP $FX 2>/dev/null
sleep 2
grep -E "STEP|PANEL|EVENT|FAILED|Traceback|TIMEOUT: [^a]|GLASS" $RUN.out
grep -i "tessera" $RUN/gateway.log | head -8
