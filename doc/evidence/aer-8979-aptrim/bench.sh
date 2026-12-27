#!/bin/sh
# APTRIM1 (AER-8979) on the Beelink, after XPNAV1's kit: sh bench.sh claim|up|run|down
# claim: "free", or "held <issue> <repo>@<branch>" when another issue's staging
#        claim is live (bench-deploy lets the same owner restage over it, and
#        every AVIONICS run is the same owner, so this kit checks the issue).
# up:    the Tessera's AUTOPILOT page first (AD_PRESS is page-relative), the
#        overlay and flightplan_state.json backed up first; then this branch
#        (STAGE_REF, "fix-gateway=aer-8979/...") staged on the bench gateway.
#        Its unedited cas.yaml and database files refresh at the restart.
# run:   drive.py, detached; it waits for GO.
# down:  STOP drive.py; bench-deploy --restore=fix-gateway, only if this kit
#        staged; the overlay and the plan state put back (cmp); fixgw and
#        pyEfis restarted.
set -u
D=$(cd "$(dirname "$0")" && pwd)
PY=$HOME/pyefis-venv/bin/python
C=$HOME/makerplane/fixgw/config
T=$C/connections/tessera.yaml.custom
S=$C/flightplan_state.json
DEPLOY="sh $D/bench-deploy.sh"
say() { echo "$(date -u +%FT%TZ) bench $*" | tee -a "$D/events.log"; }
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
claim_state() {
    f=$HOME/.bench-claim
    [ -f "$f" ] || { echo free; return; }
    iss=$(sed -n 's/^issue=//p' "$f" | head -1)
    [ "$iss" = AER-8979 ] && { echo free; return; }
    # A claim of this owner's on another repo, listed in KEEP_CLAIM (one
    # issue id): staging fix-gateway leaves that repo's checkout alone, and
    # down puts the claim file back as it was.
    [ -s "$D/KEEP_CLAIM" ] && [ "$iss" = "$(cat "$D/KEEP_CLAIM")" ] \
        && [ "$(sed -n 's/^repo=//p' "$f" | head -1)" != fix-gateway ] && { echo free; return; }
    echo "held $iss $(sed -n 's/^repo=//p' "$f" | head -1)@$(sed -n 's/^branch=//p' "$f" | head -1)"
}
case "$1" in
claim)
    claim_state
    ;;
up)
    rm -f "$D/STAGED_OK"
    c=$(claim_state)
    [ "$c" = free ] || { say "up: bench claim $c: not staging"; exit 8; }
    [ -s "$D/STAGE_REF" ] || { say "up: no STAGE_REF"; exit 1; }
    if [ -f "$HOME/.bench-claim" ] && [ ! -f "$D/claim.saved" ]; then
        cp -p "$HOME/.bench-claim" "$D/claim.saved"
        say "up: kept claim saved: $(tr '\n' ' ' < "$D/claim.saved")"
    fi
    flock -w 900 /tmp/pyefis-bench.lock sh -c "
        [ -f '$D/tessera.yaml.custom.bak' ] || cp -p '$T' '$D/tessera.yaml.custom.bak'
        [ -f '$D/flightplan_state.json.bak' ] || cp -p '$S' '$D/flightplan_state.json.bak'
        rm -f '$T'
        { cat '$D/tessera.yaml.custom.bak'; printf '  pages:\n    - file: tessera/autopilot.yaml\n'; } > '$T'
        cat '$T'
    " || { say "up: no bench lock"; exit 7; }
    say "up: overlay written; staging $(cat "$D/STAGE_REF")"
    $DEPLOY --ref "$(cat "$D/STAGE_REF")" --owner AVIONICS --issue AER-8979 > "$D/deploy-up.log" 2>&1
    rc=$?
    tail -15 "$D/deploy-up.log" | tee -a "$D/events.log"
    say "up: rc=$rc; fixgw at $(git -C "$HOME/src/fix-gateway" log -1 --format=%h)"
    # bench-deploy wrote its claim even if the restart then failed: down
    # restores whatever this kit asked for.
    cat "$D/STAGE_REF" > "$D/STAGED_ASKED"
    [ $rc -eq 0 ] || exit $rc
    cat "$D/STAGE_REF" > "$D/STAGED_OK"
    ;;
run)
    rm -f "$D/run/STOP" "$D/run/READY" "$D/run/GO" "$D/run/DONE" "$D/run/FAILED"
    mkdir -p "$D/run"
    setsid sh -c "echo \$\$ > '$D/drive.pid'; cd '$D'; exec '$PY' '$D/drive.py' '$D/run' --go-file '$D/run/GO' \$(cat '$D/DRIVE_ARGS' 2>/dev/null)" \
        > "$D/drive.out" 2>&1 < /dev/null &
    sleep 5
    alive "$D/drive.pid" || { say "run: drive.py exited"; tail -5 "$D/drive.out"; exit 1; }
    say "run: drive.py $(cat "$D/drive.pid")"
    ;;
down)
    mkdir -p "$D/run"; touch "$D/run/STOP"
    sleep 3
    if alive "$D/drive.pid"; then kill -TERM "$(cat "$D/drive.pid")"; sleep 2; fi
    if [ -f "$D/STAGED_ASKED" ]; then
        $DEPLOY --restore=fix-gateway --owner AVIONICS --issue AER-8979 > "$D/deploy-down.log" 2>&1
        say "down: bench-deploy --restore=fix-gateway rc=$?; fixgw at $(git -C "$HOME/src/fix-gateway" log -1 --format=%h)"
        grep -A6 "heads now" "$D/deploy-down.log" | tee -a "$D/events.log"
        rm -f "$D/STAGED_OK" "$D/STAGED_ASKED"
        if [ -f "$D/claim.saved" ] && [ ! -f "$HOME/.bench-claim" ]; then
            cp -p "$D/claim.saved" "$HOME/.bench-claim"
            cmp "$D/claim.saved" "$HOME/.bench-claim" && say "down: the kept claim is back: $(tr '\n' ' ' < "$HOME/.bench-claim")"
            mv "$D/claim.saved" "$D/claim.saved.used"
        fi
    else
        say "down: nothing staged by this kit; no --restore"
    fi
    if [ -f "$D/tessera.yaml.custom.bak" ]; then
        flock -w 900 /tmp/pyefis-bench.lock sh -c "
            sudo -n systemctl stop fixgw.service
            rm -f '$T'; cp -p '$D/tessera.yaml.custom.bak' '$T'
            rm -f '$S'; cp -p '$D/flightplan_state.json.bak' '$S'
            cmp '$D/tessera.yaml.custom.bak' '$T' && cmp '$D/flightplan_state.json.bak' '$S' && echo restored-both
            sudo -n systemctl start fixgw.service; sleep 8
            systemctl --user restart pyefis.service; sleep 20
        " 2>&1 | tee -a "$D/events.log"
        mv "$D/tessera.yaml.custom.bak" "$D/tessera.yaml.custom.bak.used"
        mv "$D/flightplan_state.json.bak" "$D/flightplan_state.json.bak.used"
    fi
    say "down: fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service)"
    ;;
esac
