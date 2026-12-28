#!/bin/sh
# ILOOP2 (AER-9184): the minimum-drag glide sweep (glide.py) as one xplane-bench
# external-controller session with the any-time pass. Runs in the agent
# container (it holds XPBENCH_TOKEN); glide.py runs on the Beelink and talks to
# X-Plane alone: no gateway. The session is listed in ~/sitlbench/flythrough,
# so the standing service restarts nothing.
#   KEY=<beelink key> sh glide.sh RUN
#   GLIDE_ARGS="--pitches 0,0.5,-1" KEY=<key> sh glide.sh RUN
# Before: this tree at ~/bench-scratch/AER-9184/fgw on the Beelink (push.sh).
set -u
RUN=${1:?run name, e.g. g1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-9184
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

$BL "cat $R/fgw/HEAD_SHA" | tee -a "$LOG" || exit 1
REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/glide_profile.yaml').read(), 'issue': 'AER-9184', 'aircraft': 'sr22', 'any_time': True, 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49032', 'hold_s': 600}}))")
OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
say "submit: $OUT"
SID=$(echo "$OUT" | field id)
[ "$SID" != None ] || exit 1
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough" | tee -a "$LOG"
teardown() {
  $BL "touch $R/$RUN/STOP; sed -i '/^$SID\$/d' ~/sitlbench/flythrough" | tee -a "$LOG"
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
  get > "$OUTD/session.json"
  say "collected into $OUTD"
}
trap teardown EXIT
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding"
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; setsid nohup ~/pyefis-venv/bin/python fgw/doc/evidence/iloop2/glide.py --out $RUN ${GLIDE_ARGS:-} > $RUN/glide.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1)); [ $n -gt 30 ] && { say "no READY"; cancel; exit 1; }
  sleep 10
done
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST | $($BL "tail -1 $R/$RUN/glide.log" 2>/dev/null | cut -c1-200)"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/DONE"; then say "done: ending the session"; cancel; break; fi
  sleep 15
done
say "final: $(get | cut -c1-400)"
