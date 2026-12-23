#!/bin/sh
# FGCMON dry run on the Beelink, off the sim window: the stand-in X-Plane
# (fake_xplane.py), the AFC8b patched SITL, and the bench glass on this
# gateway. Proves the hand-shake, the gateway, the weather read-back, the
# three plants, their CAS lines on the glass and the frames, not flight (the
# stand-in does not respond to the controls, so the soak only waits). Copy the
# session tree to ~/bench-scratch/AER-8623/fgw first, then, under the bench lock:
#   flock -w 300 /tmp/pyefis-bench.lock sh dry.sh
cd ~/bench-scratch/AER-8623 || exit 1
RUN=${RUN:-dry1}; rm -rf $RUN $RUN.out; mkdir -p $RUN; touch $RUN/GO
if ss -ulpn | grep -q "127.0.0.1:49000 "; then echo "UDP 49000 busy: another X-Plane stand-in runs"; ss -ulpn | grep ":49000 "; exit 3; fi
if ss -ulpn | grep -q ":49005 "; then echo "UDP 49005 busy: another SITL kit runs"; exit 3; fi
KIT=~/bench-scratch/AER-8093
restore() { sudo -n systemctl start fixgw; echo "fixgw: $(systemctl is-active fixgw)"; }
trap restore EXIT
sudo -n systemctl stop fixgw; echo "fixgw stopped: $(systemctl is-active fixgw)"
python3 fgw/doc/evidence/aer-8623-fgcmon/xplane/fake_xplane.py 660 > $RUN.fake.log 2>&1 &
FX=$!
~/pyefis-venv/bin/python fgw/doc/evidence/aer-8623-fgcmon/xplane/session.py fgw $RUN --binary $KIT/arduplane --params $KIT/plane.parm,$KIT/sr22.parm --set-params fgw/doc/evidence/aer-8434-sitlap1/sr22_afc8b_tune.parm,fgw/doc/evidence/aer-8434-sitlap1/sitlap1.parm --xplane 127.0.0.1 --throttle 70 --netfix-port 3490 --skip-takeoff --no-manoeuvres --soak-min ${SOAK_MIN:-0.5} --go-file $RUN/GO > $RUN.out 2>&1 &
SP=$!
n=0
until grep -q "summary:\|FAILED:\|Traceback" $RUN.out 2>/dev/null || [ $n -gt 130 ]; do sleep 5; n=$((n+1)); done
sleep 3
touch $RUN/STOP
sleep 8
kill $SP $FX 2>/dev/null
sleep 2
grep -E "STEP|FRAME|EVENT|TRIP|FAILED|Traceback|weather written" $RUN.out
