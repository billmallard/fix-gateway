#!/bin/sh
# AER-8475 (XPDR2): sh session.sh start|stop, the sim_follow.py hooks.
# start: a PRIVATE fixgw from this branch (netfix 3597, X-Plane replies on
#        49041) with only netfix, compute (xpdr_special), the xplane
#        plugin's xpdr adapter and the Tessera plugin on the NAV page; then
#        xpdr2.py (truth on 49042), which holds the scripted panel the
#        Tessera plugin talks to.
# stop:  STOP marker, then xpdr2.py (which puts the transponder back) and
#        the private gateway.
# Nothing here touches the live fixgw, pyefis.service, display :0, the real
# Tessera panel, their config trees or the bench lock.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "$1" in
start)
    rm -f "$D/STOP" "$D/FINISHED"
    # Not "python -m fixgw.server": that runs the setup twice (AER-8045).
    setsid sh -c "echo \$\$ > '$D/fixgw.pid'; cd '$D'; exec env -u INVOCATION_ID PYTHONPATH='$D/fgw-br/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$D/fcfg/default.yaml' -v" \
        > "$D/gateway.log" 2>&1 < /dev/null &
    sleep 6
    alive "$D/fixgw.pid" || { say "start: private gateway died: $(tail -3 "$D/gateway.log" | tr '\n' ' ')"; exit 1; }
    # env.sh, if present, sets SETTLE_S and HEALTH for this session.
    [ -f "$D/env.sh" ] && . "$D/env.sh" && export SETTLE_S HEALTH
    setsid sh -c "echo \$\$ > '$D/xpdr2.pid'; cd '$D'; exec env PYTHONPATH='$D/fgw-br/src:$D/fgw-br' '$PY' '$D/xpdr2.py' '$D' $(cat "$D/XP")" \
        > "$D/xpdr2.out" 2>&1 < /dev/null &
    sleep 1
    say "start: fixgw $(cat "$D/fixgw.pid") ($(cat "$D/fgw-br/REV")), xpdr2.py $(cat "$D/xpdr2.pid"), X-Plane $(cat "$D/XP")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 15 ] && alive "$D/xpdr2.pid"; do sleep 1; i=$((i + 1)); done
    alive "$D/xpdr2.pid" && kill -TERM "$(cat "$D/xpdr2.pid")" && say "stop: xpdr2.py killed"
    if alive "$D/fixgw.pid"; then
        kill -TERM "$(cat "$D/fixgw.pid")"
        i=0
        while [ $i -lt 10 ] && alive "$D/fixgw.pid"; do sleep 1; i=$((i + 1)); done
        alive "$D/fixgw.pid" && kill -KILL "$(cat "$D/fixgw.pid")" && say "stop: gateway killed"
    fi
    say "stop: $(grep -c '"PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
