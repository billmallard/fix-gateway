# AER-7864 (BRF58) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: build a private gateway config from dev's fix-gateway (fgw/, unpacked
#        beside this file): netfix on 3493 and the xplane plugin reading
#        datarefs only (udp_in 49013, no writes), aimed at the bench's own
#        X-Plane.  Start it, then obs58.py, detached.  The bench's own fixgw
#        and pyEfis are not touched.
# stop:  STOP marker, then end obs58.py and the private gateway.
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
    for f in brf58_netfix.yaml brf58_xplane.yaml; do
        cp "$D/overrides/$f" "$D/config/connections/"
    done
    sed -i "s|XP_HOST|$XP|" "$D/config/connections/brf58_xplane.yaml"
    cd "$D"
    env -u INVOCATION_ID PYTHONPATH="$D/fgw/src" setsid "$PY" -c 'import fixgw.server as s; s.main()' \
        --config-file "$D/config/default.yaml" -v > "$D/gateway.log" 2>&1 < /dev/null &
    echo $! > "$D/gateway.pid"
    sleep 6
    if kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; then
        say "start: private gateway pid $(cat "$D/gateway.pid"), X-Plane $XP"
    else
        say "start: private gateway died: $(tail -3 "$D/gateway.log" | tr '\n' ' ')"
        exit 1
    fi
    setsid sh -c "echo \$\$ > '$D/obs58.pid'; exec '$PY' '$D/obs58.py' '$D' --xp '$XP'" > "$D/obs58.out" 2>&1 < /dev/null &
    sleep 1
    say "start: obs58.py pid $(cat "$D/obs58.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 20 ] && kill -0 "$(cat "$D/obs58.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/obs58.pid")" 2>/dev/null && kill -TERM "$(cat "$D/obs58.pid")" && say "stop: obs58.py killed"
    kill -TERM "$(cat "$D/gateway.pid")" 2>/dev/null
    i=0
    while [ $i -lt 10 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null && kill -KILL "$(cat "$D/gateway.pid")" && say "stop: gateway killed"
    say "stop: $(grep -c '"PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
