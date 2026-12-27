#!/bin/sh
# ATTLAW2 (AER-9183): LVL from 45 deg of bank nose low (attlaw2_flight.py), as one xplane-bench
# external-controller session with the autopilot epic's any-time pass. Runs in
# the agent container (it holds XPBENCH_TOKEN). The gateway and the flight run
# on the Beelink as a private gateway beside the bench's own fixgw, which is
# not touched: the session is listed in ~/sitlbench/flythrough, so the
# standing service stays in its attitude position and restarts nothing.
#   KEY=<beelink key> sh orchestrate.sh RUN
#   SID=<id> KEY=<key> sh orchestrate.sh RUN      # an already-submitted session
#   TREE=dev KEY=<key> sh orchestrate.sh RUN       # the gateway from ~/bench-scratch/AER-9183/dev (the A-B)
# Before: this tree at ~/bench-scratch/AER-9183/fgw on the Beelink (push.sh); the kit always runs
# from fgw, the gateway from $TREE.
set -u
RUN=${1:?run name, e.g. b1}
TREE=${TREE:-fgw}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-9183
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

$BL "test -f $R/fgw/HEAD_SHA && cat $R/fgw/HEAD_SHA $R/$TREE/HEAD_SHA" | tee -a "$LOG" || { say "no tree on the Beelink"; exit 1; }
if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/../attx1/profile.yaml').read(), 'issue': 'AER-9183', 'aircraft': 'sr22', 'any_time': True, 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49032', 'hold_s': 600}}))")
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
    $BL "touch $R/$RUN/STOP; sleep 2; kill \$(cat $R/$RUN/home/gateway.pid) 2>/dev/null; sleep 2; ps -p \$(cat $R/$RUN/home/gateway.pid) >/dev/null && echo 'gateway still up' || echo 'gateway stopped'" | tee -a "$LOG"
  fi
  $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN/home/gateway.log" "$OUTD/" 2>&1 | tee -a "$LOG"
  rm -rf "$OUTD/home"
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

# 2. the gateway and the flight, detached (';' not '&&' before setsid: AER-7529)
started=1
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; sh fgw/doc/evidence/attlaw2/gateway.sh $TREE $RUN/home; setsid nohup ~/pyefis-venv/bin/python fgw/doc/evidence/attlaw2/attlaw2_flight.py --out $RUN --src $TREE/src > $RUN/flight.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"

# 2b. hold the bench lock for the flight, so no bench-deploy restarts the
# bench's fixgw mid-flight: its standing xplane_inner writes the override to 0
# at start and drops this coupled flight (AER-9147 s2).
$BL "cd $R; setsid nohup timeout 900 flock -w 120 /tmp/pyefis-bench.lock sh -c 'touch $RUN/LOCKED; until [ -f $RUN/DONE ] || [ -f $RUN/FAILED ] || [ -f $RUN/STOP ]; do sleep 2; done' > /dev/null 2>&1 < /dev/null & echo lock asked" | tee -a "$LOG"

# 3. READY: X-Plane's data on the private gateway, AP offered
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1))
  if $BL "test -f $R/$RUN/FAILED"; then
    say "flight FAILED: $($BL "cat $R/$RUN/FAILED")"; cancel
    $BL "tail -20 $R/$RUN/flight.out; tail -30 $R/$RUN/home/gateway.log" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s"; cancel
    $BL "tail -20 $R/$RUN/flight.out; tail -30 $R/$RUN/home/gateway.log" | tee -a "$LOG"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/$RUN/READY" | tee -a "$LOG"
if $BL "test -f $R/$RUN/LOCKED"; then say "bench lock held"; else say "no bench lock: flying anyway, watch gateway.log for a bench restart"; fi

# 4. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

# 5. follow until the flight is done or the session ends
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/$RUN/flight.log" 2>/dev/null | cut -c1-200)"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/DONE"; then
    say "flight done: ending the session"; cancel
    break
  fi
  sleep 15
done
say "final: $(get | cut -c1-600)"
