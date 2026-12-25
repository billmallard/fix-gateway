#!/bin/sh
# AER-8923 (PROV3) session orchestrator, after XPNAV1's. Runs in the agent
# container: it holds XPBENCH_TOKEN, and the bench service admits only the
# QNAP. The Beelink stages the branch on its own fixgw and runs hsi.py.
#   KEY=<ssh key> sh orchestrate.sh RUN            # submit, hold, stage, probe, cancel, restore
#   KEY=<ssh key> SID=<id> sh orchestrate.sh RUN   # an already-submitted session
# Before it: the kit is in ~/bench-scratch/aer8923 with bench-deploy.sh beside it.
set -u
RUN=${1:?run name}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/aer8923
LOG=$D/$RUN.orch.log
STAGED=0
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }
finish() {
  # whatever happened after staging, the bench goes back
  if [ $STAGED = 1 ]; then
    $BL "cd $R; sh bench.sh down" 2>&1 | tee -a "$LOG"
    STAGED=0
  fi
}
trap finish EXIT INT TERM

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/prov3.yaml').read(), 'issue': 'AER-8923', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49096', 'hold_s': 900}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"

# 1. wait for the hold (X-Plane up, air start, paused)
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding: staging the branch on the bench fixgw"

# 2. stage, then hsi.py in the hold
CLAIM=$($BL "cd $R; sh bench.sh claim")
say "bench claim: $CLAIM"
[ "$CLAIM" = free ] || { say "bench held: not staging"; cancel; exit 8; }
STAGED=1
$BL "cd $R; sh bench.sh up" 2>&1 | tee -a "$LOG"
$BL "test -f $R/STAGED_OK" || { say "staging failed"; cancel; exit 1; }
sleep 15                                 # fixgw restarted by the deploy
$BL "cd $R; sh bench.sh run" 2>&1 | tee -a "$LOG"

# 3. follow until hsi.py is done or the session ends
n=0
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/events.log")"
  if $BL "test -f $R/DONE"; then break; fi
  [ "$ST" = flying ] || [ "$ST" = queued ] || break
  n=$((n+1)); [ $n -gt 30 ] && { say "no DONE in 300 s"; break; }
  sleep 10
done
cancel
sleep 10
S=$(get)
say "final: $S"
finish
mkdir -p "$D/$RUN"
echo "$S" > "$D/$RUN/session.json"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$D/$RUN/timeline.jsonl"
$BL "cd $R && tar -cf - events.log steps.jsonl strip.csv initial.json hsi.out deploy-up.log deploy-down.log" | tar -xf - -C "$D/$RUN"
say "fetched into $D/$RUN"
