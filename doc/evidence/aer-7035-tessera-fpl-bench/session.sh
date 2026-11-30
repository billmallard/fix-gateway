# AER-7035 (TESS7) sim-bench hooks for sim_follow.py.  sh session.sh start|stop|rehearse
# start: wait for the session before ours to finish its own teardown (AER-7014's
#        DONE marker, or 5 min), take the bench lock, stop the bench's fixgw (the
#        panel's port takes one host), check it stayed stopped, then launch
#        gateway.py (fix-gateway #351: xplane read-only, flight plan engine,
#        Tessera on the panel, netfix 127.0.0.1:3495) detached.
# stop:  ask gateway.py to stop, then start the bench's fixgw again and restart
#        pyEfis, and record both states.  The bench's config and checkouts are
#        never edited.
# rehearse: the same around gateway.py --rehearse (no X-Plane), for daytime.
D=${D:-$(cd "$(dirname "$0")" && pwd)}; export D
PY=$HOME/pyefis-venv/bin/python
LOCK=/tmp/pyefis-bench.lock
PRIOR=${PRIOR:-$HOME/bench-scratch/aer7014/DONE}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }

bench_down() {
    sudo systemctl stop fixgw.service
    sleep 5
    s=$(systemctl is-active fixgw.service)
    say "bench fixgw: $s; panel port held by: $(fuser /dev/ttyACM0 2>/dev/null)"
    [ "$s" = inactive ]
}

bench_up() {
    sudo systemctl start fixgw.service; sleep 8
    systemctl --user restart pyefis.service; sleep 10
    say "bench restored: fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service), panel port held by: $(fuser /dev/ttyACM0 2>/dev/null)"
}

launch() {
    rm -f "$D/out/STOP"
    mkdir -p "$D/out"
    setsid sh -c "echo \$\$ > '$D/gateway.pid'; exec $PY '$D/gateway.py' '$D/fgw' '$D/out' $*" \
        > "$D/gateway.out" 2>&1 < /dev/null &
    sleep 3
    say "start: gateway pid $(cat "$D/gateway.pid"), fix-gateway $(cat "$D/fgw/HEAD_SHA"), args: $*"
}

halt() {
    touch "$D/out/STOP"
    i=0
    while [ $i -lt 30 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do
        sleep 1; i=$((i + 1))
    done
    if kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; then
        kill -TERM "$(cat "$D/gateway.pid")"; sleep 2
        say "stop: gateway did not stop in 30 s; killed"
    else
        say "stop: gateway stopped by itself"
    fi
}

case "$1" in
start)
    i=0
    while [ $i -lt 60 ] && [ ! -e "$PRIOR" ]; do sleep 5; i=$((i + 1)); done
    say "start: prior session's DONE marker $( [ -e "$PRIOR" ] && echo present || echo 'absent after 5 min')"
    flock -w 300 $LOCK sh -c ". '$D/session.sh' lib; bench_down" || { say "start: bench fixgw did not stop; not launching"; exit 1; }
    launch --max-s 1700
    ;;
stop)
    halt
    flock -w 300 $LOCK sh -c ". '$D/session.sh' lib; bench_up"
    say "stop: $(grep -c 'AD_PRESS' "$D/out/gateway.log") presses logged, $(wc -l < "$D/out/bus.csv") bus rows"
    ;;
rehearse)
    flock -w 300 $LOCK sh -c ". '$D/session.sh' lib; bench_down" || { say "rehearse: bench fixgw did not stop"; exit 1; }
    launch --rehearse --max-s 240
    i=0
    while [ $i -lt 240 ] && kill -0 "$(cat "$D/gateway.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    halt
    flock -w 300 $LOCK sh -c ". '$D/session.sh' lib; bench_up"
    ;;
lib)
    ;;
esac
