# AER-8026 (FPLX5) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: a private gateway from this branch's fix-gateway (fgw/, unpacked one
#        level up): netfix on 3492, the flight plan engine, and the xplane
#        plugin's crossfill and RREF rows, aimed at the bench's own X-Plane
#        through xf5f.py's relay.  Then xf5f.py (relay first), detached.  The
#        bench's own fixgw and pyEfis are not touched.  XF5F_ARGS names the
#        session's mode (--mode en1 | app1 | en0).
# stop:  STOP marker, then end xf5f.py and the private gateway.
D=$(cd "$(dirname "$0")" && pwd)
K=$(cd "$D/.." && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
XPPORT=${XPPORT:-49000}
# Each mode its own ports: the driver starts the next session before the last
# one's stop hook has run (2026-12-15: app1's relay found en1's still bound).
case "$XF5F_ARGS" in
*app1*) NFXP=3493; RELAY=49832; RREFP=49081; UDPIN=49014 ;;
*app0*) NFXP=3495; RELAY=49834; RREFP=49085; UDPIN=49016 ;;
*en0*)  NFXP=3494; RELAY=49833; RREFP=49083; UDPIN=49015 ;;
*)      NFXP=3492; RELAY=49831; RREFP=49079; UDPIN=49013 ;;
esac
XP=${XP:-$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$HOME/makerplane/fixgw/config/connections/xplane.yaml" | head -1)}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP" "$D/FINISHED"
    [ -n "$XP" ] || { say "start: no X-Plane address"; exit 1; }
    # the relay first: the gateway's crossfill connects to it
    setsid sh -c "echo \$\$ > '$D/xf5f.pid'; exec '$PY' '$K/xf5f.py' --dir '$D' --xp $XP --nfx-port $NFXP --relay-port $RELAY --rref-port $RREFP $XF5F_ARGS" \
        > "$D/xf5f.out" 2>&1 < /dev/null &
    sleep 2
    rm -rf "$D/config"
    cp -r "$K/fgw/src/fixgw/config" "$D/config"
    cp "$K/overrides/preferences.yaml.custom" "$D/config/"
    for f in fplx5_netfix.yaml fplx5_xplane.yaml; do
        cp "$K/overrides/$f" "$D/config/connections/"
    done
    sed -i "s|XP_HOST|$XP|; s|udp_out: 49000|udp_out: $XPPORT|; s|udp_in: 49013|udp_in: $UDPIN|; s|port: 49831|port: $RELAY|; s|RAW_LOG|$D/gw_raw.jsonl|" "$D/config/connections/fplx5_xplane.yaml"
    sed -i "s|port: 3492|port: $NFXP|" "$D/config/connections/fplx5_netfix.yaml"
    rm -f "$D/config/flightplan_state.json"
    cd "$D"
    env -u INVOCATION_ID PYTHONPATH="$K/fgw/src" setsid "$PY" -c 'import fixgw.server as s; s.main()' \
        --config-file "$D/config/default.yaml" -v > "$D/gateway.log" 2>&1 < /dev/null &
    echo $! > "$D/gateway.pid"
    sleep 6
    if kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; then
        say "start: private gateway pid $(cat "$D/gateway.pid"), X-Plane $XP; xf5f.py pid $(cat "$D/xf5f.pid") $XF5F_ARGS"
    else
        say "start: private gateway died: $(tail -3 "$D/gateway.log" | tr '\n' ' ')"
        exit 1
    fi
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 20 ] && kill -0 "$(cat "$D/xf5f.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/xf5f.pid")" 2>/dev/null && kill -TERM "$(cat "$D/xf5f.pid")" && say "stop: xf5f.py killed"
    kill -TERM "$(cat "$D/gateway.pid")" 2>/dev/null
    i=0
    while [ $i -lt 10 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null && kill -KILL "$(cat "$D/gateway.pid")" && say "stop: gateway killed"
    say "stop: $(grep -c '"PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
