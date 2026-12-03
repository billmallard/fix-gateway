# AER-7033 (TESS5) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: run tess5.py detached: it logs the autopilot keys and drives the
#        Tessera page's mode keys with the firmware's AD_PRESS. Nothing is
#        restarted; the bench's fixgw, pyEfis and configs are not touched.
# stop:  STOP marker, then kill it if it lingers.
D=$(cd "$(dirname "$0")" && pwd)
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP"
    setsid sh -c "echo \$\$ > '$D/tess5.pid'; exec python3 '$D/tess5.py' '$D'" > "$D/tess5.out" 2>&1 < /dev/null &
    sleep 2
    say "start: tess5.py pid $(cat "$D/tess5.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/tess5.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/tess5.pid")" 2>/dev/null && kill -TERM "$(cat "$D/tess5.pid")" && say "stop: killed"
    say "stop: done; last step: $(tail -1 "$D/steps.jsonl" | cut -c1-200)"
    ;;
esac
