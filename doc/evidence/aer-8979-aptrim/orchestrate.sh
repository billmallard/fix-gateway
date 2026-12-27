#!/bin/sh
# APTRIM1 (AER-8979) X-Plane session on the standing service, after SITLBENCH1's
# and XPNAV1's. Runs in the agent container (it holds XPBENCH_TOKEN; the bench
# service admits only the QNAP). The bench's own fixgw, with this branch staged,
# and ~/sitlbench fly it: the session's data output goes to the Beelink's 49001,
# the standing clutch relay, and its id goes in ~/sitlbench/flythrough at submit,
# so the service does not yield to it.
#   KEY=<beelink key> BR=<branch> sh orchestrate.sh RUN    # submit, hold, stage, release, follow, restore
#   SID=<id> KEY=<key> BR=<branch> sh orchestrate.sh RUN   # an already-submitted session
# Before: the kit in ~/bench-scratch/aer8979 on the Beelink (bench.sh, drive.py,
# bench-deploy.sh), the service running, and the switch at ours.
set -u
RUN=${1:?run name, e.g. xp1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BR=${BR:?the fix-gateway branch to stage}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/aer8979
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
STAGED=0
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }
drop_flythrough() {
  $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
}
finish() {
  # Whatever happened after staging: the bench back to dev, the rail and the
  # plan state back, the flythrough line gone, the files collected.
  if [ $STAGED = 1 ]; then
    $BL "cd $R; sh bench.sh down" 2>&1 | tee -a "$LOG"
    STAGED=0
  fi
  [ -n "${SID:-}" ] && drop_flythrough
  $BL "cd $R && tar -cf - run events.log drive.out deploy-up.log deploy-down.log 2>/dev/null" | tar -xf - -C "$OUTD"
  $BL "journalctl -u sitlbench --since '-3 hours' --no-pager" > "$OUTD/sitlbench.journal" 2>&1
  say "collected into $OUTD"
}
trap finish EXIT INT TERM

$BL "systemctl is-active sitlbench; cat ~/sitlbench/mode" | tee -a "$LOG"
$BL "systemctl is-active sitlbench >/dev/null && grep -qx ours ~/sitlbench/mode" \
  || { say "the standing service is not running on ours: not submitting"; exit 1; }
CLAIM=$($BL "cd $R; sh bench.sh claim")
say "bench claim: $CLAIM"
[ "$CLAIM" = free ] || { say "another issue holds the bench: not submitting"; exit 1; }
$BL "echo fix-gateway=$BR > $R/STAGE_REF; rm -rf $R/run"

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-8979', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 900}, 'any_time': True}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

# 1. wait for the hold
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding: staging $BR on the bench fixgw"

# 2. stage, then the driver
STAGED=1
$BL "cd $R; sh bench.sh up" 2>&1 | tee -a "$LOG"
$BL "test -f $R/STAGED_OK" || { say "staging failed"; cancel; exit 1; }
$BL "cd $R; sh bench.sh run" 2>&1 | tee -a "$LOG"

# 3. READY: AP offered, ILPEFF and APTRIM on the bus, X-Plane answering RREF
n=0
until $BL "test -f $R/run/READY"; do
  n=$((n+1))
  if $BL "test -f $R/run/FAILED"; then
    say "driver FAILED: $($BL "cat $R/run/FAILED")"; cancel
    $BL "tail -20 $R/drive.out; cat ~/sitlbench/status.json ~/sitlbench/clutch.json" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s"; cancel
    $BL "tail -20 $R/drive.out; cat ~/sitlbench/status.json ~/sitlbench/clutch.json" | tee -a "$LOG"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/run/READY; echo; tail -3 $R/drive.out" | tee -a "$LOG"

# 4. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/run/GO"
say "GO written"

# 5. follow until the session ends or the driver is done
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/run/drive.log")"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/run/summary.json"; then
    say "driver done: ending the session"; cancel
    break
  fi
  sleep 20
done
say "final: $(get)"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
curl -s -m 60 -H "$H" "$B/sessions/$SID/truth" > "$OUTD/truth.jsonl"
