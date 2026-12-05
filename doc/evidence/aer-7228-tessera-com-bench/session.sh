# AER-7228 (TESS6) sim-bench hooks for sim_follow.py.  sh session.sh start|stop
# start: under the bench lock, cut the Tessera rail to the COM1 page alone (the
#        panel opens on it, so AD_PRESS hits COM1's keys), add a bench-only
#        pyEfis binding TSBTN135 -> show screen RADIO, restart fixgw and
#        pyEfis, then run tess6.py detached.
# stop:  STOP marker, then restore the five-page rail and the clean bindings,
#        restart both.  Backups: *.bak-aer7228-session-<UTC>.
D=$(cd "$(dirname "$0")" && pwd)
F=$HOME/makerplane/fixgw/config/connections/tessera.yaml
B=$HOME/makerplane/pyefis/config/databindings/default.yaml
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    rm -f "$D/STOP"
    flock -w 900 /tmp/pyefis-bench.lock sh -c "
        cp -p '$F' '$D/tessera.yaml.full'
        cp -p '$B' '$D/default.yaml.bindings'
        python3 - '$F' <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
head, rest = s.split('  pages:\n', 1)
tail = rest[rest.index('  # Seconds between page pushes'):]
open(p, 'w').write(head + '  pages:\n    - file: tessera/com_1.yaml  # TESS6 session only (AER-7228)\n' + tail)
EOF
        grep -q TSBTN{id}35 '$B' || cat >> '$B' <<'EOF'
  # BENCH ONLY (AER-7228 TESS6 sim session): shows the RADIO screen so the
  # knob has the COM1 standby display. session.sh stop removes it.
  - key: TSBTN{id}35
    condition: True
    action: show screen
    args: RADIO
EOF
        sudo systemctl restart fixgw.service
        sleep 6
        systemctl --user restart pyefis.service
        sleep 25
    "
    say "start: rail cut to COM1, RADIO binding in, fixgw and pyEfis restarted"
    setsid sh -c "echo \$\$ > '$D/tess6.pid'; exec python3 '$D/tess6.py' '$D'" > "$D/tess6.out" 2>&1 < /dev/null &
    sleep 2
    say "start: tess6.py pid $(cat "$D/tess6.pid")"
    ;;
stop)
    touch "$D/STOP"
    i=0
    while [ $i -lt 15 ] && kill -0 "$(cat "$D/tess6.pid")" 2>/dev/null; do sleep 1; i=$((i + 1)); done
    kill -0 "$(cat "$D/tess6.pid")" 2>/dev/null && kill -TERM "$(cat "$D/tess6.pid")" && say "stop: killed"
    flock -w 900 /tmp/pyefis-bench.lock sh -c "
        [ -f '$D/tessera.yaml.full' ] && cp -p '$D/tessera.yaml.full' '$F'
        cp -p '$HOME/src/pyEfis/src/pyefis/config/databindings/default.yaml' '$B'
        sudo systemctl restart fixgw.service
        sleep 6
        systemctl --user restart pyefis.service
    "
    say "stop: rail and bindings restored, fixgw and pyEfis restarted; last step: $(grep -c PASS "$D/steps.jsonl") PASS, $(grep -c FAIL "$D/steps.jsonl") FAIL; $(tail -1 "$D/steps.jsonl" | cut -c1-160)"
    ;;
esac
