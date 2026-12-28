#!/bin/sh
# ATTEXIT1 (AER-9185): the flight, as one xplane-bench external-controller
# session with the autopilot epic's any-time pass, flown by the Beelink's own
# gateway in the attitude position. Runs in the agent container (it holds
# XPBENCH_TOKEN).
#   KEY=<beelink key> sh orchestrate.sh RUN
#   SID=<id> KEY=<key> sh orchestrate.sh RUN      # an already-submitted session
# Before: this tree at ~/bench-scratch/AER-9185/fgw on the Beelink (push.sh),
# and the branch staged on the bench (bench-deploy.sh --ref).
#
# 1. bench_hold.sh takes the bench lock, puts plan.py's plan in the bench
#    gateway, and holds the lock to the end of the flight (no other run's
#    restart can drop the coupled flight, XPSYNC2 s2).
# 2. The session is submitted with data_out to the bench gateway's udp_in
#    (49001) and listed in ~/sitlbench/flythrough, so the standing service
#    stays in attitude and restarts nothing.
# 3. In the hold the flight script starts; on READY the session is released
#    and GO written. On DONE the session is cancelled.
# 4. bench_hold.sh puts the bench's own plan back; the run's files, the
#    gateway's journal for the flight and the session record are collected.
set -u
RUN=${1:?run name, e.g. e1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-9185
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

$BL "test -f $R/fgw/HEAD_SHA && cat $R/fgw/HEAD_SHA && test -f $R/plan.json && cd ~/src/fix-gateway && git log --oneline -1" | tee -a "$LOG" \
  || { say "no tree or plan on the Beelink"; exit 1; }
T0=$(date -u +%s)

# 0. the standing service in attitude. After a session it can sit in its
# return delay in the xplane position (X-Plane's own autopilot, commands on);
# e2 was submitted into it and flew nothing of the guidance computer's.
n=0
until $BL "grep -q '\"position\": \"attitude\"' ~/sitlbench/status.json && grep -q 'XPLANE_INNER: true' ~/makerplane/fixgw/config/preferences.yaml.custom"; do
  n=$((n+1))
  [ $n -gt 60 ] && { say "the standing service is not in attitude after 600 s: $($BL 'cat ~/sitlbench/status.json')"; exit 1; }
  sleep 10
done
say "sitlbench in attitude"

# 1. the bench lock and the plan
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; setsid nohup timeout 3000 flock -w 900 /tmp/pyefis-bench.lock sh fgw/doc/evidence/attexit1/bench_hold.sh $RUN plan.json > $RUN/bench_hold.out 2>&1 < /dev/null & echo hold asked" | tee -a "$LOG"
n=0
until $BL "test -f $R/$RUN/LOCKED"; do
  n=$((n+1))
  [ $n -gt 100 ] && { say "no bench lock in 1000 s"; $BL "touch $R/$RUN/STOP"; exit 1; }
  sleep 10
done
say "bench lock held, plan in: $($BL "cat $R/$RUN/bench_hold.log")"

started=""
teardown() {
  $BL "touch $R/$RUN/STOP" 2>/dev/null
  if [ -n "${SID:-}" ]; then
    # the sid stays in flythrough until the session has ended: removed while
    # it still flies, the standing service switches to xplane and sits in its
    # return delay (e1 did that to e2)
    m=0
    while [ "$(get | field state)" = flying ] && [ $m -lt 30 ]; do m=$((m+1)); sleep 5; done
    $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
  fi
  m=0
  until $BL "test -f $R/$RUN/RESTORED" || [ $m -gt 30 ]; do m=$((m+1)); sleep 6; done
  $BL "cat $R/$RUN/bench_hold.log" | tee -a "$LOG"
  T1=$(date -u +%s)
  $BL "journalctl -u fixgw --since @$T0 --until @$T1 --no-pager -o short-iso" > "$OUTD/journal.txt" 2>&1
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  if [ -n "${SID:-}" ]; then
    curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
    get > "$OUTD/session.json"
  fi
  say "collected into $OUTD"
}
trap teardown EXIT

# 2. the session
if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-9185', 'aircraft': 'sr22', 'any_time': True, 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 600}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding"

# 3. the flight
started=1
$BL "cd $R; setsid nohup ~/pyefis-venv/bin/python fgw/doc/evidence/attexit1/attexit1_flight.py --out $RUN --src fgw/src > $RUN/flight.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"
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
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/$RUN/flight.log" 2>/dev/null | cut -c1-220)"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/DONE"; then
    say "flight done: ending the session"; cancel
    break
  fi
  sleep 15
done
say "final: $(get | cut -c1-600)"
