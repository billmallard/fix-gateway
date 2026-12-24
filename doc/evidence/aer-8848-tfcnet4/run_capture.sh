#!/bin/sh
# Under the bench lock (TFCNET4, AER-8848): STRATUX and TFCNET on, fixgw and
# pyEfis restarted, parked ownship; the stand-in receiver for 60 s, silence
# (the drop), then the receiver again.  A frame and a block dump at each
# step.  Config put back from the backups at the end.
set -u
D=$HOME/bench-scratch/aer8848; C=$HOME/makerplane/fixgw/config; PY=$HOME/pyefis-venv/bin/python
cd $D
cp -p $C/default.yaml $D/default.yaml.bak; cp -p $C/preferences.yaml.custom $D/preferences.yaml.custom.bak
$PY - <<'PY'
import os
C = os.path.expanduser("~/makerplane/fixgw/config")
p = C + "/default.yaml"; s = open(p).read()
if "  - TFCNET_CONFIG\n" not in s:
    s = s.replace("  - GUIDANCE_CONFIG\n", "  - GUIDANCE_CONFIG\n  - TFCNET_CONFIG\n", 1); open(p, "w").write(s)
p = C + "/preferences.yaml.custom"; s = open(p).read()
s = s.replace("enabled:\n", "enabled:\n  TFCNET: true  # AER-8848 bench capture, reverted in the same session\n"
              "  STRATUX: true  # AER-8848 bench capture, reverted in the same session\n", 1); open(p, "w").write(s)
PY
grep -n "TFCNET\|STRATUX" $C/default.yaml $C/preferences.yaml.custom
git -C ~/src/fix-gateway log -1 --format="before: fix-gateway %H %s" > $D/heads.txt
sudo systemctl restart fixgw.service; sleep 5
systemctl --user restart pyefis.service
$PY $D/standin.py 35.966 -83.265 1300 240 > $D/standin.log 2>&1 &
sleep 3
$PY $D/receiver.py 35.966 -83.265 1300 62 > $D/receiver1.log 2>&1 &
shot() { DISPLAY=:0 ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0.0+0,0 -frames:v 1 $D/x11_$1.png; $PY $D/dump_block.py > $D/block_$1.txt 2>&1; }
sleep 40; shot a_receiver          # t ~ 43 s: the receiver drawn
sleep 15; shot b_before_drop       # t ~ 58 s: still the receiver
sleep 14; shot c_dropped           # t ~ 72 s: receiver silent since ~65 s: the internet drawn
sleep 6;  shot d_internet          # t ~ 78 s
$PY $D/receiver.py 35.966 -83.265 1300 90 > $D/receiver2.log 2>&1 &
sleep 5;  shot e_settling          # t ~ 83 s: receiver back, settling: still the internet
sleep 13; shot f_returned          # t ~ 96 s: live 10 s: the receiver again
sleep 6;  shot g_receiver
journalctl -u fixgw.service --since "-4 min" --no-pager | grep -i -E "tfcnet|traffic|stratux" > $D/fixgw_traffic.log
git -C ~/src/fix-gateway log -1 --format="after: fix-gateway %H %s" >> $D/heads.txt
git -C ~/src/fix-gateway reflog -3 >> $D/heads.txt
systemctl show fixgw.service -p ActiveEnterTimestamp >> $D/heads.txt
# config back
cp -p $D/default.yaml.bak $C/default.yaml; cp -p $D/preferences.yaml.custom.bak $C/preferences.yaml.custom
cmp $D/default.yaml.bak $C/default.yaml && cmp $D/preferences.yaml.custom.bak $C/preferences.yaml.custom && echo "config restored, byte-identical" >> $D/heads.txt
wait
