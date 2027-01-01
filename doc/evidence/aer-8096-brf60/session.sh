# AER-8096 (BRF60) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: xpgs60.py, detached, aimed at the bench's own X-Plane (the address in
#        the bench gateway's xplane.yaml).  No gateway is started or touched.
# stop:  STOP marker, then end xpgs60.py (it clears every override it can set).
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-python3}
XP=${XP:-$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$HOME/makerplane/fixgw/config/connections/xplane.yaml" | head -1)}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP" "$D/FINISHED"
    [ -n "$XP" ] || { say "start: no X-Plane address"; exit 1; }
    setsid sh -c "echo \$\$ > '$D/xpgs60.pid'; exec '$PY' '$D/xpgs60.py' '$D' --xp '$XP' $XPGS_ARGS" > "$D/xpgs60.out" 2>&1 < /dev/null &
    sleep 1
    say "start: xpgs60.py pid $(cat "$D/xpgs60.pid"), X-Plane $XP"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 20 ] && kill -0 "$(cat "$D/xpgs60.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/xpgs60.pid")" 2>/dev/null && kill -TERM "$(cat "$D/xpgs60.pid")" && say "stop: xpgs60.py killed"
    say "stop: $(grep -o '"result": "[A-Z_]*"' "$D/steps.jsonl" 2>/dev/null | sort | uniq -c | tr '\n' ' ')"
    ;;
esac
