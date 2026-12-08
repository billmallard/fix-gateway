# AER-7458 (AUD2) bench hooks.  sh session.sh start [sim] | stop
# start: under the bench lock, back up the live tessera.yaml, audio.yaml,
#        audio_state.json (and with `sim`, xplane.yaml), then cut the Tessera
#        rail to the AUDIO page alone (no script can tap the rail), start the
#        audio plugin from first boot, and with `sim` set mixer: xplane and
#        turn on the xplane plugin's audio adapter.  Restart fixgw, then run
#        aud2.py detached.  The bench fixgw must be on the AER-7458 branch.
# stop:  STOP marker, end aud2.py, restore every file from the backup (rm and
#        a fresh copy, then cmp), restart fixgw.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
C=$HOME/makerplane/fixgw/config
XP=$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$C/connections/xplane.yaml" | head -1)
FILES="connections/tessera.yaml connections/audio.yaml connections/xplane.yaml audio_state.json"
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
restart() {
    sudo -n systemctl restart fixgw.service 2>/dev/null || systemctl restart fixgw.service
    sleep 8
    say "$1: fixgw $(systemctl is-active fixgw.service)"
}
case "$1" in
start)
    rm -f "$D/STOP" "$D/DONE"
    mkdir -p "$D/backup"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        set -e
        for f in '"$FILES"'; do
            [ -e "'"$C"'/$f" ] || continue
            mkdir -p "'"$D"'/backup/$(dirname $f)"
            cp -p "'"$C"'/$f" "'"$D"'/backup/$f"
        done
        rm -f "'"$C"'/audio_state.json"
        "'"$PY"'" - "'"$C"'" "'"$2"'" <<EOF
import sys
c, mode = sys.argv[1], sys.argv[2]
p = c + "/connections/tessera.yaml"
lines = open(p).read().split("\n")
i = next(n for n, l in enumerate(lines) if l.startswith("  pages:"))
j = i + 1
while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
    j += 1
lines[i + 1:j] = ["    - file: tessera/audio.yaml  # AER-7458 bench run: the AUDIO page alone"]
open(p + ".new", "w").write("\n".join(lines))
if mode == "sim":
    p = c + "/connections/audio.yaml"
    s = open(p).read().replace("mixer: \"\"", "mixer: xplane")
    assert "mixer: xplane" in s
    open(p + ".new", "w").write(s)
    p = c + "/connections/xplane.yaml"
    s = open(p).read().rstrip("\n") + "\n    audio:  # AER-7458 bench run\n      enabled: true\n"
    open(p + ".new", "w").write(s)
EOF
        for f in connections/tessera.yaml connections/audio.yaml connections/xplane.yaml; do
            [ -e "'"$C"'/$f.new" ] || continue
            "'"$PY"'" -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" "'"$C"'/$f.new"
            rm -f "'"$C"'/$f"; mv "'"$C"'/$f.new" "'"$C"'/$f"
        done
    '
    say "start ($2): rail cut to AUDIO, audio from first boot$( [ "$2" = sim ] && echo ', mixer xplane, xplane audio adapter on')"
    restart start
    ARGS="'$D'"
    [ "$2" = sim ] && ARGS="$ARGS '$XP'"
    setsid sh -c "echo \$\$ > '$D/aud2.pid'; exec env FGW_SRC='$HOME/src/fix-gateway/src' '$PY' '$D/aud2.py' $ARGS" > "$D/aud2.out" 2>&1 < /dev/null &
    sleep 1
    say "start: aud2.py pid $(cat "$D/aud2.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/aud2.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/aud2.pid")" 2>/dev/null && kill -TERM "$(cat "$D/aud2.pid")" && say "stop: aud2.py killed"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        for f in '"$FILES"'; do
            if [ -e "'"$D"'/backup/$f" ]; then
                rm -f "'"$C"'/$f"; cp -p "'"$D"'/backup/$f" "'"$C"'/$f"
                cmp "'"$D"'/backup/$f" "'"$C"'/$f" || echo "RESTORE MISMATCH $f"
            elif [ "$f" = audio_state.json ]; then
                rm -f "'"$C"'/$f"
            fi
        done
    ' | tee -a "$D/session.log"
    say "stop: files restored"
    restart stop
    say "stop: $(grep -c '"verdict": "PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"verdict": "FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
