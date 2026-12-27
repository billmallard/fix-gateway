# AER-9149 (TESSCRS1) bench run on the Beelink.  sh session.sh start|stop
# start: refuse a sibling issue's live staging claim; stage this fix-gateway
#        branch with bench-deploy.sh --ref (pyEfis stays on dev, which has
#        NAVCRS1's nav_radio CRS box and its nav1-/nav2-crs-focus buttons).
#        Under the bench lock, back up the live connections/tessera.yaml and
#        cut its rail to the NAV page alone (no script can tap the rail),
#        restart fixgw then pyEfis, and run crs.py in the foreground, all
#        under one hold of the lock.
# stop:  restore tessera.yaml from the backup (cmp), then
#        bench-deploy.sh --restore=fix-gateway, which puts fixgw back on dev
#        and restarts it.
# Copied in shape from doc/evidence/aer-7760-tessera-nav-bench/session.sh.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
C=$HOME/makerplane/fixgw/config
T=$C/connections/tessera.yaml
SRC=$HOME/src/fix-gateway
EFIS=$HOME/src/pyEfis
BRANCH=aer-9149/tessera-nav-crs
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP" "$D/SEQ_DONE" "$D/STAGED" "$D/NOT_STAGED"
    held=$(sed -n 's/^issue=//p' "$HOME/.bench-claim" 2>/dev/null | head -1)
    if [ -n "$held" ] && [ "$held" != AER-9149 ]; then
        echo "claim=$held" > "$D/NOT_STAGED"
        say "start: NOT STAGED: $held holds the bench; the bench is untouched"
        exit 0
    fi
    sh "$D/bench-deploy.sh" --ref "fix-gateway=$BRANCH" --owner AVIONICS --issue AER-9149 > "$D/stage-fgw.out" 2>&1
    rc=$?
    if [ $rc -ne 0 ] || [ "$(git -C "$SRC" rev-parse --abbrev-ref HEAD)" != "$BRANCH" ]; then
        echo "fgw rc=$rc head=$(git -C "$SRC" rev-parse --abbrev-ref HEAD)" > "$D/NOT_STAGED"
        say "start: NOT STAGED (fix-gateway rc=$rc, on $(git -C "$SRC" rev-parse --abbrev-ref HEAD))"
        sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-9149 > "$D/restore-fgw.out" 2>&1
        exit 0
    fi
    git -C "$SRC" rev-parse HEAD > "$D/FGW_SHA"
    git -C "$EFIS" rev-parse HEAD > "$D/PYEFIS_SHA"
    touch "$D/STAGED"
    say "start: staged fix-gateway $BRANCH at $(cat "$D/FGW_SHA"), pyEfis $(git -C "$EFIS" rev-parse --abbrev-ref HEAD) at $(cat "$D/PYEFIS_SHA")"
    # The live page must be the branch's: fixgw refreshes an unedited shipped
    # file on start, and an edited one would hide the change.
    if ! cmp "$SRC/src/fixgw/config/tessera/nav.yaml" "$C/tessera/nav.yaml"; then
        say "start: live tessera/nav.yaml is not the branch's; stopping"
        exit 0
    fi
    mkdir -p "$D/backup"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        set -e
        cp -p "'"$T"'" "'"$D"'/backup/tessera.yaml"
        "'"$PY"'" "'"$D"'/pages.py" "'"$T"'" nav
        rm -f "'"$T"'"
        mv "'"$T"'.new" "'"$T"'"
        sudo -n systemctl restart fixgw.service 2>/dev/null || systemctl restart fixgw.service
        sleep 8
        systemctl --user restart pyefis.service
        sleep 25
        echo "$(date -u +%FT%TZ) start: rail cut to NAV; fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service)" >> "'"$D"'/session.log"
        date -u "+%F %T" > "'"$D"'/SINCE"
        # crs.py runs under the same hold of the lock, so no other run
        # restarts fixgw under it.
        FGW_SRC="'"$SRC"'/src" timeout 300 "'"$PY"'" "'"$D"'/crs.py" "'"$D"'" > "'"$D"'/crs.out" 2>&1
        echo "$(date -u +%FT%TZ) start: crs.py exit $?" >> "'"$D"'/session.log"
    '
    since=$(cat "$D/SINCE")
    journalctl --user -u pyefis.service --since "$since UTC" --no-pager 2>/dev/null \
        | grep -i 'focus\|CRS' | tail -40 > "$D/pyefis_focus.txt"
    ;;
stop)
    touch "$D/STOP"
    [ -e "$D/STAGED" ] || { say "stop: nothing was staged; nothing to restore"; exit 0; }
    if [ -e "$D/backup/tessera.yaml" ]; then
        flock -w 900 /tmp/pyefis-bench.lock sh -c '
            rm -f "'"$T"'"; cp -p "'"$D"'/backup/tessera.yaml" "'"$T"'"
            cmp "'"$D"'/backup/tessera.yaml" "'"$T"'" || echo "RESTORE MISMATCH tessera.yaml"
        ' | tee -a "$D/session.log"
        say "stop: tessera.yaml restored"
    fi
    sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-9149 > "$D/restore-fgw.out" 2>&1
    rc=$?
    say "stop: restore fix-gateway rc=$rc ($(git -C "$SRC" rev-parse --abbrev-ref HEAD) $(git -C "$SRC" rev-parse --short HEAD)), fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service), pages $(grep -c '^    - file:' "$T"); $(grep -c '"verdict": "PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"verdict": "FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
