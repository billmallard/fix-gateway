# AER-8921 (XPSTEER2) on the Beelink: sh bench.sh run [xps2 args] | down | dry
# run:  xps2.py, detached; it waits for GO (orchestrate.sh writes it).
# down: STOP; our own pids only (xps2.py and its private gateway); the bench
#       gateway's GPSSRC, NAVSRC and XFILL back from initial.json, retried for
#       60 s (a cancelled session restarts fixgw and netfix refuses for a
#       while); override_gps 0 three times, in case a kill left it set.
# dry:  the kit against fake_xps2.py on loopback, the bench gateway untouched.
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
    setsid sh -c "echo \$\$ > '$D/xps2.pid'; cd '$D'; exec '$PY' '$D/xps2.py' --dir '$D' --fgw '$D/fgw' --xp $XP $*" \
        > "$D/xps2.out" 2>&1 < /dev/null &
    sleep 5
    alive "$D/xps2.pid" || { say "run: xps2.py exited"; tail -5 "$D/xps2.out"; exit 1; }
    say "run: xps2.py $(cat "$D/xps2.pid")"
    ;;
down)
    touch "$D/STOP"
    sleep 3
    alive "$D/xps2.pid" && kill -TERM "$(cat "$D/xps2.pid")" && sleep 2
    if alive "$D/gateway.pid"; then kill -KILL "$(cat "$D/gateway.pid")"; say "down: private gateway $(cat "$D/gateway.pid") killed"; fi
    "$PY" -c "import socket,struct,sys; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
for _ in range(3): s.sendto(struct.pack('<4sxf500s',b'DREF',0.0,b'sim/operation/override/override_gps'),(sys.argv[1],49000))" "$XP"
    if [ -s "$D/initial.json" ]; then
        for k in GPSSRC NAVSRC XFILL; do
            v=$("$PY" -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$D/initial.json" $k)
            say "down: bench $k back to $v: $(nfx_write $k "$v")"
        done
        for k in GPSSRC NAVSRC XFILL; do say "down: bench now $(printf '@r%s\n' $k | timeout 5 nc -q 2 127.0.0.1 3490)"; done
    else
        say "down: no initial.json, the bench gateway was not touched"
    fi
    say "down: done"
    ;;
dry)
    W=$D/dryrun; rm -rf "$W"; mkdir -p "$W"
    setsid sh -c "echo \$\$ > '$W/fake.pid'; exec '$PY' '$D/fake_xps2.py'" > "$W/fake.out" 2>&1 < /dev/null &
    sleep 2
    timeout 400 "$PY" "$D/xps2.py" --dir "$W" --fgw "$D/fgw" --xp 127.0.0.1 --dry --no-bench --no-throttle > "$W/xps2.out" 2>&1 &
    P=$!
    n=0; until [ -f "$W/DONE" ] || [ $n -gt 360 ]; do sleep 1; n=$((n+1)); done
    touch "$W/STOP"; sleep 2; kill $P 2>/dev/null
    alive "$W/gateway.pid" && kill -KILL "$(cat "$W/gateway.pid")"
    kill "$(cat "$W/fake.pid")" 2>/dev/null
    grep STEP "$W/events.log"
    ;;
*) echo "usage: sh bench.sh run|down|dry"; exit 2;;
esac
