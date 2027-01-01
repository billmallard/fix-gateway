# AER-9097 (ATTWDOG1) on the Beelink: sh bench.sh run [attw args] | down | dry
# run:  attw.py, detached; it waits for GO (orchestrate.sh writes it).
# down: STOP; the kit's own pids only (attw.py and its private gateway); the
#       bench gateway's XFILL back from initial.json, retried for 60 s;
#       X-Plane's servos off and the three flight director overrides 0, in
#       case a kill left them set.
# dry:  the kit against fake_attw.py on loopback, the bench gateway untouched.
set -u
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
XP=$(cat "$D/XP" 2>/dev/null || echo 10.110.10.167)
say() { echo "$(date -u +%FT%TZ) bench $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
nfx_write() {   # key value -> the reply, retried for 60 s
    n=0
    while [ $n -lt 30 ]; do
        r=$(printf '@w%s;%s\n' "$1" "$2" | timeout 5 nc -q 2 127.0.0.1 3490 | head -1)
        case "$r" in "@w$1;"*) echo "$r"; return 0;; esac
        n=$((n+1)); sleep 2
    done
    echo "FAILED: $r"; return 1
}
case "${1:-}" in
run)
    shift
    rm -f "$D/STOP" "$D/READY" "$D/GO" "$D/DONE"
    setsid sh -c "echo \$\$ > '$D/attw.pid'; cd '$D'; exec '$PY' '$D/attw.py' --dir '$D' --fgw '$D/fgw' --xp $XP $*" \
        > "$D/attw.out" 2>&1 < /dev/null &
    sleep 5
    alive "$D/attw.pid" || { say "run: attw.py exited"; tail -5 "$D/attw.out"; exit 1; }
    say "run: attw.py $(cat "$D/attw.pid")"
    ;;
down)
    touch "$D/STOP"
    sleep 3
    alive "$D/attw.pid" && kill -TERM "$(cat "$D/attw.pid")" && sleep 2
    if alive "$D/gateway.pid"; then kill -KILL "$(cat "$D/gateway.pid")"; say "down: private gateway $(cat "$D/gateway.pid") killed"; fi
    "$PY" -c "import socket,struct,sys,time; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); a=(sys.argv[1],49000)
s.sendto(b'CMND\x00sim/autopilot/servos_fdir_off\x00',a)
for _ in range(3):
    for p in (b'override_flightdir',b'override_flightdir_ptch',b'override_flightdir_roll'):
        s.sendto(struct.pack('<4sxf500s',b'DREF',0.0,b'sim/operation/override/'+p),a)
    time.sleep(0.1)" "$XP"
    say "down: servos_fdir_off and the overrides 0 sent"
    if [ -s "$D/initial.json" ]; then
        v=$("$PY" -c "import json,sys; print(json.load(open(sys.argv[1]))['XFILL'])" "$D/initial.json")
        say "down: bench XFILL back to $v: $(nfx_write XFILL "$v")"
        say "down: bench now $(printf '@rXFILL\n' | timeout 5 nc -q 2 127.0.0.1 3490)"
    else
        say "down: no initial.json, the bench gateway was not touched"
    fi
    say "down: done"
    ;;
dry)
    W=$D/dryrun; rm -rf "$W"; mkdir -p "$W"
    setsid sh -c "echo \$\$ > '$W/fake.pid'; exec '$PY' '$D/fake_attw.py'" > "$W/fake.out" 2>&1 < /dev/null &
    sleep 2
    timeout 400 "$PY" "$D/attw.py" --dir "$W" --fgw "$D/fgw" --xp 127.0.0.1 --dry --no-bench --no-throttle > "$W/attw.out" 2>&1 &
    P=$!
    n=0; until [ -f "$W/DONE" ] || [ $n -gt 360 ]; do sleep 1; n=$((n+1)); done
    touch "$W/STOP"; sleep 2; kill $P 2>/dev/null
    alive "$W/gateway.pid" && kill -KILL "$(cat "$W/gateway.pid")"
    kill "$(cat "$W/fake.pid")" 2>/dev/null
    grep STEP "$W/events.log"
    ;;
*) echo "usage: sh bench.sh run|down|dry"; exit 2;;
esac
