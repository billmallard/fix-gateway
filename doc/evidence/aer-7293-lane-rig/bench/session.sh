# AER-7293 (LRIG0) sim-bench hooks for sim_follow.py: the three scenarios with
# truth from X-Plane.   sh session.sh start|stop
#
# start: detached, wait 60 s for the flight to settle, then run each scenario
#        with --xp (read-only RREF on UDP 49073) into ../runs/xplane/<name>.
#        Private gateways on netfix 3495/3496 and ptys only: the bench's own
#        fixgw, pyEfis and configs are not touched or restarted.
# stop:  if the runs are still going when the session ends, stop them; a run
#        cut short fails its judge, which is the honest record.
#
# Expects, beside the scratch dir: fgw/ (this branch), deps/ (dronecan, which
# the bench venv lacks).
D=$(cd "$(dirname "$0")" && pwd)
S=$HOME/bench-scratch/aer7293
PY=$HOME/pyefis-venv/bin/python
E=$S/fgw/doc/evidence/aer-7293-lane-rig
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
case "$1" in
start)
    setsid sh -c "echo \$\$ > '$D/runs.pid'; sleep 60; \
      for n in mavlink_roll_drift onspeed_alt_lag dronecan_ias_bias_health; do \
        rm -rf '$S/runs/xplane/'\$n; \
        PYTHONPATH='$S/deps' '$PY' '$E/bench/run_scenario.py' '$E/scenarios/'\$n.yaml \
          '$S/runs/xplane/'\$n --xp 10.110.10.167 --python '$PY' > '$S/runs_xplane_'\$n.out 2>&1; \
        echo \"\$(date -u +%FT%TZ) \$n rc=\$?\" >> '$D/session.log'; \
      done; touch '$D/RUNS_DONE'" > "$D/runs.out" 2>&1 < /dev/null &
    sleep 2
    say "start: scenario runs pid $(cat "$D/runs.pid"), first in 60 s"
    ;;
stop)
    if [ -f "$D/RUNS_DONE" ]; then
        say "stop: runs had finished"
    else
        # The loop's process group: the shell, its sleep and the runner, which
        # stops its gateways, hub and recorder on SIGTERM.  (dash's kill
        # rejects a negative pid, so pkill -g.)
        pkill -TERM -g "$(cat "$D/runs.pid")"
        say "stop: runs still going at session end; stopped"
    fi
    ;;
esac
