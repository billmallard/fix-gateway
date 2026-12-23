#!/bin/sh
# AER-8693 (GLIDE-WIND), from AER-8478 (GLIDE3): sh session.sh start|stop [--dry]
# start: a PRIVATE fixgw from the GLIDE-WIND branch (netfix 3594, X-Plane
#        replies on 49044) with compute and glide on, then glide_fly.py (RREF on
#        49045), which flies the glide once GO exists (or at once with --dry).
# stop:  both. Nothing here touches the live fixgw, pyefis.service, display
#        :0, their config trees or the bench lock.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "$1" in
start)
    rm -f "$D/STOP" "$D/READY" "$D/GO"
    # Not "python -m fixgw.server": that runs the setup twice (AER-8045).
    setsid sh -c "echo \$\$ > '$D/fixgw.pid'; cd '$D'; exec env PYTHONPATH='$D/fgw-br/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg/default.yaml'" \
        > "$D/fixgw.log" 2>&1 < /dev/null &
    sleep 8
    alive "$D/fixgw.pid" || { say "fixgw did not start"; tail -5 "$D/fixgw.log"; exit 1; }
    setsid sh -c "echo \$\$ > '$D/fly.pid'; cd '$D'; exec '$PY' '$D/glide_fly.py' $(cat "$D/XP") $2" \
        > "$D/fly.out" 2>&1 < /dev/null &
    sleep 5
    alive "$D/fly.pid" || { say "glide_fly exited"; tail -5 "$D/fly.out"; sh "$0" stop; exit 1; }
    say "running: fixgw $(cat "$D/fixgw.pid"), glide_fly $(cat "$D/fly.pid")"
    ;;
stop)
    touch "$D/STOP"
    sleep 3
    for p in fly fixgw; do
        if alive "$D/$p.pid"; then
            kill -TERM "$(cat "$D/$p.pid")" 2>/dev/null
            sleep 2
            alive "$D/$p.pid" && kill -KILL "$(cat "$D/$p.pid")" 2>/dev/null
        fi
        rm -f "$D/$p.pid"
    done
    say "stop: done"
    ;;
esac
