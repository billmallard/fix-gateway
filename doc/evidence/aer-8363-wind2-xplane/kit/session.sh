#!/bin/sh
# AER-8363 (WIND2): sh session.sh start|stop, the sim_follow.py hooks.
# start: a PRIVATE fixgw from this branch (netfix 3593, X-Plane replies on
#        49034), a PRIVATE pyEfis (bench dev, the bench's own panel config)
#        on Xvfb :26, and wind.py (truth on 49035, frames, the wind).
# stop:  all four, and wind.py sets the weather preset back to Clear.
# Nothing here touches the live fixgw, pyefis.service, display :0, their
# config trees or the bench lock.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "$1" in
start)
    [ -e /tmp/.X11-unix/X26 ] && { say "REFUSED: display :26 already exists"; exit 1; }
    rm -f "$D/STOP"
    # Not "python -m fixgw.server": that runs the setup twice and loads every
    # plugin twice (AER-8045).
    setsid sh -c "echo \$\$ > '$D/fixgw.pid'; cd '$D'; exec env PYTHONPATH='$D/fgw-br/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg/default.yaml'" \
        > "$D/fixgw.log" 2>&1 < /dev/null &
    setsid Xvfb :26 -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb.log" 2>&1 < /dev/null &
    echo $! > "$D/xvfb.pid"
    sleep 8
    alive "$D/fixgw.pid" || { say "fixgw did not start"; tail -5 "$D/fixgw.log"; sh "$0" stop; exit 1; }
    setsid sh -c "echo \$\$ > '$D/pyefis.pid'; cd '$D/pr'; exec env QT_QPA_PLATFORM=xcb DISPLAY=:26 PYTHONPATH='$D/pr/src' '$PY' pyEfis.py --config-file '$D/pcfg/default.yaml'" \
        > "$D/pyefis.log" 2>&1 < /dev/null &
    setsid sh -c "echo \$\$ > '$D/wind.pid'; cd '$D'; exec '$PY' '$D/wind.py' $(cat "$D/XP")" \
        > "$D/wind.out" 2>&1 < /dev/null &
    sleep 20
    for p in pyefis wind; do
        alive "$D/$p.pid" || { say "$p exited"; tail -5 "$D/$p.log" "$D/$p.out" 2>/dev/null; sh "$0" stop; exit 1; }
    done
    say "running: fixgw $(cat "$D/fixgw.pid"), pyEfis $(cat "$D/pyefis.pid"), wind.py $(cat "$D/wind.pid")"
    ;;
stop)
    touch "$D/STOP"
    sleep 3
    for p in wind pyefis xvfb fixgw; do
        if alive "$D/$p.pid"; then
            kill -TERM "$(cat "$D/$p.pid")" 2>/dev/null
            sleep 2
            alive "$D/$p.pid" && kill -KILL "$(cat "$D/$p.pid")" 2>/dev/null
        fi
        rm -f "$D/$p.pid"
    done
    say "stop: done; display :26 $([ -e /tmp/.X11-unix/X26 ] && echo 'STILL UP' || echo gone)"
    ;;
esac
