# AER-8181 (APDISC1) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: run gateway.py (this fix-gateway branch: database, xplane plugin with
#        the autopilot adapter and BTN30 as the disconnect switch's stand-in,
#        udp_in 49033, netfix on 127.0.0.1:3491) and drive.py (the pilot:
#        disconnects and the key log), detached. The bench's own fixgw, its
#        config, its checkouts and pyEfis are not touched and nothing
#        restarts. Only the sim's autopilot servos and its rel_otto failure
#        are driven.
# stop:  ask both to stop, clear the failure again, then kill what lingers.
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
XP=${XP:-10.110.10.167}
XP_PORT=${XP_PORT:-49000}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }

case "$1" in
start)
    rm -f "$D/out/STOP"
    mkdir -p "$D/out"
    setsid sh -c "echo \$\$ > '$D/gateway.pid'; exec $PY '$D/gateway.py' '$D/fgw' '$D/out' --xp $XP --xp-port $XP_PORT --max-s 1800" \
        > "$D/gateway.out" 2>&1 < /dev/null &
    sleep 4
    setsid sh -c "echo \$\$ > '$D/drive.pid'; exec $PY '$D/drive.py' '$D/out' --xp $XP --xp-port $XP_PORT" \
        > "$D/drive.out" 2>&1 < /dev/null &
    sleep 2
    say "start: gateway pid $(cat "$D/gateway.pid") fix-gateway $(cat "$D/fgw/HEAD_SHA"); drive pid $(cat "$D/drive.pid")"
    ;;
stop)
    touch "$D/out/STOP"
    for p in drive gateway; do
        i=0
        while [ $i -lt 20 ] && kill -0 "$(cat "$D/$p.pid")" 2>/dev/null; do
            sleep 1; i=$((i + 1))
        done
        if kill -0 "$(cat "$D/$p.pid")" 2>/dev/null; then
            kill -TERM "$(cat "$D/$p.pid")"
            say "stop: $p did not stop in 20 s; killed"
        else
            say "stop: $p stopped by itself"
        fi
    done
    # The failure is X-Plane's, and X-Plane quits after the session; clear
    # it anyway in case the driver stopped between failing and clearing.
    $PY -c "import socket,struct; socket.socket(socket.AF_INET,socket.SOCK_DGRAM).sendto(struct.pack('<4sxf500s',b'DREF',0.0,b'sim/operation/failures/rel_otto'),('$XP',$XP_PORT))"
    grep -E "PASS|FAIL" "$D/out/drive.log" | while read -r l; do say "drive: $l"; done
    ;;
esac
