#!/bin/sh
# FGCMON (AER-8623) X-Plane session orchestrator, SITLNAV1's (AER-8624) and
# SITLAP1's (AER-8434). Runs in the
# agent container: it holds XPBENCH_TOKEN, and the bench service admits only
# the QNAP. The Beelink runs SITL and the private gateway (session.py).
#   KEY=<beelink key> sh orchestrate.sh RUN           # submit, hold, start, release, follow
#   SID=<id> KEY=<key> sh orchestrate.sh RUN          # an already-submitted session
# Before: the session tree at ~/bench-scratch/AER-8623/fgw on the Beelink
# (git archive), the AFC8b kit at ~/bench-scratch/AER-8093.
set -u
RUN=${1:?run name, e.g. run1}
D=$(cd "$(dirname "$0")" && pwd)
B=http://10.110.10.167:8770
H="Authorization: Bearer ${XPBENCH_TOKEN:?}"
K=${KEY:?ssh key path}
THROTTLE=${THROTTLE:-65}
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
R=bench-scratch/AER-8623
KIT=bench-scratch/AER-8093
OUTD=${OUTD:-$D/$RUN}
mkdir -p "$OUTD"
LOG=$OUTD/orch.log
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }
get() { curl -s -m 20 -H "$H" "$B/sessions/$SID"; }
field() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().replace(chr(92), '/')); print(d.get('$1'))"; }

if [ -z "${SID:-}" ]; then
  REQ=$(python3 -c "import json; print(json.dumps({'profile_yaml': open('$D/profile.yaml').read(), 'issue': 'AER-8623', 'aircraft': 'sr22', 'controller': {'kind': 'external', 'data_out': '10.110.10.241:49005', 'hold_s': 600}}))")
  OUT=$(curl -s -m 20 -X POST -H "$H" -H 'Content-Type: application/json' "$B/sessions" -d "$REQ")
  say "submit: $OUT"
  SID=$(echo "$OUT" | field id)
  [ "$SID" != None ] || exit 1
fi
say "session $SID"
echo "$SID" > "$OUTD/sid"

# 1. wait for the hold
while :; do
  S=$(get); ST=$(echo "$S" | field state); PH=$(echo "$S" | field phase)
  case "$ST" in queued|flying) ;; *) say "session ended before the hold: $S"; exit 1;; esac
  [ "$PH" = holding ] && break
  sleep 10
done
say "holding: starting SITL and the private gateway on the Beelink"

# Another SITL kit on the Beelink (THR0, a dry run) would take X-Plane's
# data on 49005: never release the sim then.
if $BL "ss -ulpn | grep -q ':49005 '"; then
  say "UDP 49005 busy on the Beelink: cancel $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"
  $BL "ss -ulpn | grep ':49005 '" | tee -a "$LOG"
  exit 1
fi

# The glass goes to the private gateway: the bench's pyEfis reads
# 127.0.0.1:3490, so the bench gateway stops for the session and starts again
# at the end, whatever happens.
restore() { $BL "sudo -n systemctl start fixgw; systemctl is-active fixgw" | tee -a "$LOG"; }
trap restore EXIT
$BL "sudo -n systemctl stop fixgw; systemctl is-active fixgw" | tee -a "$LOG"

# 2. SITL + gateway + driver, detached (';' not '&&' before setsid: AER-7529)
$BL "cd $R; rm -rf $RUN; mkdir -p $RUN; setsid nohup ~/pyefis-venv/bin/python fgw/doc/evidence/aer-8623-fgcmon/xplane/session.py fgw $RUN --binary ~/$KIT/arduplane --params ~/$KIT/plane.parm,~/$KIT/sr22.parm --set-params fgw/doc/evidence/aer-8434-sitlap1/sr22_afc8b_tune.parm,fgw/doc/evidence/aer-8434-sitlap1/sitlap1.parm --xplane 10.110.10.167 --throttle $THROTTLE --netfix-port 3490 --leg-nm 5 --offset-nm 1.0 --skip-takeoff --go-file $RUN/GO > $RUN.out 2>&1 < /dev/null & echo started" | tee -a "$LOG"

# 3. wait for READY (SITL has X-Plane's data, armed, FBWA, gateway up, AP offered)
n=0
until $BL "test -f $R/$RUN/READY"; do
  n=$((n+1))
  if $BL "test -f $R/$RUN/FAILED"; then
    # The kit judged it unsafe to fly: never release, cancel now.
    say "kit FAILED: $($BL "cat $R/$RUN/FAILED") -- cancel $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"
    $BL "tail -30 $R/$RUN/session.log; tail -20 $R/$RUN/sitl/sitl.log" | tee -a "$LOG"
    exit 1
  fi
  if [ $n -gt 50 ]; then
    say "no READY in 500 s: cancel $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"
    $BL "tail -30 $R/$RUN/session.log; tail -20 $R/$RUN/sitl/sitl.log" | tee -a "$LOG"
    $BL "touch $R/$RUN/STOP"
    exit 1
  fi
  sleep 10
done
$BL "cat $R/$RUN/READY; echo; tail -5 $R/$RUN/session.log" | tee -a "$LOG"

# 4. release, then GO for the driver
say "release: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/release")"
$BL "touch $R/$RUN/GO"
say "GO written"

# 5. follow until the session ends or the driver is done
while :; do
  S=$(get); ST=$(echo "$S" | field state)
  say "state=$ST phase=$(echo "$S" | field phase) | $($BL "tail -1 $R/$RUN/session.log")"
  [ "$ST" = flying ] || break
  if $BL "test -f $R/$RUN/summary.json"; then
    say "driver done: ending the session"
    say "cancel: $(curl -s -m 20 -X POST -H "$H" "$B/sessions/$SID/cancel")"
    break
  fi
  sleep 20
done
say "final: $(get)"
curl -s -m 30 -H "$H" "$B/sessions/$SID/timeline" > "$OUTD/timeline.jsonl"
curl -s -m 60 -H "$H" "$B/sessions/$SID/truth" > "$OUTD/truth.jsonl"
$BL "touch $R/$RUN/STOP"
sleep 5
scp -o BatchMode=yes -i "$K" -q -r "pyefis@10.110.10.241:$R/$RUN/*" "$OUTD/" 2>&1 | tee -a "$LOG"
scp -o BatchMode=yes -i "$K" -q "pyefis@10.110.10.241:$R/$RUN.out" "$OUTD/" 2>&1 | tee -a "$LOG"
say "collected into $OUTD"
