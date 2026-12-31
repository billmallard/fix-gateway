#!/bin/sh
# AER-9544 (HIDMAP1): the bench window for probe.py, on the Beelink as pyefis,
# with fix-gateway staged on the hidmap branch by bench-deploy.sh --ref.
#
#   flock -w 900 /tmp/pyefis-bench.lock sh run.sh <outdir>
#
# Turns HIDMAP on and KNOBSTER off (so the virtual panel is ENC3's and
# BTN3's only writer), installs the example udev rule, restarts fixgw and
# pyEfis, runs the probe with frames at its marks, then puts the
# preferences and udev back and restarts both again.
set -u
OUT=$(readlink -f "${1:-.}")
mkdir -p "$OUT"
HERE=$(dirname "$(readlink -f "$0")")
TREE=/home/pyefis/src/fix-gateway
CFG=/home/pyefis/makerplane/fixgw/config
PREF=$CFG/preferences.yaml.custom
RULE=/etc/udev/rules.d/70-hidmap.rules
export DISPLAY="${DISPLAY:-:0}"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"

git -C "$TREE" log -1 --format='fix-gateway %H %s' > "$OUT/heads.txt"
git -C /home/pyefis/src/pyEfis log -1 --format='pyEfis %H %s' >> "$OUT/heads.txt"

# The bench's default.yaml has bench-only lines, so a restart does not
# refresh it to the branch's copy with HIDMAP_CONFIG; add that one line.
cp "$PREF" "$OUT/preferences.yaml.custom.before"
cp "$CFG/default.yaml" "$OUT/default.yaml.before"
python3 - "$PREF" "$CFG/default.yaml" <<'PY'
import sys
p, d = sys.argv[1], sys.argv[2]
s = open(p).read()
assert "  KNOBSTER: true\n" in s, "KNOBSTER: true not found"
s = s.replace("  KNOBSTER: true\n",
              "  KNOBSTER: false  # AER-9544 window\n  HIDMAP: true  # AER-9544 window\n", 1)
assert "includes:\n" in s
s = s.replace("includes:\n", "includes:\n  HIDMAP_CONFIG: connections/hidmap.yaml  # AER-9544 window\n", 1)
open(p, "w").write(s)
t = open(d).read()
assert "  - KNOBSTER_CONFIG\n" in t and "HIDMAP_CONFIG" not in t
t = t.replace("  - KNOBSTER_CONFIG\n", "  - KNOBSTER_CONFIG\n  - HIDMAP_CONFIG  # AER-9544 window\n", 1)
open(d, "w").write(t)
PY
sudo -n cp "$TREE/extras/udev/70-hidmap.rules.example" "$RULE"
sudo -n udevadm control --reload-rules

restart() {
    sudo -n systemctl restart fixgw.service
    sleep 6
    systemctl --user restart pyefis.service
    sleep 12
}

SINCE=$(date -u '+%Y-%m-%d %H:%M:%S')
restart
G=$(xdotool getdisplaygeometry | tr ' ' x)
python3 -u "$HERE/probe.py" "$TREE/tools/hidmap_virtual_panel.py" "$OUT/panel.log" > "$OUT/probe.fifo.log" 2>&1 &
PY=$!
seen=""
while kill -0 $PY 2>/dev/null; do
    for n in $(grep '^MARK' "$OUT/probe.fifo.log" | cut -d' ' -f2); do
        case " $seen " in *" $n "*) continue ;; esac
        seen="$seen $n"
        ffmpeg -loglevel error -y -f x11grab -draw_mouse 0 -video_size "$G" -i "$DISPLAY" \
            -frames:v 1 "$OUT/frame-$n.png"
    done
    sleep 0.1
done
wait $PY; rc=$?
mv "$OUT/probe.fifo.log" "$OUT/probe.log"
ls -l /dev/hidraw* > "$OUT/hidraw-after.txt" 2>&1
journalctl -u fixgw.service --since "$SINCE" --no-pager -o short-iso \
    | grep -i "hidmap" > "$OUT/gateway-hidmap.log"

# Put the bench back.
cp "$OUT/preferences.yaml.custom.before" "$PREF"
cp "$OUT/default.yaml.before" "$CFG/default.yaml"
touch -r "$OUT/default.yaml.before" "$CFG/default.yaml"
sudo -n rm -f "$RULE"
sudo -n udevadm control --reload-rules
restart
systemctl is-active fixgw.service > "$OUT/restored.txt"
systemctl --user is-active pyefis.service >> "$OUT/restored.txt"
cmp -s "$OUT/preferences.yaml.custom.before" "$PREF" && echo "preferences restored" >> "$OUT/restored.txt"
cmp -s "$OUT/default.yaml.before" "$CFG/default.yaml" && echo "default.yaml restored" >> "$OUT/restored.txt"
ls -l "$CFG/connections/hidmap.yaml" "$CFG/hidmap/virtual_panel.yaml" >> "$OUT/restored.txt" 2>&1
cat "$OUT/probe.log"
exit $rc
