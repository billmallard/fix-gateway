# AER-7528 (TESS6f) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: stage this branch with bench-deploy.sh --ref (it refuses, exit 8, if
#        another agent's staging claim is live: then nothing on the bench is
#        touched and the run records NOT_STAGED).  Under the bench lock, back
#        up the live connections/tessera.yaml and pyEfis's bindings, cut the
#        rail to the COM page alone (no script can tap the rail), add a
#        bench-only pyEfis binding TSBTN135 -> show screen RADIO, and (run 2)
#        enable the RADIO screen's COM2 block, which stock pyEfis ships
#        disabled: without it no showing screen has an editable COM2 standby,
#        so TSBTN152 gives the knob nowhere (run 1).  Restart fixgw and pyEfis,
#        then run tess6f.py detached.
# stop:  STOP marker, end tess6f.py, restore the three files from the backup (cmp),
#        restart fixgw and pyEfis, then bench-deploy.sh --restore=fix-gateway.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
C=$HOME/makerplane/fixgw/config
P=$HOME/makerplane/pyefis/config/databindings/default.yaml
R=$HOME/makerplane/pyefis/config/screens/radio.yaml
SRC=$HOME/src/fix-gateway
BRANCH=aer-7528/tess6f-one-com-page
XP=$(sed -n 's/^ *ipaddress: *\([0-9.]*\).*/\1/p' "$C/connections/xplane.yaml" | head -1)
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
restart() {
    sudo -n systemctl restart fixgw.service 2>/dev/null || systemctl restart fixgw.service
    sleep 8
    systemctl --user restart pyefis.service
    sleep 25
    say "$1: fixgw $(systemctl is-active fixgw.service), pyefis $(systemctl --user is-active pyefis.service)"
}
case "$1" in
start)
    rm -f "$D/STOP" "$D/SEQ_DONE" "$D/STAGED" "$D/NOT_STAGED"
    # bench-deploy lets an owner restage over its own claim, and every
    # AVIONICS run shares the owner name, so a sibling issue's live claim must
    # be refused here.  A claim on a branch gone upstream is dead (its PR
    # merged), as bench-deploy itself judges.
    held=$(sed -n 's/^issue=//p' "$HOME/.bench-claim" 2>/dev/null | head -1)
    held_branch=$(sed -n 's/^branch=//p' "$HOME/.bench-claim" 2>/dev/null | head -1)
    if [ -n "$held" ] && [ "$held" != AER-7528 ] && \
       git -C "$SRC" ls-remote --exit-code origin "refs/heads/$held_branch" > /dev/null 2>&1; then
        echo "claim=$held branch=$held_branch" > "$D/NOT_STAGED"
        say "start: NOT STAGED: $held holds the bench ($held_branch); the bench is untouched"
        exit 0
    fi
    sh "$D/bench-deploy.sh" --ref "fix-gateway=$BRANCH" --owner AVIONICS --issue AER-7528 > "$D/stage.out" 2>&1
    rc=$?
    if [ $rc -ne 0 ] || [ "$(git -C "$SRC" rev-parse --abbrev-ref HEAD)" != "$BRANCH" ]; then
        echo "rc=$rc head=$(git -C "$SRC" rev-parse --abbrev-ref HEAD)" > "$D/NOT_STAGED"
        say "start: NOT STAGED (bench-deploy rc=$rc, fix-gateway on $(git -C "$SRC" rev-parse --abbrev-ref HEAD)); the bench is untouched"
        exit 0
    fi
    git -C "$SRC" rev-parse HEAD > "$D/FGW_SHA"
    touch "$D/STAGED"
    say "start: staged $BRANCH at $(cat "$D/FGW_SHA")"
    mkdir -p "$D/backup"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        set -e
        cp -p "'"$C"'/connections/tessera.yaml" "'"$D"'/backup/tessera.yaml"
        cp -p "'"$P"'" "'"$D"'/backup/default.yaml"
        cp -p "'"$R"'" "'"$D"'/backup/radio.yaml"
        "'"$PY"'" "'"$D"'/enable_com2.py" "'"$R"'"
        if [ ! -e "'"$C"'/tessera/com.yaml" ]; then
            cp "'"$SRC"'/src/fixgw/config/tessera/com.yaml" "'"$C"'/tessera/com.yaml"
            touch -d @350039106.789 "'"$C"'/tessera/com.yaml"
            echo "seeded tessera/com.yaml" >> "'"$D"'/session.log"
        fi
        "'"$PY"'" - "'"$C"'/connections/tessera.yaml" <<EOF
import sys, yaml
p = sys.argv[1]
lines = open(p).read().split("\n")
i = next(n for n, l in enumerate(lines) if l.startswith("  pages:"))
j = i + 1
while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
    j += 1
lines[i + 1:j] = ["    - file: tessera/com.yaml  # AER-7528 bench run: the COM page alone"]
open(p + ".new", "w").write("\n".join(lines))
yaml.safe_load(open(p + ".new"))
EOF
        rm -f "'"$C"'/connections/tessera.yaml"
        mv "'"$C"'/connections/tessera.yaml.new" "'"$C"'/connections/tessera.yaml"
        grep -q "TSBTN{id}35" "'"$P"'" || cat >> "'"$P"'" <<EOF
  # BENCH ONLY (AER-7528 TESS6f sim session): shows the RADIO screen, which
  # has both radios, so the knob can take either standby. session.sh stop
  # restores this file.
  - key: TSBTN{id}35
    condition: True
    action: show screen
    args: RADIO
EOF
    '
    say "start: rail cut to COM, RADIO binding in, RADIO screen COM2 block enabled"
    restart start
    setsid sh -c "echo \$\$ > '$D/tess6f.pid'; exec env FGW_SRC='$SRC/src' '$PY' '$D/tess6f.py' '$D' '$XP'" > "$D/tess6f.out" 2>&1 < /dev/null &
    sleep 1
    say "start: tess6f.py pid $(cat "$D/tess6f.pid"), X-Plane $XP"
    ;;
stop)
    touch "$D/STOP"
    [ -e "$D/STAGED" ] || { say "stop: nothing was staged; nothing to restore"; exit 0; }
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/tess6f.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/tess6f.pid")" 2>/dev/null && kill -TERM "$(cat "$D/tess6f.pid")" && say "stop: tess6f.py killed"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        rm -f "'"$C"'/connections/tessera.yaml"; cp -p "'"$D"'/backup/tessera.yaml" "'"$C"'/connections/tessera.yaml"
        cmp "'"$D"'/backup/tessera.yaml" "'"$C"'/connections/tessera.yaml" || echo "RESTORE MISMATCH tessera.yaml"
        rm -f "'"$P"'"; cp -p "'"$D"'/backup/default.yaml" "'"$P"'"
        cmp "'"$D"'/backup/default.yaml" "'"$P"'" || echo "RESTORE MISMATCH default.yaml"
        rm -f "'"$R"'"; cp -p "'"$D"'/backup/radio.yaml" "'"$R"'"
        cmp "'"$D"'/backup/radio.yaml" "'"$R"'" || echo "RESTORE MISMATCH radio.yaml"
    ' | tee -a "$D/session.log"
    say "stop: files restored"
    sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-7528 > "$D/restore.out" 2>&1
    rc=$?
    systemctl --user restart pyefis.service
    say "stop: restore rc=$rc ($(grep -i 'heads now' "$D/restore.out" | head -1)); $(grep -c '"verdict": "PASS"' "$D/steps.jsonl" 2>/dev/null) PASS, $(grep -c '"verdict": "FAIL"' "$D/steps.jsonl" 2>/dev/null) FAIL"
    ;;
esac
