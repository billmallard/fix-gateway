#!/bin/sh
# AER-8758 (XPNAV1) on the Beelink: sh bench.sh claim|up|run|down|up-private|down-private
# claim: "free", or "held <issue> <repo>@<branch>" when another issue's staging
#       claim is live (bench-deploy lets the same owner restage over it, and
#       every AVIONICS run is the same owner, so this kit checks the issue).
# up:   the bench's own fixgw on dev with the fix (96165edf, fix-gateway#668;
#       the routine deploy if it is older; nothing is staged),
#       with the Tessera's autopilot page first: the overlay's pages list
#       replaces the shipped one, so the page a restarted fixgw opens on is the
#       one the presses are for (AD_PRESS is page-relative). The overlay and
#       flightplan_state.json are backed up first.
# run:  nav1.py, detached (it waits for GO).
# up-private / down-private: the fallback while another issue holds the
#       bench: a private gateway from fgw/ (the branch) against the live
#       X-Plane, netfix 3598; the bench gateway untouched but for NAVSRC 2, so
#       its XPHSISRC write agrees on the HSI source (put back by down-private).
#       Its plan is empty (FPLSTATE 0), so its own steering stays off.
# down: STOP nav1.py; GPSSRC, NAVSRC and XFILL written back from initial.json;
#       bench-deploy --restore=fix-gateway; the overlay and the plan state put
#       back (cmp), fixgw and pyEfis restarted.
set -u
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
C=$HOME/makerplane/fixgw/config
T=$C/connections/tessera.yaml.custom
S=$C/flightplan_state.json
BR=aer-8758/xpnav1-steer-nav     # merged and deleted; kept for the record
FIX=96165edf                       # fix-gateway#668 merged into dev
DEPLOY="sh $D/bench-deploy.sh"
say() { echo "$(date -u +%FT%TZ) bench $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
tessera_page() {
    printf '@xstatus\n' | timeout 5 nc -q 2 127.0.0.1 3490 | python3 -c '
import json, sys
r = sys.stdin.readline()
t = json.loads(r[len("@xstatus;"):]).get("Connection: tessera", {})
print(t.get("Page"), t.get("Connected"))'
}
claim_state() {
    f=$HOME/.bench-claim
    [ -f "$f" ] || { echo free; return; }
    iss=$(sed -n 's/^issue=//p' "$f" | head -1)
    [ "$iss" = AER-8758 ] && { echo free; return; }
    echo "held $iss $(sed -n 's/^repo=//p' "$f" | head -1)@$(sed -n 's/^branch=//p' "$f" | head -1)"
}
nfx_write() {
    python3 -c "import socket,sys; s=socket.create_connection(('127.0.0.1', 3490), 5); f=s.makefile('rwb')
f.write(('@w%s;%s\\n' % (sys.argv[1], sys.argv[2])).encode()); f.flush(); print(f.readline().decode().strip())" "$1" "$2"
}
case "$1" in
claim)
    claim_state
    ;;
up)
    rm -f "$D/STAGED_OK"
    c=$(claim_state)
    [ "$c" = free ] || { say "up: bench claim $c: not staging"; exit 8; }
    flock -w 900 /tmp/pyefis-bench.lock sh -c "
        [ -f '$D/tessera.yaml.custom.bak' ] || cp -p '$T' '$D/tessera.yaml.custom.bak'
        [ -f '$D/flightplan_state.json.bak' ] || cp -p '$S' '$D/flightplan_state.json.bak'
        rm -f '$T'
        cat > '$T' <<'EOF'
# AER-8758 (XPNAV1) sim session ONLY: the autopilot page first. bench.sh down
# puts the backup back (bench-scratch/aer8758/tessera.yaml.custom.bak).
tessera:
  port: /dev/tessera  # AER-6622: udev rule 70-tessera.rules (bench-only)
  pages:
    - file: tessera/autopilot.yaml
EOF
    " || { say "up: no bench lock"; exit 7; }
    # The fix merged into dev as $FIX (fix-gateway#668), and its branch is
    # gone: the routine deploy brings dev; nothing is staged. A restart is
    # still needed for the overlay, so a fixgw that already has the fix is
    # restarted in place.
    if [ -s "$D/STAGE_REF" ]; then
        # run 7 (2026-12-25): the TO/FROM follow-up branch, staged on the
        # bench fixgw; down restores it (STAGED_OK is not "dev")
        say "up: overlay written; staging $(cat "$D/STAGE_REF")"
        $DEPLOY --ref "$(cat "$D/STAGE_REF")" --owner AVIONICS --issue AER-8758 > "$D/deploy-up.log" 2>&1
        rc=$?
        tail -15 "$D/deploy-up.log" | tee -a "$D/events.log"
        if [ $rc -eq 0 ]; then
            say "up: rc=0; fixgw at $(git -C "$HOME/src/fix-gateway" log -1 --format=%h); tessera $(tessera_page)"
            cat "$D/STAGE_REF" > "$D/STAGED_OK"
            exit 0
        fi
        exit $rc
    elif git -C "$HOME/src/fix-gateway" merge-base --is-ancestor "$FIX" HEAD 2>/dev/null; then
        say "up: overlay written; fixgw already has $FIX: restarting it"
        flock -w 900 /tmp/pyefis-bench.lock sh -c "sudo -n systemctl restart fixgw.service; sleep 8; systemctl --user restart pyefis.service; sleep 20"
        rc=0
    else
        say "up: overlay written; bringing the bench to dev (needs $FIX)"
        $DEPLOY --owner AVIONICS --issue AER-8758 > "$D/deploy-up.log" 2>&1
        rc=$?
        tail -15 "$D/deploy-up.log" | tee -a "$D/events.log"
    fi
    if ! git -C "$HOME/src/fix-gateway" merge-base --is-ancestor "$FIX" HEAD 2>/dev/null; then
        say "up: fixgw lacks $FIX after the deploy"
        [ $rc -eq 0 ] && rc=1
    fi
    say "up: rc=$rc; fixgw at $(git -C "$HOME/src/fix-gateway" log -1 --format=%h); tessera $(tessera_page)"
    [ $rc -eq 0 ] || exit $rc
    echo dev > "$D/STAGED_OK"
    ;;
up-private)
    W=$D/private
    rm -rf "$W"; mkdir -p "$W"
    cp -r "$D/fgw/src/fixgw/config" "$W/config"
    cp "$D/dry/preferences.yaml.custom" "$D/dry/dry_netfix.yaml" "$W/config/" 2>/dev/null
    mv "$W/config/dry_netfix.yaml" "$W/config/connections/"
    sed "s/ipaddress: 127.0.0.1/ipaddress: $(cat "$D/XP")/; s/udp_in: 49121/udp_in: 49123/; s/udp_out: 49120/udp_out: 49000/" \
        "$D/dry/dry_xplane.yaml" > "$W/config/connections/dry_xplane.yaml"
    rm -f "$W/config/flightplan_state.json"
    printf '@rNAVSRC\n' | timeout 5 nc -q 2 127.0.0.1 3490 | cut -d';' -f2 > "$D/bench_navsrc.txt"
    say "up-private: bench NAVSRC was $(cat "$D/bench_navsrc.txt"): $(nfx_write NAVSRC 2)"
    cd "$W"
    setsid sh -c "echo \$\$ > '$D/gateway.pid'; exec env -u INVOCATION_ID PYTHONPATH='$D/fgw/src' '$PY' -c 'import sys; from fixgw.server import main; sys.exit(main())' --config-file '$W/config/default.yaml'" \
        > "$W/gateway.log" 2>&1 < /dev/null &
    sleep 8
    alive "$D/gateway.pid" || { say "up-private: gateway died: $(tail -3 "$W/gateway.log" | tr '\n' ' ')"; exit 1; }
    say "up-private: private gateway $(cat "$D/gateway.pid") at $(cat "$D/FGW_SHA"), X-Plane $(cat "$D/XP"):49000"
    echo private > "$D/STAGED_OK"
    ;;
down-private)
    touch "$D/STOP"
    sleep 3
    if alive "$D/nav1.pid"; then kill -TERM "$(cat "$D/nav1.pid")"; sleep 2; fi
    if alive "$D/gateway.pid"; then kill -TERM "$(cat "$D/gateway.pid")"; sleep 5; fi
    alive "$D/gateway.pid" && kill -KILL "$(cat "$D/gateway.pid")"
    # the private gateway's steering is gone with it: clear the flag it may have left
    "$PY" -c "import socket,struct,sys; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
for _ in range(3): s.sendto(struct.pack('<4sxf500s',b'DREF',0.0,b'sim/operation/override/override_gps'),(sys.argv[1],49000))" "$(cat "$D/XP")"
    [ -s "$D/bench_navsrc.txt" ] && say "down-private: bench NAVSRC back to $(cat "$D/bench_navsrc.txt"): $(nfx_write NAVSRC "$(cat "$D/bench_navsrc.txt")")"
    rm -f "$D/STAGED_OK"
    say "down-private: done"
    ;;
run)
    rm -f "$D/STOP" "$D/READY" "$D/GO" "$D/DONE"
    setsid sh -c "echo \$\$ > '$D/nav1.pid'; cd '$D'; exec '$PY' '$D/nav1.py' --dir '$D' --xp $(cat "$D/XP") $2" \
        > "$D/nav1.out" 2>&1 < /dev/null &
    sleep 5
    alive "$D/nav1.pid" || { say "run: nav1.py exited"; tail -5 "$D/nav1.out"; exit 1; }
    say "run: nav1.py $(cat "$D/nav1.pid")"
    ;;
down)
    touch "$D/STOP"
    sleep 3
    if alive "$D/nav1.pid"; then kill -TERM "$(cat "$D/nav1.pid")"; sleep 2; fi
    if [ -s "$D/initial.json" ]; then
        python3 - "$D/initial.json" <<'EOF'
import json, socket, sys, time
init = json.load(open(sys.argv[1]))
# runs 4 and 5 (2026-12-25): refused here, fixgw restarting after the cancel
# (sitlbench takes the bench back when no session flies), so retry for 60 s
for i in range(30):
    try:
        s = socket.create_connection(("127.0.0.1", 3490), 5)
        break
    except OSError as e:
        print("restore: netfix", e, "retry")
        time.sleep(2)
else:
    sys.exit("restore: netfix never answered")
f = s.makefile("rwb")
for k, v in init.items():
    if v.startswith("ERR"):
        continue
    f.write(("@w%s;%s\n" % (k, v)).encode()); f.flush()
    print("restore", k, v, f.readline().decode().strip())
EOF
    fi
    # only our own staging is undone: a failed up (exit 8: another agent's
    # claim) must not restore over someone else's branch
    if [ -f "$D/STAGED_OK" ] && [ "$(cat "$D/STAGED_OK")" != dev ]; then
        $DEPLOY --restore=fix-gateway --owner AVIONICS --issue AER-8758 > "$D/deploy-down.log" 2>&1
        say "down: bench-deploy --restore=fix-gateway rc=$?; fixgw at $(git -C "$HOME/src/fix-gateway" log -1 --format=%h)"
        rm -f "$D/STAGED_OK"
    else
        say "down: nothing staged by this kit; no --restore"
    fi
    flock -w 900 /tmp/pyefis-bench.lock sh -c "
        sudo -n systemctl stop fixgw.service
        rm -f '$T'; cp -p '$D/tessera.yaml.custom.bak' '$T'
        rm -f '$S'; cp -p '$D/flightplan_state.json.bak' '$S'
        cmp '$D/tessera.yaml.custom.bak' '$T' && cmp '$D/flightplan_state.json.bak' '$S' && echo restored-both
        sudo -n systemctl start fixgw.service; sleep 8
        systemctl --user restart pyefis.service; sleep 20
    " 2>&1 | tee -a "$D/events.log"
    say "down: fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service), tessera $(tessera_page)"
    ;;
esac
