#!/bin/sh
# Under the bench lock: TFCNET on, fixgw and pyEfis restarted, parked
# ownship, frames at ~40 s and ~70 s, the block dumped at each.
set -u
D=$HOME/bench-scratch/aer8760; C=$HOME/makerplane/fixgw/config
cd $D
cp -p $C/default.yaml $D/default.yaml.bak; cp -p $C/preferences.yaml.custom $D/preferences.yaml.custom.bak
python3 - <<'PY'
import os
C = os.path.expanduser("~/makerplane/fixgw/config")
p = C + "/default.yaml"; s = open(p).read()
assert "  - TFCNET_CONFIG\n" not in s
s = s.replace("  - GUIDANCE_CONFIG\n", "  - GUIDANCE_CONFIG\n  - TFCNET_CONFIG\n", 1); open(p, "w").write(s)
p = C + "/preferences.yaml.custom"; s = open(p).read()
s = s.replace("enabled:\n", "enabled:\n  TFCNET: true  # AER-8760 bench capture, reverted in the same session\n", 1); open(p, "w").write(s)
PY
grep -n "TFCNET" $C/default.yaml $C/preferences.yaml.custom
sudo systemctl restart fixgw.service; sleep 4
systemctl --user restart pyefis.service
python3 $D/standin.py 35.966 -83.265 1300 150 > $D/standin.log 2>&1 &
echo $! > $D/standin.pid
sleep 40
DISPLAY=:0 ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0.0+0,0 -frames:v 1 $D/x11_t40.png
python3 $D/dump_block.py > $D/block_t40.txt 2>&1
sleep 28
DISPLAY=:0 ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0.0+0,0 -frames:v 1 $D/x11_t70.png
python3 $D/dump_block.py > $D/block_t70.txt 2>&1
journalctl -u fixgw.service --since "-3 min" --no-pager | grep -i -E "tfcnet|traffic" > $D/fixgw_tfcnet.log
git -C ~/src/fix-gateway log -1 --format="fix-gateway %H %s" > $D/heads.txt
git -C ~/src/fix-gateway reflog -1 >> $D/heads.txt
systemctl show fixgw.service -p ActiveEnterTimestamp >> $D/heads.txt
