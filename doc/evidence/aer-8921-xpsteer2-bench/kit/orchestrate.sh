#!/bin/sh
# AER-8921 (XPSTEER2) session orchestrator, after XPNAV1's (AER-8758). Runs in
# the agent container: it holds XPBENCH_TOKEN, and the bench service admits
# only the QNAP. The Beelink runs xps2.py and its private gateway.
#   KEY=<ssh key> sh orchestrate.sh RUN            # submit, hold, run, release, follow, put back
#   KEY=<ssh key> SID=<id> sh orchestrate.sh RUN   # an already-submitted session
# any_time: the pass is for the autopilot epic (pyEfis#651); XPSTEER2 is not
# in it. Run 1 used it on a session's reading (ATTWDOG1, in the epic, waits
# on this item), not on a ruling from Bill. Without one, drop any_time and
# fly in the night window.
set -u
RUN=${1:?run name}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/aer8921
LOG=$D/$RUN.orch.log
UP=0
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }
finish() {
  if [ $UP = 1 ]; then
    $BL "cd $R; sh bench.sh down" 2>&1 | tee -a "$LOG"
    UP=0
  fi
}
trap finish EXIT INT TERM

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/xps2.yaml').read(), 'issue': 'AER-8921', 'aircraft': 'sr22', 'any_time': True, 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49098', 'hold_s': 900}}))")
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
say "holding: starting xps2.py"

# 2. xps2.py (it writes the bench gateway's keys, so down runs from here on)
UP=1
$BL "cd $R; sh bench.sh run" 2>&1 | tee -a "$LOG"

# 3. READY: X-Plane answering RREF, the bench gateway off the needle, autopilot coupled
n=0
until $BL "test -f $R/READY"; do
  n=$((n+1))
  if [ $n -gt 30 ]; then
    say "no READY in 300 s"
    $BL "tail -20 $R/events.log; tail -20 $R/xps2.out" | tee -a "$LOG"
    cancel
    exit 1
  fi
  sleep 10
done
$BL "tail -8 $R/events.log" | tee -a "$LOG"
if ! $BL "grep -q 'STEP PASS ready' $R/events.log"; then
  say "ready failed"; cancel; exit 1
fi

# 4. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/GO"
say "GO written"

# 5. follow until xps2.py is done or the session ends
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/events.log")"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/DONE"; then cancel; sleep 10; S=$(get); break; fi
  sleep 15
done
say "final: $S"
finish
mkdir -p "$D/../$RUN"
echo "$S" > "$D/../$RUN/session.json"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$D/../$RUN/timeline.jsonl"
curl -s -m 120 -H "$H" "$B/sessions/$SID/truth" > "$D/../$RUN/truth.jsonl"
$BL "cd $R && tar -cf - events.log steps.jsonl strip.csv initial.json xps2.out raw-B.jsonl raw-C.jsonl gw-A/gateway.log gw-B/gateway.log gw-C/gateway.log 2>/dev/null" | tar -xf - -C "$D/../$RUN"
say "fetched into $D/../$RUN"
