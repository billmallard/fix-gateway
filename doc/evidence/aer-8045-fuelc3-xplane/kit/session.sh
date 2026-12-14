#!/bin/sh
# AER-8045 sim_follow hooks: start|stop the scratch fixgw and the logger.
D=$HOME/bench-scratch/aer8045
cd $D || exit 1
PY=$HOME/pyefis-venv/bin/python
case "$1" in
start)
  rm -f STOP
  # Not "python -m fixgw.server": that runs main_setup twice and loads every
  # plugin twice. The installed fixgw entry point calls main() once.
  PYTHONPATH=$D/src setsid nohup $PY -c "import sys; sys.argv=['fixgw','--config-file','$D/config/default.yaml']; from fixgw.server import main; main()" \
      > fixgw.log 2>&1 < /dev/null &
  echo $! > fixgw.pid
  sleep 6
  setsid nohup $PY $D/logger.py > logger.out 2>&1 < /dev/null &
  echo $! > logger.pid
  echo "$(date -u +%FT%TZ) started fixgw $(cat fixgw.pid) logger $(cat logger.pid)" >> events.log
  ;;
stop)
  touch STOP
  sleep 3
  for p in logger fixgw; do
    pid=$(cat $p.pid 2>/dev/null)
    if [ -n "$pid" ] && [ "$(readlink /proc/$pid/cwd)" = "$D" ]; then kill -TERM $pid; fi
  done
  sleep 3
  echo "$(date -u +%FT%TZ) stopped" >> events.log
  ;;
esac
