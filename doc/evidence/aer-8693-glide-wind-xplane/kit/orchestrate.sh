#!/bin/sh
# AER-8693 (GLIDE-WIND) session orchestrator, from AER-8478 (GLIDE3), after AFC8b's. Runs in the agent
# container: it holds XPBENCH_TOKEN, and the bench service admits only the
# QNAP. The Beelink runs the private gateway and glide_fly.py.
#   KEY=<ssh key> sh orchestrate.sh RUN            # submit, hold, start the kit, release, follow
#   KEY=<ssh key> SID=<id> sh orchestrate.sh RUN   # an already-submitted session
# Before it: the kit is prepped in ~/bench-scratch/aer8693 (README, "To run it").
set -u
RUN=${1:?run name}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/aer8693
LOG=$D/$RUN.orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/glidewind-smx.yaml').read(), 'issue': 'AER-8693', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49046', 'hold_s': 600}}))")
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
say "holding: starting the kit on the Beelink"

# 2. the private gateway and glide_fly.py (';' not '&&' before setsid: AER-7529)
$BL "cd $R; sh session.sh start" | tee -a "$LOG"

# 3. READY: X-Plane answering RREF, autopilot coupled, wind written
n=0
until $BL "test -f $R/READY"; do
  n=$((n+1))
  if [ $n -gt 30 ]; then
    say "no READY in 300 s: cancel $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"
    $BL "tail -20 $R/events.log; tail -20 $R/fly.out; tail -20 $R/fixgw.log" | tee -a "$LOG"
    $BL "cd $R; sh session.sh stop"
    exit 1
  fi
  sleep 10
done
$BL "tail -5 $R/events.log" | tee -a "$LOG"

# 4. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/GO"
say "GO written"

# 5. follow until the session ends
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/events.log")"
  [ "$ST" = flying ] || break
  sleep 30
done
say "final: $S"
$BL "cd $R; sh session.sh stop" | tee -a "$LOG"
mkdir -p "$D/$RUN"
echo "$S" > "$D/$RUN/session.json"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$D/$RUN/timeline.jsonl"
curl -s -m 120 -H "$H" "$B/sessions/$SID/truth" > "$D/$RUN/truth.jsonl"
$BL "cd $R && ~/pyefis-venv/bin/python analyze.py" | tee -a "$LOG"
$BL "cd $R && tar -cf - events.log bus.csv marks.jsonl fly.out fixgw.log report.json report.md" | tar -xf - -C "$D/$RUN"
say "fetched into $D/$RUN"
