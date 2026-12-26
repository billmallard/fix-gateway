#!/bin/sh
# AER-8931 (WOLD1, fix-gateway#592) bench check, run on the Beelink by
# sim_follow.py while our X-Plane session flies.
#   start: wait until X-Plane feeds the bench gateway, then
#     A = dev before WOLD1 (aer-8931/bench-base, 09a30237) staged by
#         bench-deploy, which restarts fixgw: the baseline;
#     B = fix-gateway restored to the bench's dev, which has WOLD1 since
#         #708 merged (7998420b), with a routine deploy first if it lacks it;
#     in each phase, 90 s after the restart: a scan of every key, the
#     handover probe on MAGVAR (X-Plane's), the flag-only probe on AOA
#     (X-Plane's), a second scan, a frame, and the journal's writer lines.
#   stop: fix-gateway back to what it was, only if this kit staged it.
#   dry:  one scan on whatever runs now; nothing written, nothing restarted.
set -u
D=$(cd "$(dirname "$0")" && pwd)
BR=aer-8931/bench-base
FIX=7998420b
PY=python3
export DISPLAY=:0
say() { echo "$(date -u +%FT%TZ) $*"; }
grab() { ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0.0+0,0 -frames:v 1 "$D/$1.png" && say "frame $D/$1.png"; }
prov() {
  say "$1"
  for r in ~/src/fix-gateway ~/src/pyEfis; do echo "  $r $(git -C $r rev-parse --abbrev-ref HEAD) $(git -C $r rev-parse --short HEAD)"; done
  echo "  fixgw $(systemctl show -p MainPID -p ActiveEnterTimestamp fixgw.service | tr '\n' ' ')"
  echo "  pyefis $(systemctl --user show -p MainPID -p ActiveEnterTimestamp pyefis.service | tr '\n' ' ')"
  echo "  sitlbench mode $(cat ~/sitlbench/mode 2>/dev/null)"
}
lat() { printf '@rLAT\n' | timeout 5 nc -q 2 127.0.0.1 3490 2>/dev/null | head -1; }
wait_live() {  # LAT fresh from X-Plane, on a fixgw that has not restarted for 60 s
  n=0; pid=""; since=0
  while [ $n -lt 900 ]; do
    p=$(systemctl show -p MainPID --value fixgw.service)
    if [ "$p" != "$pid" ]; then pid=$p; since=$n; fi
    case "$(lat)" in
      *";00000") [ $((n - since)) -ge 60 ] && { say "live: LAT fresh, fixgw $pid steady $((n - since)) s"; return 0; } ;;
    esac
    sleep 5; n=$((n+5))
  done
  say "live: no fresh LAT on a steady fixgw in 900 s ($(lat))"; return 1
}
claim_state() {
  f=$HOME/.bench-claim
  [ -f "$f" ] || { echo free; return; }
  iss=$(sed -n 's/^issue=//p' "$f" | head -1)
  [ "$iss" = AER-8931 ] && { echo free; return; }
  echo "held $iss $(sed -n 's/^repo=//p' "$f" | head -1)@$(sed -n 's/^branch=//p' "$f" | head -1)"
}
writers() {  # the second-writer lines of the running fixgw
  pid=$(systemctl show -p MainPID --value fixgw.service)
  say "$1: writer lines in fixgw $pid's journal"
  journalctl _PID=$pid --no-pager 2>/dev/null | grep "second writer" | sed 's/^/    /'
}
phase() {  # phase <label>: measure the running fixgw
  sleep 90
  prov "$1 +90 s"
  $PY "$D/probe.py" scan "$1-1" >> "$D/probe.jsonl"
  $PY "$D/probe.py" handover "$1" MAGVAR >> "$D/probe.jsonl"
  $PY "$D/probe.py" flagonly "$1" AOA >> "$D/probe.jsonl"
  $PY "$D/probe.py" scan "$1-2" >> "$D/probe.jsonl"
  grab "$1"
  writers "$1"
  prov "$1 end"  # another run may stage over the bench mid-phase
}
case ${1:-} in
start)
  rm -f "$D/STAGED"
  prov start
  wait_live || exit 1
  c=$(claim_state)
  if [ "$c" != free ]; then say "A: bench claim $c: not staging"; exit 8; fi
  sh "$D/bench-deploy.sh" --ref fix-gateway=$BR --owner AVIONICS --issue AER-8931 > "$D/deploy-up.log" 2>&1
  rc=$?
  tail -12 "$D/deploy-up.log"
  say "A: bench-deploy --ref exit $rc; fixgw at $(git -C ~/src/fix-gateway rev-parse --short HEAD)"
  [ $rc -eq 0 ] || exit $rc
  echo "$BR" > "$D/STAGED"
  git -C ~/src/fix-gateway merge-base --is-ancestor $FIX HEAD && say "A: WARNING the base has WOLD1"
  phase A_base
  sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-8931 > "$D/deploy-down.log" 2>&1
  say "B: bench-deploy --restore=fix-gateway exit $?"; grep -i "heads now" -A3 "$D/deploy-down.log"
  rm -f "$D/STAGED"
  if ! git -C ~/src/fix-gateway merge-base --is-ancestor $FIX HEAD; then
    sh "$D/bench-deploy.sh" --owner AVIONICS --issue AER-8931 > "$D/deploy-dev.log" 2>&1
    say "B: routine deploy exit $?"
  fi
  if git -C ~/src/fix-gateway merge-base --is-ancestor $FIX HEAD; then
    say "B: fixgw at $(git -C ~/src/fix-gateway rev-parse --short HEAD), has WOLD1"
  else
    say "B: fixgw at $(git -C ~/src/fix-gateway rev-parse --short HEAD) LACKS WOLD1; measuring anyway"
  fi
  flock -w 900 /tmp/pyefis-bench.lock sh -c "sudo -n systemctl restart fixgw.service; sleep 6; systemctl --user restart pyefis.service; sleep 20"
  say "B: fixgw restarted"
  phase B_wold1
  say "start done"
  ;;
start-b)  # run 2: phase B only, nothing staged (another issue held the bench claim)
  prov start-b
  wait_live || exit 1
  git -C ~/src/fix-gateway merge-base --is-ancestor $FIX HEAD || { say "B: checkout lacks WOLD1"; exit 1; }
  flock -w 900 /tmp/pyefis-bench.lock sh -c "sudo -n systemctl restart fixgw.service"
  say "B: fixgw restarted on $(git -C ~/src/fix-gateway rev-parse --short HEAD) (pyEfis left as it is)"
  phase B_wold1
  say "start-b done"
  ;;
live-now)  # run 3: sessions error at ~90 s today, so no restart: fixgw is
  # already running on dev with WOLD1 when X-Plane starts (the session-start
  # handover case); probe as soon as LAT is fresh.
  prov live-now
  if [ -n "${2:-}" ]; then  # run 4: wait for OUR session, not any X-Plane feed
    n=0
    until [ "$(curl -s -m 8 http://10.110.10.167:8770/health | python3 -c 'import json,sys; print((json.load(sys.stdin).get("flying") or {}).get("id"))' 2>/dev/null)" = "$2" ]; do
      n=$((n+1)); [ $n -gt 900 ] && { say "session $2 never flew"; exit 1; }; sleep 5
    done
    say "session $2 flying"; prov "live-now $2"
  fi
  git -C ~/src/fix-gateway merge-base --is-ancestor $FIX HEAD || { say "checkout lacks WOLD1"; exit 1; }
  n=0
  until case "$(lat)" in *";00000") true ;; *) false ;; esac; do
    n=$((n+1)); [ $n -gt 600 ] && { say "no fresh LAT in 600 s"; exit 1; }; sleep 1
  done
  say "live: LAT fresh"
  sleep 5
  $PY "$D/probe.py" scan C_live-1 >> "$D/probe.jsonl"
  $PY "$D/probe.py" handover C_live MAGVAR >> "$D/probe.jsonl"
  $PY "$D/probe.py" flagonly C_live AOA >> "$D/probe.jsonl"
  $PY "$D/probe.py" scan C_live-2 >> "$D/probe.jsonl"
  say "LAT now $(lat)"
  grab C_live
  writers C_live
  prov "live-now end"
  ;;
stop)
  if [ -f "$D/STAGED" ]; then
    sh "$D/bench-deploy.sh" --restore=fix-gateway --owner AVIONICS --issue AER-8931 > "$D/deploy-down.log" 2>&1
    say "stop: bench-deploy --restore=fix-gateway exit $?"
    grep -i "heads now" -A3 "$D/deploy-down.log"
    rm -f "$D/STAGED"
  else
    say "stop: nothing staged by this kit; no --restore"
  fi
  prov stop
  ;;
dry)
  prov dry
  $PY "$D/probe.py" scan dry >> "$D/dry.jsonl"
  writers dry
  say "claim $(claim_state)"
  ;;
esac
