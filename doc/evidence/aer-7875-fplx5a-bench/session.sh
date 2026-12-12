# AER-7875 (FPLX5a) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: run xf5a.py (this directory's kit) detached: its own client of the
#        in-sim plugin and its own RREF port.  Nothing on the bench changes.
# stop:  STOP marker, then end xf5a.py.
D=$(cd "$(dirname "$0")" && pwd)
K=$(cd "$D/.." && pwd)/kit
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP"
    DL=$(date -u -d "2026-12-12T11:55:00Z" +%s)
    setsid sh -c "echo \$\$ > '$D/xf5a.pid'; exec python3 '$K/xf5a.py' --dir '$D' --deadline $DL $XF5A_ARGS" \
        > "$D/xf5a.out" 2>&1 < /dev/null &
    sleep 1
    say "start: xf5a.py pid $(cat "$D/xf5a.pid") args: $XF5A_ARGS"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 30 ] && kill -0 "$(cat "$D/xf5a.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/xf5a.pid")" 2>/dev/null && kill -TERM "$(cat "$D/xf5a.pid")" && say "stop: xf5a.py killed"
    say "stop: $(grep -c '"PASS"' "$D/trials.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/trials.jsonl" 2>/dev/null) FAIL"
    ;;
esac
