#!/bin/sh
# XPSYNC1 (AER-8975) X-Plane session on the standing service, in ours with the
# xplane autopilot adapter targets only. Runs in the agent container (it holds
# XPBENCH_TOKEN). SITLBENCH1's orchestrate.sh (doc/evidence/aer-8757-sitlbench1),
# plus the staging this branch needs, and a teardown that puts the bench back:
#   1. bench-deploy.sh --ref fix-gateway=<this branch>: the bench fixgw runs it
#   2. this branch's sitlbench.py in ~/sitlbench/bin and the tagged commands
#      line in xplane.yaml.custom (both backed up), the service restarted: ours
#      now loads the adapter with commands: false
#   3. submit (external controller, data out to the relay's 49001, the id in
#      ~/sitlbench/flythrough), hold, drive.py, release, GO, follow
#   4. teardown: both files back from their backups, --restore=fix-gateway,
#      the service restarted, the files collected
#   KEY=<beelink key> BD=<bench-deploy.sh> sh orchestrate.sh RUN
#   SID=<id> KEY=<key> BD=<bench-deploy.sh> sh orchestrate.sh RUN   # re-attach
set -u
RUN=${1:?run name, e.g. x1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
BD=${BD:?bench-deploy.sh path}
BRANCH=aer-8975/xpsync1-targets
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-8975
CFG=makerplane/fixgw/config
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }
cancel() { say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"; }

$BL "systemctl is-active sitlbench; cat ~/sitlbench/mode" | tee -a "$LOG"
$BL "systemctl is-active sitlbench >/dev/null && grep -qx ours ~/sitlbench/mode" \
  || { say "the standing service is not running on ours: not submitting"; exit 1; }

STAGED=""
put_back() {
  # Each file back only from its own backup (rm, then cp: a cp over a file on
  # this box can skip the truncate). Then dev, then the service re-applies ours.
  $BL "cd ~; for p in sitlbench/bin/sitlbench.py $CFG/connections/xplane.yaml.custom; do b=~/$R/$RUN/bak/\$(basename \$p); if [ -f \$b ]; then rm -f \$p; cp -p \$b \$p; cmp \$b \$p && echo restored \$p; else echo no backup of \$p: left alone; fi; done" | tee -a "$LOG"
  if [ -n "$STAGED" ]; then
    $BL 'sh -s' < "$BD" -- --restore=fix-gateway --owner AVIONICS --issue AER-8975 2>&1 | tail -5 | tee -a "$LOG"
  fi
  # A sibling's staging claim (another repo) that --ref replaced goes back.
  $BL "if [ -f $R/$RUN/bak/bench-claim ]; then rm -f ~/.bench-claim; cp -p $R/$RUN/bak/bench-claim ~/.bench-claim; echo claim restored: \$(cat ~/.bench-claim | tr '\\n' ' '); fi; rm -f ~/.bench-session" | tee -a "$LOG"
  $BL "sudo -n systemctl restart sitlbench; sleep 20; systemctl is-active sitlbench fixgw; ~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py status | tail -1; cd ~/src/fix-gateway; git log --oneline -1" | tee -a "$LOG"
}

# 1-2. stage, and install the switch's targets-only line
if [ -z "${SID:-}" ]; then
  # The session marker (bench_deploy.md), and a sibling's claim kept aside.
  $BL "mkdir -p $R/$RUN/bak; if [ -f ~/.bench-claim ] && ! grep -qx issue=AER-8975 ~/.bench-claim; then cp -p ~/.bench-claim $R/$RUN/bak/bench-claim; echo kept aside: \$(cat ~/.bench-claim | tr '\\n' ' '); fi; printf 'owner=AVIONICS\\nissue=AER-8975\\nuntil=%s\\n' \$(date -u -d '+100 min' +%Y-%m-%dT%H:%M:%SZ) > ~/.bench-session; cat ~/.bench-session" | tee -a "$LOG"
  $BL 'sh -s' < "$BD" -- --ref fix-gateway=$BRANCH --owner AVIONICS --issue AER-8975 2>&1 | tail -8 | tee -a "$LOG"
  $BL "cd ~/src/fix-gateway && git rev-parse --abbrev-ref HEAD" | grep -qx "$BRANCH" \
    || { say "staging failed"; exit 1; }
  STAGED=1
  $BL "mkdir -p $R/$RUN/bak; cp -p ~/sitlbench/bin/sitlbench.py ~/$CFG/connections/xplane.yaml.custom $R/$RUN/bak/; rm -rf $R/kit; cp -r ~/src/fix-gateway/doc/evidence/aer-8975-xpsync1 $R/kit; cd ~/src/fix-gateway; git log --oneline -1; rm -f ~/sitlbench/bin/sitlbench.py; cp -p tools/sitl_bench/sitlbench.py ~/sitlbench/bin/sitlbench.py; cmp tools/sitl_bench/sitlbench.py ~/sitlbench/bin/sitlbench.py && echo sitlbench.py installed" | tee -a "$LOG"
  $BL "~/pyefis-venv/bin/python $R/kit/add_commands.py; sudo -n systemctl restart sitlbench; sleep 30; ~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py status | tail -1; journalctl -u fixgw --since '-2 min' --no-pager | grep -E 'targets only|autopilot source off' | tail -3" | tee -a "$LOG"
  $BL "~/pyefis-venv/bin/python ~/sitlbench/bin/sitlbench.py status | tail -1" | grep -q '"commands": false' \
    || { say "ours did not load commands: false"; put_back; exit 1; }
fi

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-8975', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49001', 'hold_s': 900}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || { put_back; exit 1; }
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"
drop_flythrough() {
  $BL "sed -i '/^$SID\$/d' ~/sitlbench/flythrough; echo flythrough: \$(cat ~/sitlbench/flythrough)" | tee -a "$LOG"
}
$BL "echo $SID >> ~/sitlbench/flythrough; cat ~/sitlbench/flythrough" | tee -a "$LOG"

teardown() {
  $BL "touch $R/$RUN/STOP" 2>/dev/null
  sleep 3
  drop_flythrough
  STAGED=${STAGED:-1}
  put_back
  scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
  scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN.out" "$OUTD/" 2>&1 | tee -a "$LOG"
  $BL "journalctl -u sitlbench --since '-3 hours' --no-pager" > "$OUTD/sitlbench.journal" 2>&1
  $BL "journalctl -u fixgw --since '-3 hours' --no-pager | grep -E 'xplane: autopilot|autopilot source|guidance' | tail -200" > "$OUTD/fixgw_autopilot.journal" 2>&1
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

# 2. the driver, detached (';' not '&&' before setsid: AER-7529)
$BL "cd $R; mkdir -p $RUN; setsid nohup ~/pyefis-venv/bin/python kit/drive.py ~/src/fix-gateway $RUN --go-file $RUN/GO > $RUN.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"

# 3. wait for READY (the settings checked in the hold)
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1))
  if $BL "test -f $R/$RUN/FAILED"; then
    say "driver FAILED: $($BL "cat $R/$RUN/FAILED")"; cancel
    $BL "tail -20 $R/$RUN.out" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s"; cancel
    $BL "tail -20 $R/$RUN.out" | tee -a "$LOG"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/$RUN/READY; echo; grep -E 'STEP|SYNC' $R/$RUN.out" | tee -a "$LOG"

# 4. release, then GO
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

# 5. follow until the session ends or the driver is done
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/$RUN/drive.log")"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/summary.json"; then
    say "driver done: ending the session"; cancel
    break
  fi
  sleep 20
done
say "final: $(get)"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
