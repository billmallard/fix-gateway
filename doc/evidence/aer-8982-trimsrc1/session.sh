# AER-8982 (TRIMSRC1) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: run probe.py (this fix-gateway branch: database and the xplane
#        plugin's trim adapter, udp_in 49034, no netfix), detached. The
#        bench's own fixgw, its config, its checkouts and pyEfis are not
#        touched and nothing restarts. Only the sim's three trims are driven,
#        and each is put back where it started.
# stop:  ask the probe to stop; it logs until the keys read old (X-Plane
#        quits after the session) or 90 s, then exits. Kill what lingers.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
XP=${XP:-10.110.10.167}
XP_PORT=${XP_PORT:-49000}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }

case "$1" in
start)
    rm -f "$D/out/STOP"
    mkdir -p "$D/out"
    setsid sh -c "echo \$\$ > '$D/probe.pid'; exec $PY '$D/probe.py' '$D/fgw' '$D/out' --xp $XP --xp-port $XP_PORT --max-s 1800" \
        > "$D/probe.out" 2>&1 < /dev/null &
    sleep 2
    say "start: probe pid $(cat "$D/probe.pid") fix-gateway $(cat "$D/fgw/HEAD_SHA")"
    ;;
stop)
    touch "$D/out/STOP"
    i=0
    while [ $i -lt 100 ] && kill -0 "$(cat "$D/probe.pid")" 2>/dev/null; do
        sleep 1; i=$((i + 1))
    done
    if kill -0 "$(cat "$D/probe.pid")" 2>/dev/null; then
        kill -TERM "$(cat "$D/probe.pid")"
        say "stop: probe did not stop in 100 s; killed"
    else
        say "stop: probe stopped by itself"
    fi
    grep -E "PASS|FAIL" "$D/out/probe.log" | while read -r l; do say "probe: $l"; done
    ;;
esac
