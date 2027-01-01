#!/bin/sh
# AER-8763: sh session.sh start|stop <shipped|driven>
# One PRIVATE fixgw from this branch's archive. Nothing here touches the
# live fixgw, pyefis.service, their config trees or the bench lock.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
s=$2
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "$1" in
start)
    setsid sh -c "echo \$\$ > '$D/fixgw-$s.pid'; cd '$D'; exec env PYTHONPATH='$D/fgw/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg-$s/default.yaml'" \
        > "$D/fixgw-$s.log" 2>&1 < /dev/null &
    sleep 3
    alive "$D/fixgw-$s.pid" || { say "fixgw-$s did not start"; tail -5 "$D/fixgw-$s.log"; exit 1; }
    say "running: fixgw-$s $(cat "$D/fixgw-$s.pid") rev $(cat "$D/fgw/REV")"
    ;;
stop)
    if alive "$D/fixgw-$s.pid"; then
        kill -TERM "$(cat "$D/fixgw-$s.pid")" 2>/dev/null
        sleep 2
        alive "$D/fixgw-$s.pid" && kill -KILL "$(cat "$D/fixgw-$s.pid")" 2>/dev/null
    fi
    rm -f "$D/fixgw-$s.pid"
    say "stop: fixgw-$s done"
    ;;
esac
