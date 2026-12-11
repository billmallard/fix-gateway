# AER-7760 (NAVR2) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: stage pyEfis's bench stack (the AER-7591 nav_radio and this issue's
#        nav-standby-focus buttons) and this fix-gateway branch with
#        bench-deploy.sh --ref (it refuses, exit 8, if another agent's
#        staging claim is live: then nothing more is touched and the run
#        records NOT_STAGED).  Under the bench lock, back up the live
#        connections/tessera.yaml, xplane.yaml, pyEfis's RADIO screen and
#        bindings; put the branch's shipped seven-page rail in the live
#        connection (the bench keeps its port line), restart fixgw and record
#        that it loads (RAIL.txt); then cut the rail to the NAV page
#        alone (no script can tap the rail); make sure X-Plane's NAV adapter
#        is on; put two nav_radio instruments on the RADIO screen; add a
#        bench-only pyEfis binding TSBTN135 -> show screen RADIO.  Restart
#        fixgw and pyEfis, then run navr2.py detached.
# stop:  STOP marker, end navr2.py, restore the four files from the backup
#        (cmp), then bench-deploy.sh --restore=fix-gateway and
#        --restore=pyEfis, which put both back on dev and restart them.
# DRY=1 sh session.sh start: the same, with navr2.py's dry run (no X-Plane).
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
C=$HOME/makerplane/fixgw/config
X=$C/connections/xplane.yaml
P=$HOME/makerplane/pyefis/config/databindings/default.yaml
R=$HOME/makerplane/pyefis/config/screens/radio.yaml
SRC=$HOME/src/fix-gateway
EFIS=$HOME/src/pyEfis
BRANCH=aer-7760/navr2-nav-page
STACK=aer-7760/bench-nav-stack
XP=$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$X" | head -1)
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
restart() {
    sudo -n systemctl restart fixgw.service 2>/dev/null || systemctl restart fixgw.service
    sleep 8
    systemctl --user restart pyefis.service
    sleep 25
    say "$1: fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service)"
}
xstatus() {
    timeout 10 "$PY" -c '
import socket
s = socket.create_connection(("127.0.0.1", 3490), 5)
f = s.makefile("rb")
s.sendall(b"@xstatus\n")
r = ""
while not r.startswith("@xstatus"):
    r = f.readline().decode(errors="replace").strip()
print(r[len("@xstatus;"):])
' 2>/dev/null
}
case "$1" in
start)
    rm -f "$D/STOP" "$D/SEQ_DONE" "$D/STAGED" "$D/NOT_STAGED"
    # bench-deploy lets an owner restage over its own claim, and every
    # AVIONICS run shares the owner name, so a sibling issue's live claim must
    # be refused here.  A claim on a branch gone upstream is dead (its PR
    # merged), as bench-deploy itself judges.
    held=$(sed -n 's/^issue=//p' "$HOME/.bench-claim" 2>/dev/null | head -1)
    held_repo=$(sed -n 's/^repo=//p' "$HOME/.bench-claim" 2>/dev/null | head -1)
    held_branch=$(sed -n 's/^branch=//p' "$HOME/.bench-claim" 2>/dev/null | head -1)
    case "$held_repo" in fix-gateway) held_src=$SRC ;; *) held_src=$EFIS ;; esac
    if [ -n "$held" ] && [ "$held" != AER-7760 ] && \
       git -C "$held_src" ls-remote --exit-code origin "refs/heads/$held_branch" > /dev/null 2>&1; then
        echo "claim=$held repo=$held_repo branch=$held_branch" > "$D/NOT_STAGED"
        say "start: NOT STAGED: $held holds the bench ($held_repo@$held_branch); the bench is untouched"
        exit 0
    fi
    sh "$D/bench-deploy.sh" --ref "pyEfis=$STACK" --owner AVIONICS --issue AER-7760 > "$D/stage-pyefis.out" 2>&1
    rc=$?
    if [ $rc -ne 0 ] || [ "$(git -C "$EFIS" rev-parse --abbrev-ref HEAD)" != "$STACK" ]; then
        echo "pyefis rc=$rc head=$(git -C "$EFIS" rev-parse --abbrev-ref HEAD)" > "$D/NOT_STAGED"
        say "start: NOT STAGED (pyEfis rc=$rc, on $(git -C "$EFIS" rev-parse --abbrev-ref HEAD))"
        sh "$D/bench-deploy.sh" --restore=pyEfis --owner AVIONICS --issue AER-7760 > "$D/restore-pyefis.out" 2>&1
        exit 0
    fi
    sh "$D/bench-deploy.sh" --ref "fix-gateway=$BRANCH" --owner AVIONICS --issue AER-7760 > "$D/stage-fgw.out" 2>&1
    rc=$?
    if [ $rc -ne 0 ] || [ "$(git -C "$SRC" rev-parse --abbrev-ref HEAD)" != "$BRANCH" ]; then
        echo "fgw rc=$rc head=$(git -C "$SRC" rev-parse --abbrev-ref HEAD)" > "$D/NOT_STAGED"
        say "start: NOT STAGED (fix-gateway rc=$rc, on $(git -C "$SRC" rev-parse --abbrev-ref HEAD)); putting pyEfis back"
        sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-7760 > "$D/restore-fgw.out" 2>&1
        sh "$D/bench-deploy.sh" --restore=pyEfis --owner AVIONICS --issue AER-7760 > "$D/restore-pyefis.out" 2>&1
        exit 0
    fi
    git -C "$SRC" rev-parse HEAD > "$D/FGW_SHA"
    git -C "$EFIS" rev-parse HEAD > "$D/PYEFIS_SHA"
    touch "$D/STAGED"
    say "start: staged fix-gateway $BRANCH at $(cat "$D/FGW_SHA"), pyEfis $STACK at $(cat "$D/PYEFIS_SHA")"
    # Back up the live files first: everything below edits them, and stop
    # puts these copies back (with their mtimes, so fixgw's updater still
    # sees an unedited file as unedited).
    mkdir -p "$D/backup"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        set -e
        cp -p "'"$C"'/connections/tessera.yaml" "'"$D"'/backup/tessera.yaml"
        cp -p "'"$X"'" "'"$D"'/backup/xplane.yaml"
        cp -p "'"$P"'" "'"$D"'/backup/default.yaml"
        cp -p "'"$R"'" "'"$D"'/backup/radio.yaml"
        if [ ! -e "'"$C"'/tessera/nav.yaml" ]; then
            cp "'"$SRC"'/src/fixgw/config/tessera/nav.yaml" "'"$C"'/tessera/nav.yaml"
            touch -d @350039106.789 "'"$C"'/tessera/nav.yaml"
            echo "seeded tessera/nav.yaml" >> "'"$D"'/session.log"
        fi
        cmp "'"$SRC"'/src/fixgw/config/tessera/nav.yaml" "'"$C"'/tessera/nav.yaml"
        # The shipped rail: the live file (the bench keeps its own port line)
        # with the branch-s seven pages.
        "'"$PY"'" "'"$D"'/pages.py" "'"$C"'/connections/tessera.yaml" shipped "'"$SRC"'/src/fixgw/config/connections/tessera.yaml"
        rm -f "'"$C"'/connections/tessera.yaml"
        mv "'"$C"'/connections/tessera.yaml.new" "'"$C"'/connections/tessera.yaml"
        sudo -n systemctl restart fixgw.service 2>/dev/null || systemctl restart fixgw.service
    '
    sleep 15
    {
        echo "# connections/tessera.yaml pages, live"
        sed -n '/^  pages:/,/^  [a-z_]*:/p' "$C/connections/tessera.yaml" | grep '^    - file:'
        echo "# database/variables.yaml"
        grep '^  s:' "$C/database/variables.yaml" | cut -c1-12
        echo "# @xstatus Connection: tessera"
        xstatus | "$PY" -c 'import json,sys; print(json.dumps(json.loads(sys.stdin.read() or "{}").get("Connection: tessera"), indent=1))'
        echo "# fixgw journal since this restart, tessera and error lines"
        journalctl -u fixgw.service --since "-20s" --no-pager 2>/dev/null | grep -i 'tessera\|error\|fail' | tail -20
    } > "$D/RAIL.txt" 2>&1
    say "start: shipped rail: $(grep -c '^    - file:' "$D/RAIL.txt") pages, $(grep -c '"Connected": true' "$D/RAIL.txt") connected, $(grep -c '"Rails": [1-9]' "$D/RAIL.txt") rail sent"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        set -e
        if ! grep -q "^    nav:" "'"$X"'"; then
            "'"$PY"'" "'"$D"'/add_nav_block.py" "'"$D"'/backup/xplane.yaml" "'"$X"'.new"
            rm -f "'"$X"'"; mv "'"$X"'.new" "'"$X"'"
            echo "added the nav: block to xplane.yaml" >> "'"$D"'/session.log"
        fi
        "'"$PY"'" "'"$D"'/pages.py" "'"$C"'/connections/tessera.yaml" nav
        rm -f "'"$C"'/connections/tessera.yaml"
        mv "'"$C"'/connections/tessera.yaml.new" "'"$C"'/connections/tessera.yaml"
        rm -f "'"$R"'"; cp "'"$D"'/radio.yaml" "'"$R"'"
        grep -q "TSBTN{id}35" "'"$P"'" || cat >> "'"$P"'" <<EOF
  # BENCH ONLY (AER-7760 NAVR2 sim session): shows the RADIO screen, which
  # has both nav_radio instruments, so the knob can take either standby.
  # session.sh stop restores this file.
  - key: TSBTN{id}35
    condition: True
    action: show screen
    args: RADIO
EOF
    '
    say "start: rail cut to NAV, nav block $(grep -c '^    nav:' "$X"), RADIO screen with two nav_radio, RADIO binding in"
    restart start
    setsid sh -c "echo \$\$ > '$D/navr2.pid'; exec env DRY='${DRY:-}' FGW_SRC='$SRC/src' '$PY' '$D/navr2.py' '$D' '$XP'" > "$D/navr2.out" 2>&1 < /dev/null &
    sleep 1
    say "start: navr2.py pid $(cat "$D/navr2.pid"), X-Plane $XP${DRY:+, DRY}"
    ;;
stop)
    touch "$D/STOP"
    [ -e "$D/STAGED" ] || { say "stop: nothing was staged; nothing to restore"; exit 0; }
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/navr2.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/navr2.pid")" 2>/dev/null && kill -TERM "$(cat "$D/navr2.pid")" && say "stop: navr2.py killed"
    journalctl --user -u pyefis.service --since "-30min" --no-pager 2>/dev/null \
        | grep -i 'focus\|NAV1STDFREQ\|NAV2STDFREQ' | tail -40 > "$D/pyefis_focus.txt"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        for f in tessera.yaml:"'"$C"'/connections/tessera.yaml" xplane.yaml:"'"$X"'" default.yaml:"'"$P"'" radio.yaml:"'"$R"'"; do
            b=${f%%:*}; a=${f#*:}
            rm -f "$a"; cp -p "'"$D"'/backup/$b" "$a"
            cmp "'"$D"'/backup/$b" "$a" || echo "RESTORE MISMATCH $b"
        done
    ' | tee -a "$D/session.log"
    say "stop: files restored"
    sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-7760 > "$D/restore-fgw.out" 2>&1
    rc1=$?
    sh "$D/bench-deploy.sh" --restore=pyEfis --owner AVIONICS --issue AER-7760 > "$D/restore-pyefis.out" 2>&1
    rc2=$?
    say "stop: restore fix-gateway rc=$rc1 ($(git -C "$SRC" rev-parse --abbrev-ref HEAD) $(git -C "$SRC" rev-parse --short HEAD)), pyEfis rc=$rc2 ($(git -C "$EFIS" rev-parse --abbrev-ref HEAD) $(git -C "$EFIS" rev-parse --short HEAD)), fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service); $(grep -c '"verdict": "PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"verdict": "FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
