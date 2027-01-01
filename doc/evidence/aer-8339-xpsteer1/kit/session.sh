# AER-8339 (XPSTEER1) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: a private gateway from this branch's fix-gateway (fgw/, unpacked one
#        level up): netfix on 3496, the flight plan engine, and the xplane
#        plugin's crossfill, RREF rows and GPS steering, aimed at the bench's
#        own X-Plane, the crossfill through xs1.py's relay.  Then xs1.py
#        (relay first), detached.  The bench's own fixgw and pyEfis are not
#        touched.
# stop:  STOP marker, then end xs1.py and the private gateway, and write
#        override_gps 0 to X-Plane whatever happened.
D=$(cd "$(dirname "$0")" && pwd)
K=$(cd "$D/.." && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
XPPORT=${XPPORT:-49000}
NFXP=3496; RELAY=49841; RREFP=49091; UDPIN=49017
XP=${XP:-$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$HOME/makerplane/fixgw/config/connections/xplane.yaml" | head -1)}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
clear_flag() {
    "$PY" -c "import socket,struct,sys; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
for _ in range(3): s.sendto(struct.pack('<4sxf500s',b'DREF',0.0,b'sim/operation/override/override_gps'),(sys.argv[1],int(sys.argv[2])))" "$XP" "$XPPORT"
}
case "$1" in
start)
    rm -f "$D/STOP" "$D/FINISHED"
    [ -n "$XP" ] || { say "start: no X-Plane address"; exit 1; }
    # stop clears the flag on the sim start aimed at, whatever its own env
    echo "$XP $XPPORT" > "$D/XP_TARGET"
    setsid sh -c "echo \$\$ > '$D/xs1.pid'; exec '$PY' '$K/xs1.py' --dir '$D' --xp $XP --xp-port $XPPORT --nfx-port $NFXP --relay-port $RELAY --rref-port $RREFP $XS1_ARGS" \
        > "$D/xs1.out" 2>&1 < /dev/null &
    sleep 2
    rm -rf "$D/config"
    cp -r "$K/fgw/src/fixgw/config" "$D/config"
    cp "$K/overrides/preferences.yaml.custom" "$D/config/"
    for f in xs1_netfix.yaml xs1_xplane.yaml; do
        cp "$K/overrides/$f" "$D/config/connections/"
    done
    sed -i "s|XP_HOST|$XP|; s|udp_out: 49000|udp_out: $XPPORT|; s|RAW_LOG|$D/gw_raw.jsonl|" "$D/config/connections/xs1_xplane.yaml"
    rm -f "$D/config/flightplan_state.json"
    cd "$D"
    env -u INVOCATION_ID PYTHONPATH="$K/fgw/src" setsid "$PY" -c 'import fixgw.server as s; s.main()' \
        --config-file "$D/config/default.yaml" -v > "$D/gateway.log" 2>&1 < /dev/null &
    echo $! > "$D/gateway.pid"
    sleep 6
    if kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; then
        say "start: private gateway pid $(cat "$D/gateway.pid") at $(cat "$K/FGW_SHA"), X-Plane $XP:$XPPORT; xs1.py pid $(cat "$D/xs1.pid")"
    else
        say "start: private gateway died: $(tail -3 "$D/gateway.log" | tr '\n' ' ')"
        exit 1
    fi
    ;;
stop)
    touch "$D/STOP"
    [ -s "$D/XP_TARGET" ] && read XP XPPORT < "$D/XP_TARGET"
    i=0
    while [ $i -lt 20 ] && kill -0 "$(cat "$D/xs1.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/xs1.pid")" 2>/dev/null && kill -TERM "$(cat "$D/xs1.pid")" && say "stop: xs1.py killed"
    kill -TERM "$(cat "$D/gateway.pid")" 2>/dev/null
    i=0
    while [ $i -lt 10 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null && kill -KILL "$(cat "$D/gateway.pid")" && say "stop: gateway killed"
    clear_flag && say "stop: override_gps 0 written to $XP:$XPPORT"
    say "stop: $(grep -c '"PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
