#!/bin/sh
# ILCAPS2 (AER-8907): SITLBENCH1's X-Plane session on the standing service
# (doc/evidence/aer-8757-sitlbench1/orchestrate.sh), with hbtap.py logging
# the inner loop's heartbeat at SITL and at the gateway from the hold to the
# end: a pause and a release. Runs in the agent container (it holds
# XPBENCH_TOKEN; the bench service admits only the QNAP). Unlike SITLNAV1's, it starts no SITL and no gateway: the bench's own
# fixgw and ~/sitlbench fly it. The session's data output goes to the Beelink's
# 49001, the standing clutch relay, and its id goes in ~/sitlbench/flythrough
# at submit, so the service does not yield to it.
#   KEY=<beelink key> sh orchestrate.sh RUN           # submit, hold, release, follow
#   SID=<id> KEY=<key> sh orchestrate.sh RUN          # an already-submitted session
# Before: this branch's tree at ~/bench-scratch/AER-8907/fgw on the Beelink, the
# service installed from it and running, and the switch at ours.
set -u
RUN=${1:?run name, e.g. xp1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-8907
CFG=makerplane/fixgw/config
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

# The standing service must be up and on ours before anything is submitted.
$BL "systemctl is-active sitlbench; cat ~/sitlbench/mode" | tee -a "$LOG"
$BL "systemctl is-active sitlbench >/dev/null && grep -qx ours ~/sitlbench/mode" \
  || { say "the standing service is not running on ours: not submitting"; exit 1; }

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-8907', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 900}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"
drop_flythrough() {
  $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
}
# Before it can launch: the service flies this one on ours instead of yielding.
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

# 1. wait for the hold
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; drop_flythrough; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding: the panel's AUTOPILOT page first, the plan backed up"

# Teardown, whatever happens: the rail and the standing route back, the
# flythrough line gone, the files collected.
teardown() {
  $BL "touch $R/$RUN/STOP" 2>/dev/null
  sleep 3
  # Each file goes back only from its own backup (rm first, then cp: a cp
  # over a file on this box can skip the truncate).
  $BL "flock -w 300 /tmp/pyefis-bench.lock sh -c 'cd ~/$CFG; sudo -n systemctl stop fixgw; for f in connections/tessera.yaml.custom flightplan_state.json; do b=~/$R/$RUN/\$(basename \$f).bak; if [ -f \$b ]; then rm -f \$f; cp -p \$b \$f; cmp \$b \$f && echo restored \$f; else echo no backup of \$f: left alone; fi; done; sudo -n systemctl start fixgw; systemctl is-active fixgw'" | tee -a "$LOG"
  drop_flythrough
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN.out" "pyefis@10.110.10.241:$R/$RUN.tap.out" "$OUTD/" 2>&1 | tee -a "$LOG"
  $BL "journalctl -u sitlbench --since '-3 hours' --no-pager" > "$OUTD/sitlbench.journal" 2>&1
  say "collected into $OUTD"
}
trap teardown EXIT

# 2. the rail cut (a press is page-relative: AD_PRESS acts on the page shown)
#    and the standing route saved, under the bench lock; fixgw restarts.
$BL "mkdir -p $R/$RUN; flock -w 300 /tmp/pyefis-bench.lock sh -c 'cd ~/$CFG; cp -p connections/tessera.yaml.custom ~/$R/$RUN/tessera.yaml.custom.bak; cp -p flightplan_state.json ~/$R/$RUN/flightplan_state.json.bak; printf \"  pages:\\n    - file: tessera/autopilot.yaml\\n\" >> connections/tessera.yaml.custom; cat connections/tessera.yaml.custom; sudo -n systemctl restart fixgw; systemctl is-active fixgw'" | tee -a "$LOG"

# 3. the heartbeat tap and the driver, detached (';' not '&&' before setsid: AER-7529)
$BL "cd $R; setsid nohup ~/pyefis-venv/bin/python fgw/doc/evidence/aer-8907-ilcaps2/hbtap.py $RUN > $RUN.tap.out 2>&1 < /dev/null & echo tap started" | tee -a "$LOG"
$BL "cd $R; setsid nohup ~/pyefis-venv/bin/python fgw/doc/evidence/aer-8757-sitlbench1/drive.py fgw $RUN --go-file $RUN/GO > $RUN.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"

# 4. wait for READY (the standing chain has X-Plane's data, armed, AP offered)
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1))
  if $BL "test -f $R/$RUN/FAILED"; then
    say "driver FAILED: $($BL "cat $R/$RUN/FAILED")"; cancel
    $BL "tail -20 $R/$RUN.out; cat ~/sitlbench/status.json ~/sitlbench/clutch.json" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s"; cancel
    $BL "tail -20 $R/$RUN.out; cat ~/sitlbench/status.json ~/sitlbench/clutch.json" | tee -a "$LOG"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/$RUN/READY; echo; tail -3 $R/$RUN.out" | tee -a "$LOG"

# 5. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

# 6. follow until the session ends or the driver is done
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/$RUN/drive.log")"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/summary.json"; then
    say "driver done: ending the session"; cancel
    break
  fi
  sleep 20
done
say "final: $(get)"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
curl -s -m 60 -H "$H" "$B/sessions/$SID/truth" > "$OUTD/truth.jsonl"
