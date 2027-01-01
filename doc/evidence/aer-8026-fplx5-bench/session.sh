# AER-8026 (FPLX5) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: run xf5.py (this directory's kit) detached: its own client of the
#        in-sim plugin and its own RREF port.  Nothing on the bench changes.
# stop:  STOP marker, then end xf5.py.
D=$(cd "$(dirname "$0")" && pwd)
K=$(cd "$D/.." && pwd)/kit
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP"
    DL=$(date -u -d "2026-12-14T11:55:00Z" +%s)
    setsid sh -c "echo \$\$ > '$D/xf5.pid'; exec python3 '$K/xf5.py' --dir '$D' --xp 10.110.10.167 --xp-port 49000 --deadline $DL $XF5_ARGS" \
        > "$D/xf5.out" 2>&1 < /dev/null &
    sleep 1
    say "start: xf5.py pid $(cat "$D/xf5.pid") args: $XF5_ARGS"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 30 ] && kill -0 "$(cat "$D/xf5.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/xf5.pid")" 2>/dev/null && kill -TERM "$(cat "$D/xf5.pid")" && say "stop: xf5.py killed"
    say "stop: $(grep -c '"PASS"' "$D/trials.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/trials.jsonl" 2>/dev/null) FAIL"
    ;;
esac
