# AER-8182 (AUD0e) bench hooks, from AER-7458's.  sh session.sh start | stop
# start: under the bench lock, back up the live tessera.yaml, audio.yaml and
#        audio_state.json, then cut the Tessera rail to the AUDIO page alone
#        (no script can tap the rail), and start the audio plugin from first
#        boot with mixer: none (gateway only: X-Plane has no AUX input).
#        Restart fixgw, then run aud0e.py detached.  The bench fixgw must be
#        on the AER-8182 branch.
# stop:  STOP marker, end aud0e.py, restore every file from the backup (rm
#        and a fresh copy, then cmp), restart fixgw.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
C=$HOME/makerplane/fixgw/config
FILES="connections/tessera.yaml connections/audio.yaml audio_state.json"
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
        "'"$PY"'" "'"$D"'/edit_config.py" "'"$C"'"
        for f in connections/tessera.yaml connections/audio.yaml; do
            "'"$PY"'" -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" "'"$C"'/$f.new"
            rm -f "'"$C"'/$f"; mv "'"$C"'/$f.new" "'"$C"'/$f"
        done
    '
    say "start: rail cut to AUDIO, audio from first boot, mixer none"
    restart start
    setsid sh -c "echo \$\$ > '$D/aud0e.pid'; exec env FGW_SRC='$HOME/src/fix-gateway/src' '$PY' '$D/aud0e.py' '$D'" > "$D/aud0e.out" 2>&1 < /dev/null &
    sleep 1
    say "start: aud0e.py pid $(cat "$D/aud0e.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/aud0e.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/aud0e.pid")" 2>/dev/null && kill -TERM "$(cat "$D/aud0e.pid")" && say "stop: aud0e.py killed"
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
