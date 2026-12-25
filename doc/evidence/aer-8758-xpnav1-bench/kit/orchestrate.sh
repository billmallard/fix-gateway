#!/bin/sh
# AER-8758 (XPNAV1) session orchestrator, after GLIDE3's. Runs in the agent
# container: it holds XPBENCH_TOKEN, and the bench service admits only the
# QNAP. The Beelink stages the branch on its own fixgw and runs nav1.py.
#   KEY=<ssh key> sh orchestrate.sh RUN            # submit, hold, stage, release, follow, restore
#   KEY=<ssh key> SID=<id> sh orchestrate.sh RUN   # an already-submitted session
# MODE=stage (default) stages the branch on the bench fixgw and presses on the
# Tessera; while another issue holds the bench claim it falls back to
# MODE=private (bench.sh up-private). MODE=private forces the fallback.
# Before it: the kit is prepped in ~/bench-scratch/aer8758 (README, "To run it").
set -u
RUN=${1:?run name}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/aer8758
LOG=$D/$RUN.orch.log
STAGED=0
MODE=${MODE:-stage}
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }
finish() {
  # whatever happened after staging, the bench goes back to dev
  if [ $STAGED = 1 ]; then
    if [ "$MODE" = private ]; then
      $BL "cd $R; sh bench.sh down-private" 2>&1 | tee -a "$LOG"
    else
      $BL "cd $R; sh bench.sh down" 2>&1 | tee -a "$LOG"
    fi
    STAGED=0
MODE=${MODE:-stage}
  fi
}
trap finish EXIT INT TERM

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/xpnav1.yaml').read(), 'issue': 'AER-8758', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49098', 'hold_s': 900}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"

# 1. wait for the hold (X-Plane up, air start flown to speed, paused)
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding: staging the branch on the bench fixgw"

# 2. stage (or the private gateway), then nav1.py
CLAIM=$($BL "cd $R; sh bench.sh claim")
say "bench claim: $CLAIM"
[ "$MODE" = stage ] && [ "$CLAIM" != free ] && MODE=private
say "mode: $MODE"
STAGED=1
if [ "$MODE" = private ]; then
  $BL "cd $R; sh bench.sh up-private" 2>&1 | tee -a "$LOG"
  ARGS="--nfx-port 3598 --tessera netfix"
else
  $BL "cd $R; sh bench.sh up" 2>&1 | tee -a "$LOG"
  ARGS="${NAVARGS:-}"
fi
$BL "test -f $R/STAGED_OK" || { say "staging failed"; cancel; exit 1; }
$BL "cd $R; sh bench.sh run '$ARGS'" 2>&1 | tee -a "$LOG"

# 3. READY: X-Plane answering RREF, autopilot coupled, HSI on GPS
n=0
until $BL "test -f $R/READY"; do
  n=$((n+1))
  if [ $n -gt 30 ]; then
    say "no READY in 300 s"
    $BL "tail -20 $R/events.log; tail -20 $R/nav1.out" | tee -a "$LOG"
    cancel
    exit 1
  fi
  sleep 10
done
$BL "tail -5 $R/events.log" | tee -a "$LOG"

# 4. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/GO"
say "GO written"

# 5. follow until nav1.py is done or the session ends
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/events.log")"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/DONE"; then cancel; sleep 10; S=$(get); break; fi
  sleep 20
done
say "final: $S"
finish
mkdir -p "$D/$RUN"
echo "$S" > "$D/$RUN/session.json"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$D/$RUN/timeline.jsonl"
curl -s -m 120 -H "$H" "$B/sessions/$SID/truth" > "$D/$RUN/truth.jsonl"
$BL "cd $R && tar -cf - events.log steps.jsonl strip.csv initial.json nav1.out deploy-up.log deploy-down.log" | tar -xf - -C "$D/$RUN"
say "fetched into $D/$RUN"
