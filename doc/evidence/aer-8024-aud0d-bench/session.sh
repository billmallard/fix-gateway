# AER-8024 (AUD0d) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: build a private gateway config from this branch's fix-gateway (fgw/,
#        unpacked beside this file), with only netfix on 3491, the audio plugin
#        (mixer: xplane) and the xplane plugin's audio adapter on udp_in 49011,
#        aimed at the bench's own X-Plane.  Start it, then aud0d.py, detached.
#        The bench's own fixgw and pyEfis are not touched or restarted.
# stop:  STOP marker, then end aud0d.py and the private gateway.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
XP=${XP:-$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$HOME/makerplane/fixgw/config/connections/xplane.yaml" | head -1)}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP" "$D/FINISHED"
    [ -n "$XP" ] || { say "start: no X-Plane address"; exit 1; }
    rm -rf "$D/config"
    cp -r "$D/fgw/src/fixgw/config" "$D/config"
    cp "$D/overrides/preferences.yaml.custom" "$D/config/"
    for f in aud0d_netfix.yaml aud0d_xplane.yaml aud0d_audio.yaml; do
        cp "$D/overrides/$f" "$D/config/connections/"
    done
    sed -i "s/XP_HOST/$XP/" "$D/config/connections/aud0d_xplane.yaml"
    cd "$D"
    env -u INVOCATION_ID PYTHONPATH="$D/fgw/src" setsid "$PY" -c 'import fixgw.server as s; s.main()' \
        --config-file "$D/config/default.yaml" -v > "$D/gateway.log" 2>&1 < /dev/null &
    echo $! > "$D/gateway.pid"
    sleep 5
    if kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; then
        say "start: private gateway pid $(cat "$D/gateway.pid"), X-Plane $XP"
    else
        say "start: private gateway died: $(tail -3 "$D/gateway.log" | tr '\n' ' ')"
        exit 1
    fi
    setsid sh -c "echo \$\$ > '$D/aud0d.pid'; exec '$PY' '$D/aud0d.py' '$D' '$XP'" > "$D/aud0d.out" 2>&1 < /dev/null &
    sleep 1
    say "start: aud0d.py pid $(cat "$D/aud0d.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/aud0d.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/aud0d.pid")" 2>/dev/null && kill -TERM "$(cat "$D/aud0d.pid")" && say "stop: aud0d.py killed"
    kill -TERM "$(cat "$D/gateway.pid")" 2>/dev/null
    i=0
    while [ $i -lt 10 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null && kill -KILL "$(cat "$D/gateway.pid")" && say "stop: gateway killed"
    say "stop: $(grep -c '"PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
