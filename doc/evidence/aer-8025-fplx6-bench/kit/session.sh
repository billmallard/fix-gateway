# AER-8025 (FPLX6) sim-bench hooks for sim_follow.py.  sh session.sh start CASE|stop
# start: build a private gateway config from this branch's fix-gateway (fgw/,
#        unpacked beside this file): netfix on 3492, the flight plan engine,
#        and the xplane plugin's crossfill with IAS over RREF (udp_in 49013),
#        aimed at the bench's own X-Plane.  Start it, then xf6_glass.py (the
#        FPLX6 pyEfis FPL page, offscreen, as the importer) for CASE, detached.
#        The bench's own fixgw and pyEfis are not touched.
# stop:  STOP marker, then end xf6_glass.py and the private gateway.
# XP overrides the X-Plane address (127.0.0.1 for a rehearsal against fake_xp.py).
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
XP=${XP:-$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$HOME/makerplane/fixgw/config/connections/xplane.yaml" | head -1)}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    CASE=${2:?case: take, missing or collide}
    rm -f "$D/STOP"
    [ -n "$XP" ] || { say "start: no X-Plane address"; exit 1; }
    rm -rf "$D/config"
    cp -r "$D/fgw/src/fixgw/config" "$D/config"
    cp "$D/overrides/preferences.yaml.custom" "$D/config/"
    for f in fplx6_netfix.yaml fplx6_xplane.yaml; do
        cp "$D/overrides/$f" "$D/config/connections/"
    done
    sed -i "s|XP_HOST|$XP|; s|RAW_LOG|$D/raw.jsonl|" "$D/config/connections/fplx6_xplane.yaml"
    if [ "$CASE" = collide ]; then
        # The airspeed comes from xf6_glass.py --ias, not RREF: RREF IAS reads
        # near 0 while X-Plane places the aircraft, which the FPLX5a hold takes
        # for the ground (night 1, session 4e50e58f9fb5).
        sed -i '/^  datarefs:/,/^    IAS:/d' "$D/config/connections/fplx6_xplane.yaml"
        GLASS_ARGS="$GLASS_ARGS --ias 110"
    fi
    NAV=/data/makerplane-data/navaids/current/navaids.sqlite
    if [ "$CASE" = missing ]; then
        cp "$NAV" "$D/navaids_no_rzs.sqlite"
        "$PY" -c 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); n=c.execute("DELETE FROM navaids WHERE id = ?", ("RZS",)).rowcount; c.commit(); print("removed", n)' "$D/navaids_no_rzs.sqlite" | tee -a "$D/session.log"
        NAV="$D/navaids_no_rzs.sqlite"
    fi
    cd "$D"
    env -u INVOCATION_ID PYTHONPATH="$D/fgw/src" setsid "$PY" -c 'import fixgw.server as s; s.main()' \
        --config-file "$D/config/default.yaml" -v > "$D/gateway.log" 2>&1 < /dev/null &
    echo $! > "$D/gateway.pid"
    sleep 8
    if kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; then
        say "start: private gateway pid $(cat "$D/gateway.pid"), X-Plane $XP, case $CASE"
    else
        say "start: private gateway died: $(tail -3 "$D/gateway.log" | tr '\n' ' ')"
        exit 1
    fi
    setsid sh -c "echo \$\$ > '$D/glass.pid'; exec '$PY' '$D/xf6_glass.py' '$D' --case $CASE --navaids '$NAV' $GLASS_ARGS" \
        > "$D/glass.out" 2>&1 < /dev/null &
    sleep 1
    say "start: xf6_glass.py pid $(cat "$D/glass.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 20 ] && kill -0 "$(cat "$D/glass.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/glass.pid")" 2>/dev/null && kill -TERM "$(cat "$D/glass.pid")" && say "stop: glass killed"
    kill -TERM "$(cat "$D/gateway.pid")" 2>/dev/null
    i=0
    while [ $i -lt 10 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null && kill -KILL "$(cat "$D/gateway.pid")" && say "stop: gateway killed"
    say "stop: XFMSG seen: $(grep -o '"XFMSG": "[^"]*"' "$D/steps.jsonl" 2>/dev/null | sort -u | tr '\n' ' ')"
    ;;
esac
