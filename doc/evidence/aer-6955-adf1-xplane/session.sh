# AER-6955 sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: launch capture.py on this branch's copied tree (./fgw), detached. It
#        runs its own database and plugins on udp_in 49031, so the bench's
#        fixgw, its config, its checkout and pyEfis are not touched, and no
#        restart happens. It drives only the sim's ADF1 (power, frequency).
# stop:  ask capture.py to stop (it puts the sim's ADF back), then kill it.
D=$(cd "$(dirname "$0")" && pwd)
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }

case "$1" in
start)
    rm -f "$D/out/STOP"
    mkdir -p "$D/out"
    setsid sh -c "echo \$\$ > '$D/capture.pid'; exec $HOME/pyefis-venv/bin/python '$D/capture.py' '$D/fgw' '$D/out' --xp 10.110.10.167 --xp-port 49000 --max-s 2700" \
        > "$D/capture.out" 2>&1 < /dev/null &
    sleep 2
    say "start: capture.py pid $(cat "$D/capture.pid"), fix-gateway $(cat "$D/fgw/HEAD_SHA")"
    ;;
stop)
    touch "$D/out/STOP"
    i=0
    while [ $i -lt 20 ] && kill -0 "$(cat "$D/capture.pid")" 2>/dev/null; do
        sleep 1; i=$((i + 1))
    done
    if kill -0 "$(cat "$D/capture.pid")" 2>/dev/null; then
        kill -TERM "$(cat "$D/capture.pid")"
        say "stop: capture.py did not stop in 20 s; killed"
    else
        say "stop: capture.py stopped by itself"
    fi
    tail -3 "$D/out/capture.log" | while read -r l; do say "capture: $l"; done
    ;;
esac
