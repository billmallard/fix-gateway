#!/bin/sh
# PROV3 (AER-8923) on the Beelink: sh bench.sh claim|up|run|down
# claim: "free", or "held <issue> <repo>@<branch>" when another issue's staging
#        claim is live (bench-deploy lets the same owner restage over it, and
#        every AVIONICS run is the same owner, so this kit checks the issue).
# up:    the bench's own fixgw on dev with the change (29799e8b, fix-gateway#696
#        merged and its branch deleted): the routine deploy, nothing staged.
#        The bench's xplane.yaml and compute.yaml are unedited shipped copies,
#        so dev's replace them on restart.
# run:   hsi.py, detached; it writes DONE when it ends.
# down:  STOP; NAVSRC written back from initial.json (netfix retried 60 s);
#        bench-deploy --restore=fix-gateway, only over our own staging.
set -u
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
BR=aer-8923/navsrc-provider-table     # merged and deleted; kept for the record
FIX=29799e8b                          # fix-gateway#696 merged into dev
XP=10.110.10.167
DEPLOY="sh $D/bench-deploy.sh"
say() { echo "$(date -u +%FT%TZ) bench $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
head_now() { git -C "$HOME/src/fix-gateway" log -1 --format=%h; }
claim_state() {
    f=$HOME/.bench-claim
    [ -f "$f" ] || { echo free; return; }
    iss=$(sed -n 's/^issue=//p' "$f" | head -1)
    [ "$iss" = AER-8923 ] && { echo free; return; }
    echo "held $iss $(sed -n 's/^repo=//p' "$f" | head -1)@$(sed -n 's/^branch=//p' "$f" | head -1)"
}
case "$1" in
claim)
    claim_state
    ;;
up)
    rm -f "$D/STAGED_OK"
    # 2026-12-26 run 1: the bench fixgw already had $FIX (the nightly deploy)
    # while another issue held a pyEfis staging claim. Nothing to deploy then,
    # and a deploy would touch their staging: use the bench as it stands.
    if git -C "$HOME/src/fix-gateway" merge-base --is-ancestor "$FIX" HEAD 2>/dev/null; then
        say "up: fixgw at $(head_now) already has $FIX; nothing deployed; $(grep -c 'NAVSRC: \[sim/cockpit2/radios/actuators/HSI_source_select_pilot' "$HOME/makerplane/fixgw/config/connections/xplane.yaml") NAVSRC dataref_writes line in the live xplane.yaml; claim: $(claim_state)"
        echo dev > "$D/STAGED_OK"
        exit 0
    fi
    c=$(claim_state)
    [ "$c" = free ] || { say "up: bench claim $c: not staging"; exit 8; }
    say "up: fixgw at $(head_now); bringing the bench to dev (needs $FIX)"
    $DEPLOY --owner AVIONICS --issue AER-8923 > "$D/deploy-up.log" 2>&1
    rc=$?
    git -C "$HOME/src/fix-gateway" merge-base --is-ancestor "$FIX" HEAD 2>/dev/null \
        || { say "up: fixgw lacks $FIX after the deploy"; [ $rc -eq 0 ] && rc=1; }
    tail -15 "$D/deploy-up.log" | tee -a "$D/events.log"
    say "up: rc=$rc; fixgw at $(head_now); $(grep -c 'NAVSRC: \[sim/cockpit2/radios/actuators/HSI_source_select_pilot' "$HOME/makerplane/fixgw/config/connections/xplane.yaml") NAVSRC dataref_writes line in the live xplane.yaml"
    [ $rc -eq 0 ] || exit $rc
    echo dev > "$D/STAGED_OK"
    ;;
run)
    rm -f "$D/STOP" "$D/DONE" "$D/steps.jsonl" "$D/strip.csv" "$D/initial.json"
    setsid sh -c "echo \$\$ > '$D/hsi.pid'; cd '$D'; exec '$PY' '$D/hsi.py' --dir '$D' --xp $XP --fixgw $(head_now)" \
        > "$D/hsi.out" 2>&1 < /dev/null &
    sleep 3
    alive "$D/hsi.pid" || [ -f "$D/DONE" ] || { say "run: hsi.py exited"; tail -5 "$D/hsi.out"; exit 1; }
    say "run: hsi.py $(cat "$D/hsi.pid" 2>/dev/null)"
    ;;
down)
    touch "$D/STOP"
    if alive "$D/hsi.pid"; then kill -TERM "$(cat "$D/hsi.pid")"; sleep 2; fi
    if [ -s "$D/initial.json" ]; then
        python3 - "$D/initial.json" <<'PYEOF' 2>&1 | tee -a "$D/events.log"
import json, socket, sys, time
init = json.load(open(sys.argv[1]))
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
    if v is None:
        continue
    f.write(("@w%s;%s\n" % (k, v)).encode()); f.flush()
    print("restore", k, v, f.readline().decode().strip())
PYEOF
    fi
    # only our own staging is undone: a failed up (exit 8: another issue's
    # claim) must not restore over someone else's branch
    if [ -f "$D/STAGED_OK" ] && [ "$(cat "$D/STAGED_OK")" != dev ]; then
        $DEPLOY --restore=fix-gateway --owner AVIONICS --issue AER-8923 > "$D/deploy-down.log" 2>&1
        say "down: bench-deploy --restore=fix-gateway rc=$?; fixgw at $(head_now); $(grep 'heads now' "$D/deploy-down.log" | tail -1)"
        rm -f "$D/STAGED_OK"
    else
        rm -f "$D/STAGED_OK"
        say "down: nothing staged by this kit (dev is the bench's own); no --restore"
    fi
    say "down: fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service)"
    ;;
esac
