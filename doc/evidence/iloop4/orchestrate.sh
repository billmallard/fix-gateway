#!/bin/sh
# ILOOP4 (AER-9634): the lateral steps on ArduPlane SITL and then on our own core,
# as one xplane-bench external-controller session with the autopilot epic's
# any-time pass. Runs in the agent container (it holds XPBENCH_TOKEN).
# - Side A, ArduPlane: the standing service in ours (SITL, the clutch relay on
#   49001, the bench gateway on 49011). The session's data output goes to the
#   relay, and its id to ~/sitlbench/flythrough, so the service flies it on ours.
# - Side B, our core: a private gateway of this tree (gateway.sh, netfix 3492)
#   and the box (box.sh), reading X-Plane by RREF.
# The bench's flight plan is saved first and put back after (bench_plan.sh);
# the bench is switched back to attitude at the end. The switch to ours runs
# with no outer lock: the service restarts fixgw under the bench lock itself
# (ANORMSIGN1 xp1). The lock is held from READY to DONE.
#   KEY=<beelink key> sh orchestrate.sh RUN
#   SID=<id> KEY=<key> sh orchestrate.sh RUN      # an already-submitted session
# Before: this tree at ~/bench-scratch/AER-9634/fgw on the Beelink (push.sh).
set -u
RUN=${1:?run name, e.g. l1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-9634
E=fgw/doc/evidence/iloop4
PYB=/home/pyefis/pyefis-venv/bin/python
SB="$PYB /home/pyefis/sitlbench/bin/sitlbench.py"
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }
position() { $BL "python3 -c \"import json; print(json.load(open('/home/pyefis/sitlbench/status.json')).get('position'))\""; }

$BL "test -f $R/fgw/HEAD_SHA && cat $R/fgw/HEAD_SHA" | tee -a "$LOG" || { say "no tree on the Beelink"; exit 1; }
$BL "systemctl is-active sitlbench" | tee -a "$LOG" | grep -qx active || { say "the standing service is not running"; exit 1; }
# No other kit's private gateway up: its teardown clears X-Plane's overrides
# under this flight (ILOOP5 f1). The bracket keeps pgrep off its own shell.
n=0
while $BL "pgrep -f '[i]mport fixgw.server as s' >/dev/null"; do
  n=$((n+1)); [ $n -gt 40 ] && { say "another private gateway stays up: not submitting"; exit 1; }
  sleep 15
done
PREV=$($BL "cat ~/sitlbench/mode")
say "mode before: $PREV"
echo "$PREV" > "$OUTD/mode.before"

# 0. ours, with no outer lock, and wait for the service to apply it
if [ -z "${SID:-}" ]; then
  $BL "$SB switch ours" | tee -a "$LOG"
  n=0
  until [ "$(position)" = ours ]; do
    n=$((n+1)); [ $n -gt 60 ] && { say "the service is not in ours after 300 s"; $BL "$SB switch $PREV"; exit 1; }
    sleep 5
  done
  say "service in ours"
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-9634', 'aircraft': 'sr22', 'any_time': True, 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 900}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || { $BL "$SB switch $PREV"; exit 1; }
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

started=""
teardown() {
  if [ -n "$started" ]; then
    # The box first: it lets go of the servo entry as it stops.
    $BL "cd $R/$RUN; touch STOP; kill \$(cat home_core/box.pid) 2>/dev/null; sleep 3; touch home_core/STOP; kill \$(cat home_core/gateway.pid) 2>/dev/null; sleep 3; for p in home_core/box.pid home_core/gateway.pid; do ps -p \$(cat \$p) >/dev/null && echo \"\$p still up\" || echo \"\$p stopped\"; done" | tee -a "$LOG"
  fi
  # The sid stays in flythrough until the session no longer flies (ATTEXIT1 e2).
  n=0
  while [ "$(get | field state)" = flying ] && [ $n -lt 30 ]; do n=$((n+1)); sleep 5; done
  $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
  $BL "$SB switch $PREV" | tee -a "$LOG"
  n=0
  until [ "$(position)" = "$PREV" ]; do
    n=$((n+1)); [ $n -gt 60 ] && { say "the service is not back in $PREV after 300 s"; break; }
    sleep 5
  done
  say "service in $(position)"
  if [ -n "$started" ]; then
    $BL "cd $R; flock -w 600 /tmp/pyefis-bench.lock sh $E/bench_plan.sh restore $RUN" 2>&1 | tee -a "$LOG"
  fi
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  mkdir -p "$OUTD/core"
  scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN/home_core/gateway.log" "pyefis@10.110.10.241:$R/$RUN/home_core/box.log" "$OUTD/core/" 2>&1 | tee -a "$LOG"
  rm -rf "$OUTD/home_core"
  $BL "journalctl -u sitlbench --since '-2 hours' --no-pager" > "$OUTD/sitlbench.journal" 2>&1
  $BL "journalctl -u fixgw --since '-2 hours' --no-pager | grep -i -E 'guidance|mavlink|flightplan|started|stopp' | tail -300" > "$OUTD/fixgw.journal" 2>&1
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

# 2. the bench's plan saved, the core side's gateway and box, and the flight, detached
started=1
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; sh $E/bench_plan.sh save $RUN; sh $E/gateway.sh fgw $RUN/home_core; sleep 5; sh $E/box.sh fgw $RUN/home_core; setsid nohup $PYB $E/iloop4_flight.py --out $RUN --src fgw/src ${FLIGHT_ARGS:-} > $RUN/flight.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"

# 3. READY: X-Plane's data, the core side offering AP, the service in ours
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1))
  if $BL "test -f $R/$RUN/FAILED"; then
    say "flight FAILED: $($BL "cat $R/$RUN/FAILED")"; cancel
    $BL "tail -20 $R/$RUN/flight.out; tail -20 $R/$RUN/home_core/box.log" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s"; cancel
    $BL "tail -20 $R/$RUN/flight.out; tail -20 $R/$RUN/home_core/box.log" | tee -a "$LOG"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/$RUN/READY; tail -3 $R/$RUN/home_core/box.log" | tee -a "$LOG"

# 3b. the bench lock from here to DONE, so no bench-deploy restarts the bench
# gateway under ArduPlane (AER-9147 s2). Nothing of the service's needs it now.
$BL "cd $R; setsid nohup timeout 2400 flock -w 120 /tmp/pyefis-bench.lock sh -c 'touch $RUN/LOCKED; until [ -f $RUN/DONE ] || [ -f $RUN/FAILED ] || [ -f $RUN/STOP ]; do sleep 2; done' > /dev/null 2>&1 < /dev/null & echo lock asked" | tee -a "$LOG"
sleep 5
if $BL "test -f $R/$RUN/LOCKED"; then say "bench lock held"; else say "no bench lock yet: flying anyway, watch the journal for a restart"; fi

# 4. release, then GO, in one breath
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

# 5. follow until the flight is done or the session ends
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -qn1 $R/$RUN/ardupilot/flight.log $R/$RUN/core/flight.log 2>/dev/null | tail -1" 2>/dev/null | cut -c1-220)"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/DONE"; then
    say "flight done: ending the session"; cancel
    break
  fi
  sleep 15
done
say "final: $(get | cut -c1-600)"
