#!/bin/sh
# AER-8254 (FUELT2) sim_follow hooks.  sh session.sh start|stop [--dry]
# start: two PRIVATE fixgw, this branch (netfix 3594, udp_in 49044) and dev
#        (netfix 3595, udp_in 49045), each with a PRIVATE pyEfis on its own
#        Xvfb (:17 branch, :18 dev), then drive.py.
# stop:  stop drive.py, both pyEfis, both Xvfb and both fixgw.
# Nothing here touches the live fixgw, pyefis.service, display :0, their
# config trees or the bench lock.  --dry points everything at fake_xplane.py
# on 127.0.0.1:49047 instead of X-Plane.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
XP=10.110.10.167; XPPORT=49000
[ "$2" = "--dry" ] && { XP=127.0.0.1; XPPORT=49047; }

case "$1" in
start)
    say "start ($XP:$XPPORT): br $(cat "$D/fgw-br/REV") dev $(cat "$D/fgw-dev/REV") pyEfis $(cat "$D/pr/REV")"
    for s in br dev; do
        if alive "$D/fixgw-$s.pid"; then say "fixgw-$s already running; not starting"; exit 0; fi
    done
    for n in 17 18; do
        [ -e /tmp/.X11-unix/X$n ] && { say "REFUSED: display :$n already exists"; exit 0; }
    done
    rm -f "$D/STOP"
    if [ "$2" = "--dry" ]; then
        setsid sh -c "echo \$\$ > '$D/fake.pid'; exec '$PY' '$D/fake_xplane.py' --port 49047" \
            > "$D/fake.log" 2>&1 < /dev/null &
    fi
    for s in br dev; do
        sed -i "s/^    ipaddress: .*/    ipaddress: $XP/; s/^    udp_out: .*/    udp_out: $XPPORT/" \
            "$D/fcfg-$s/connections/xplane.yaml"
        # Not "python -m fixgw.server": that runs the setup twice and loads
        # every plugin twice.
        setsid sh -c "echo \$\$ > '$D/fixgw-$s.pid'; cd '$D'; exec env PYTHONPATH='$D/fgw-$s/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg-$s/default.yaml'" \
            > "$D/fixgw-$s.log" 2>&1 < /dev/null &
    done
    setsid Xvfb :17 -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb-br.log" 2>&1 < /dev/null &
    echo $! > "$D/xvfb-br.pid"
    setsid Xvfb :18 -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb-dev.log" 2>&1 < /dev/null &
    echo $! > "$D/xvfb-dev.pid"
    sleep 8
    for s in br dev; do
        if ! alive "$D/fixgw-$s.pid"; then
            say "fixgw-$s did not start; NOT driving"; tail -5 "$D/fixgw-$s.log" >> "$D/session.log"
            sh "$0" stop; exit 0
        fi
    done
    for s in br dev; do
        n=17; [ $s = dev ] && n=18
        setsid sh -c "echo \$\$ > '$D/pyefis-$s.pid'; cd '$D/pr'; exec env QT_QPA_PLATFORM=xcb DISPLAY=:$n PYTHONPATH='$D/pr/src' '$PY' pyEfis.py --config-file '$D/pcfg-$s/default.yaml'" \
            > "$D/pyefis-$s.log" 2>&1 < /dev/null &
    done
    sleep 30
    for s in br dev; do
        if ! alive "$D/pyefis-$s.pid"; then
            say "pyefis-$s exited; NOT driving"; tail -5 "$D/pyefis-$s.log" >> "$D/session.log"
            sh "$0" stop; exit 0
        fi
    done
    setsid sh -c "echo \$\$ > '$D/drive.pid'; exec '$PY' '$D/drive.py' '$D' --xp $XP --xp-port $XPPORT" \
        > "$D/drive.out" 2>&1 < /dev/null &
    sleep 1
    say "running: fixgw $(cat "$D/fixgw-br.pid")/$(cat "$D/fixgw-dev.pid"), pyEfis $(cat "$D/pyefis-br.pid")/$(cat "$D/pyefis-dev.pid"), drive $(cat "$D/drive.pid")"
    ;;
stop)
    touch "$D/STOP"
    sleep 4
    for p in drive pyefis-br pyefis-dev xvfb-br xvfb-dev fixgw-br fixgw-dev fake; do
        if alive "$D/$p.pid"; then
            kill -TERM "$(cat "$D/$p.pid")" 2>/dev/null
            sleep 3
            alive "$D/$p.pid" && kill -KILL "$(cat "$D/$p.pid")" 2>/dev/null
        fi
        [ -f "$D/$p.pid" ] && say "$p stopped: $(alive "$D/$p.pid" && echo NO || echo yes)"
        rm -f "$D/$p.pid"
    done
    say "stop: done; displays $([ -e /tmp/.X11-unix/X17 ] || [ -e /tmp/.X11-unix/X18 ] && echo 'STILL UP' || echo gone)"
    ;;
esac
