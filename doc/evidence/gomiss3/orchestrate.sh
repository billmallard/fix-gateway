#!/bin/sh
# GOMISS3 (AER-9472): one X-Plane flight of a missed approach with NAV kept
# coupled through the MAP's suspend, as an xplane-bench external-controller
# session flown by the Beelink's own gateway in the attitude position, with
# the GOMISS3 branch staged on it (bench-deploy --ref fix-gateway=<branch>).
# Runs in the agent container (it holds XPBENCH_TOKEN). Adapted from GOMISS1's
# kit (pyEfis docs/evidence/gomiss1, AER-9376). Under the autopilot epic
# (pyEfis#651), so it asks for the any-time pass (sim_bench.md).
#   KEY=<beelink key> sh orchestrate.sh RUN m1|t1
# Before: push.sh. The page runs offscreen from the scratch tree beside the
# kiosk, on the same bus.
#
# 1. The session is submitted with data_out to the bench gateway's udp_in
#    (49001) and listed in ~/sitlbench/flythrough, so the standing service
#    stays in attitude and restarts nothing.
# 2. Once it holds, bench_hold.sh takes the bench lock, keeps the bench's plan
#    aside, and holds the lock to the end of the flight.
# 3. The flight script starts; on READY the session is released
#    and GO written. On DONE the session is cancelled.
# 4. bench_hold.sh puts the bench's own plan back; the run's files, the
#    gateway's journal for the flight and the session record are collected.
set -u
RUN=${1:?run name, e.g. s1}
MODE=${2:?m1 or t1}
case "$MODE" in t1) PROF=profile_r05.yaml;; m1) PROF=profile_r09.yaml;; *) echo "m1 or t1"; exit 2;; esac
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-9472
KIT=kit
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/'), strict=False); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

# 0. a pilot on the bench, or no tree: stop here
HELD=$($BL "cat ~/.bench-session 2>/dev/null")
[ -z "$HELD" ] || { say "a bench session is live, not flying: $HELD"; exit 1; }
$BL "test -f $R/pyefis/HEAD_SHA && cat $R/pyefis/HEAD_SHA && cd ~/src/fix-gateway && git log --oneline -1 && grep -q _map_suspend src/fixgw/plugins/guidance/computer.py && echo 'fix-gateway has GOMISS3; fixgw started' \$(systemctl show -p ActiveEnterTimestamp --value fixgw)" | tee -a "$LOG" \
  || { say "no tree on the Beelink, or its fix-gateway is not the GOMISS3 branch"; exit 1; }
T0=$(date -u +%s)

n=0
until $BL "grep -q '\"position\": \"attitude\"' ~/sitlbench/status.json && grep -q 'XPLANE_INNER: true' ~/makerplane/fixgw/config/preferences.yaml.custom"; do
  n=$((n+1))
  [ $n -gt 60 ] && { say "the standing service is not in attitude after 600 s: $($BL 'cat ~/sitlbench/status.json')"; exit 1; }
  sleep 10
done
say "sitlbench in attitude"

teardown() {
  $BL "touch $R/$RUN/STOP" 2>/dev/null
  if [ -n "${SID:-}" ]; then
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

# 1. the session
REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/$PROF').read(), 'issue': 'AER-9472', 'any_time': True, 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 600}}))")
OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
say "submit: $OUT"
SID=$(echo "$OUT" | field id)
[ "$SID" != None ] || exit 1
say "session $SID"
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

n=0
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  n=$((n+1))
  [ $n -gt 360 ] && { say "not holding after 60 min: $S"; cancel; exit 1; }
  sleep 10
done
say "holding"

# 2. the bench lock, taken only once the session holds (GOMISS1: a queue of
# sibling sessions would otherwise keep the lock for an hour)
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; setsid nohup timeout 3000 flock -w 420 /tmp/pyefis-bench.lock sh $KIT/bench_hold.sh $RUN > $RUN/bench_hold.out 2>&1 < /dev/null & echo hold asked" | tee -a "$LOG"
n=0
until $BL "test -f $R/$RUN/LOCKED"; do
  n=$((n+1))
  [ $n -gt 45 ] && { say "no bench lock in 450 s, inside the session's 600 s hold"; $BL "touch $R/$RUN/STOP"; cancel; exit 1; }
  sleep 10
done
say "bench lock held: $($BL "cat $R/$RUN/bench_hold.log")"


# 3. the flight
$BL "cd $R; setsid nohup ~/pyefis-venv/bin/python $KIT/gomiss3_flight.py --mode $MODE --out $RUN --pyefis pyefis --fgw ~/src/fix-gateway > $RUN/flight.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"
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
