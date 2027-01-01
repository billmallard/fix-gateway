#!/bin/sh
# STALLPROF1 (AER-8909) with ILALT1's (AER-8984, fix-gateway#732) bench
# parameters: submit, and only once the session holds (nothing else flies)
# put #732's sr22.parm in ~/sitlbench/bin, restart sitlbench.service, and read
# the values from its boot's dataflash (parmcheck.py); then orchestrate.sh flies
# it (SID=, re-attached). Afterwards the old sr22.parm goes back (#732 is a draft).
#   KEY=<beelink key> sh session.sh RUN
# Before: ~/bench-scratch/AER-8909/fgw (dev with #697 and this kit) and
# ~/bench-scratch/AER-8909/sr22.parm.ilalt1 (#732's) on the Beelink.
set -u
RUN=${1:?run name}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
OUTD=$D/$RUN
mkdir -p "$OUTD"
LOG=$OUTD/session.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-8909', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 900}}))")
OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
say "submit: $OUT"
SID=$(echo "$OUT" | field id)
[ "$SID" != None ] || exit 1
echo "$SID" > "$OUTD/sid"
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

while :; do
  S=$(curl -s -m 20 -H "$H" "$B/sessions/$SID"); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 15
done
say "holding: installing #732's sr22.parm"

# The bench gateway's tree and claim, as they stand (another run may have staged it).
$BL "cd ~/src/fix-gateway; git log -1 --format='gateway %h %s'; git merge-base --is-ancestor 94079413 HEAD && echo 'has #697' || echo 'NO #697'; cat ~/.bench-claim" | tee -a "$LOG"
$BL "cd ~/src/fix-gateway && git merge-base --is-ancestor 94079413 HEAD" || { say "the bench gateway lacks #697: not flying"; cancel; exit 1; }

put_back() {
  $BL "test -f ~/bench-scratch/AER-8909/sr22.parm.before && { rm -f ~/sitlbench/bin/sr22.parm; cp -p ~/bench-scratch/AER-8909/sr22.parm.before ~/sitlbench/bin/sr22.parm; cmp ~/bench-scratch/AER-8909/sr22.parm.before ~/sitlbench/bin/sr22.parm && echo 'old sr22.parm back'; sudo -n systemctl restart sitlbench; systemctl is-active sitlbench; }" | tee -a "$LOG"
}
trap put_back EXIT
T0=$($BL "date +%s")
$BL "cp -p ~/sitlbench/bin/sr22.parm ~/bench-scratch/AER-8909/sr22.parm.before; rm -f ~/sitlbench/bin/sr22.parm; cp ~/bench-scratch/AER-8909/sr22.parm.ilalt1 ~/sitlbench/bin/sr22.parm; cmp ~/bench-scratch/AER-8909/sr22.parm.ilalt1 ~/sitlbench/bin/sr22.parm && echo parm in; grep -E '^(AIRSPEED_MIN|AIRSPEED_STALL|TECS_SINK_MAX) ' ~/sitlbench/bin/sr22.parm; sudo -n systemctl restart sitlbench; systemctl is-active sitlbench" | tee -a "$LOG"
# sr22.parm is one of SITL's --defaults (-w: applied at every boot), not read
# back by the service; the boot's dataflash PARM records are the check.
CHK="~/pyefis-venv/bin/python ~/bench-scratch/AER-8909/fgw/doc/evidence/aer-8909-stallprof1/parmcheck.py --since $T0"
n=0
while :; do
  R=$($BL "$CHK"); rc=$?
  say "parmcheck ($rc): $R"
  [ $rc -eq 0 ] && break
  n=$((n+1)); [ $n -gt 30 ] && { say "no log with #732's parameters in 300 s"; $BL "journalctl -u sitlbench --since '-6 min' --no-pager | tail -20" | tee -a "$LOG"; cancel; exit 1; }
  sleep 10
done
$BL "journalctl -u sitlbench --since '-6 min' --no-pager | grep -E 'SITL:|read back|armed|bridge' | tail -8; cat ~/sitlbench/status.json" | tee -a "$LOG"
say "parameters in: orchestrate.sh $RUN"
SID=$SID KEY=$K OUTD=$OUTD sh "$D/orchestrate.sh" "$RUN"
say "orchestrate.sh exit $?"
