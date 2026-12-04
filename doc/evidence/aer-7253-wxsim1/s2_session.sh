# AER-7253 (WXSIM1, session 2: presets and real weather) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: run wxprobe.py detached on its own UDP socket. Nothing is restarted;
#        the bench's fixgw, pyEfis and configs are not touched.
# stop:  STOP marker, then kill it if it lingers.
D=$(cd "$(dirname "$0")" && pwd)
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/out/STOP"
    mkdir -p "$D/out"
    setsid sh -c "echo \$\$ > '$D/wxprobe.pid'; exec python3 '$D/wxprobe.py' '$D/out' --xp 10.110.10.167 --max-s 1500 --steps @$D/steps2.json" > "$D/wxprobe.out" 2>&1 < /dev/null &
    sleep 2
    say "start: wxprobe.py pid $(cat "$D/wxprobe.pid")"
    ;;
stop)
    touch "$D/out/STOP"
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/wxprobe.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/wxprobe.pid")" 2>/dev/null && kill -TERM "$(cat "$D/wxprobe.pid")" && say "stop: killed"
    say "stop: done; rref lines $(wc -l < "$D/out/rref.jsonl" 2>/dev/null)"
    ;;
esac
