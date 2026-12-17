#!/bin/sh
# AER-8255 (NOLEG1): sh session.sh start|stop
# start: two PRIVATE fixgw, this branch (netfix 3598) and dev (netfix 3599),
#        each with a PRIVATE pyEfis on its own Xvfb (:23 branch, :24 dev).
# stop:  both pyEfis, both Xvfb and both fixgw.
# Nothing here touches the live fixgw, pyefis.service, display :0, their
# config trees or the bench lock.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "$1" in
start)
    for n in 23 24; do
        [ -e /tmp/.X11-unix/X$n ] && { say "REFUSED: display :$n already exists"; exit 1; }
    done
    for s in br dev; do
        setsid sh -c "echo \$\$ > '$D/fixgw-$s.pid'; cd '$D'; exec env PYTHONPATH='$D/fgw-$s/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg-$s/default.yaml'" \
            > "$D/fixgw-$s.log" 2>&1 < /dev/null &
    done
    setsid Xvfb :23 -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb-br.log" 2>&1 < /dev/null &
    echo $! > "$D/xvfb-br.pid"
    setsid Xvfb :24 -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb-dev.log" 2>&1 < /dev/null &
    echo $! > "$D/xvfb-dev.pid"
    sleep 8
    for s in br dev; do
        alive "$D/fixgw-$s.pid" || { say "fixgw-$s did not start"; tail -5 "$D/fixgw-$s.log"; sh "$0" stop; exit 1; }
    done
    for s in br dev; do
        n=23; [ $s = dev ] && n=24
        setsid sh -c "echo \$\$ > '$D/pyefis-$s.pid'; cd '$D/pr'; exec env QT_QPA_PLATFORM=xcb DISPLAY=:$n PYTHONPATH='$D/pr/src' '$PY' pyEfis.py --config-file '$D/pcfg-$s/default.yaml'" \
            > "$D/pyefis-$s.log" 2>&1 < /dev/null &
    done
    sleep 30
    for s in br dev; do
        alive "$D/pyefis-$s.pid" || { say "pyefis-$s exited"; tail -5 "$D/pyefis-$s.log"; sh "$0" stop; exit 1; }
    done
    say "running: fixgw $(cat "$D/fixgw-br.pid")/$(cat "$D/fixgw-dev.pid"), pyEfis $(cat "$D/pyefis-br.pid")/$(cat "$D/pyefis-dev.pid")"
    ;;
stop)
    for p in pyefis-br pyefis-dev xvfb-br xvfb-dev fixgw-br fixgw-dev; do
        if alive "$D/$p.pid"; then
            kill -TERM "$(cat "$D/$p.pid")" 2>/dev/null
            sleep 2
            alive "$D/$p.pid" && kill -KILL "$(cat "$D/$p.pid")" 2>/dev/null
        fi
        rm -f "$D/$p.pid"
    done
    say "stop: done; displays $([ -e /tmp/.X11-unix/X23 ] || [ -e /tmp/.X11-unix/X24 ] && echo 'STILL UP' || echo gone)"
    ;;
esac
