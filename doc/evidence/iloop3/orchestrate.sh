#!/bin/sh
# ILOOP3 (AER-9263): X-Plane's SR22 tuned from scratch by our own inner loop's
# tune sequence, then section 8's steps on its gains, as one xplane-bench
# external-controller session with the autopilot epic's any-time pass
# (ILOOP2's kit). Runs in the agent container (it holds XPBENCH_TOKEN). The two
# private gateways, the box and the flight run on the Beelink beside the bench's
# own fixgw, which is not touched: the session is listed in
# ~/sitlbench/flythrough, so the standing service stays in its position and
# restarts nothing, and the bench lock is held for the flight.
#   KEY=<beelink key> sh orchestrate.sh RUN
#   SID=<id> KEY=<key> sh orchestrate.sh RUN      # an already-submitted session
# Before: this tree at ~/bench-scratch/AER-9263/fgw on the Beelink (push.sh).
set -u
RUN=${1:?run name, e.g. t1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-9263
E=fgw/doc/evidence
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

$BL "test -f $R/fgw/HEAD_SHA && cat $R/fgw/HEAD_SHA" | tee -a "$LOG" || { say "no tree on the Beelink"; exit 1; }
if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-9263', 'aircraft': 'sr22', 'any_time': True, 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49032', 'hold_s': 600}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

started=""
teardown() {
  if [ -n "$started" ]; then
    # The box and the tune first: each lets go of the servo entry as it stops.
    $BL "cd $R/$RUN; touch STOP; for p in home_core/tune.pid home_core/box.pid; do [ -f \$p ] && kill \$(cat \$p) 2>/dev/null; done; sleep 3; for s in attitude core; do touch home_\$s/STOP; kill \$(cat home_\$s/gateway.pid) 2>/dev/null; done; sleep 3; for p in home_core/tune.pid home_core/box.pid home_attitude/gateway.pid home_core/gateway.pid; do [ -f \$p ] || continue; ps -p \$(cat \$p) >/dev/null && echo \"\$p still up\" || echo \"\$p stopped\"; done" | tee -a "$LOG"
  fi
  $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  for s in attitude core; do
    mkdir -p "$OUTD/$s"
    scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN/home_$s/gateway.log" "$OUTD/$s/" 2>&1 | tee -a "$LOG"
  done
  scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN/home_core/box.log" "$OUTD/core/" 2>&1 | tee -a "$LOG"
  rm -rf "$OUTD/home_attitude" "$OUTD/home_core"
  curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
  get > "$OUTD/session.json"
  say "collected into $OUTD"
}
trap teardown EXIT

# 1. wait for the hold
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding"

# 2. both gateways and the flight, detached; the flight starts the tune and the box
started=1
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; sh $E/iloop2/gateway.sh fgw $RUN/home_attitude attitude; sh $E/iloop2/gateway.sh fgw $RUN/home_core core; sleep 5; setsid nohup ~/pyefis-venv/bin/python $E/iloop3/iloop3_flight.py --out $RUN --src fgw/src --home $RUN/home_core --python ~/pyefis-venv/bin/python ${FLIGHT_ARGS:-} > $RUN/flight.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"

# 2b. hold the bench lock for the flight, so no bench-deploy restarts the
# bench's fixgw mid-flight (AER-9147 s2, AER-9148).
$BL "cd $R; setsid nohup timeout 2400 flock -w 120 /tmp/pyefis-bench.lock sh -c 'touch $RUN/LOCKED; until [ -f $RUN/DONE ] || [ -f $RUN/FAILED ] || [ -f $RUN/STOP ]; do sleep 2; done' > /dev/null 2>&1 < /dev/null & echo lock asked" | tee -a "$LOG"

# 3. READY: X-Plane's data on the attitude side, AP offered there
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1))
  if $BL "test -f $R/$RUN/FAILED"; then
    say "flight FAILED: $($BL "cat $R/$RUN/FAILED")"; cancel
    $BL "tail -20 $R/$RUN/flight.out" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s"; cancel
    $BL "tail -20 $R/$RUN/flight.out" | tee -a "$LOG"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/$RUN/READY" | tee -a "$LOG"
if $BL "test -f $R/$RUN/LOCKED"; then say "bench lock held"; else say "no bench lock: flying anyway, watch the gateway logs for a bench restart"; fi

# 4. release, then GO, in one breath: released with nobody flying, the SR22
# rolls into the bench's bank guard within a minute
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

# 5. follow until the flight is done or the session ends
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/$RUN/attitude/flight.log $R/$RUN/core/flight.log $R/$RUN/tune.log 2>/dev/null | grep -v '^$' | tail -1" 2>/dev/null | cut -c1-200)"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/DONE"; then
    say "flight done: ending the session"; cancel
    break
  fi
  sleep 15
done
say "final: $(get | cut -c1-600)"
