#!/bin/sh
# ATTEXIT1: on the Beelink, under the bench lock for the whole flight. Puts
# plan.py's plan in the bench gateway's flight plan engine (stop fixgw, swap
# the state file, start fixgw), holds the lock until the flight writes DONE or
# FAILED (or STOP, or the timeout), then puts the bench's own plan back the
# same way. Nothing else on the bench changes.
#   setsid nohup timeout 2700 flock -w 600 /tmp/pyefis-bench.lock sh bench_hold.sh RUN_DIR PLAN_JSON &
# Writes RUN_DIR/LOCKED once the plan is in and netfix answers, and
# RUN_DIR/RESTORED at the end. The bench's file is kept as RUN_DIR/fpl.before.json.
set -u
RUN=$(cd "${1:?run dir}" && pwd)
PLAN=$(cd "$(dirname "${2:?plan json}")" && pwd)/$(basename "$2")
ST=$HOME/makerplane/fixgw/config/flightplan_state.json
say() { echo "$(date -u +%FT%TZ) $*" >> "$RUN/bench_hold.log"; }
netfix_up() {
  i=0
  while [ $i -lt 90 ]; do
    if python3 -c "import socket; socket.create_connection(('127.0.0.1', 3490), 2).close()" 2>/dev/null; then
      return 0
    fi
    i=$((i+1)); sleep 1
  done
  return 1
}
say "lock held"
if [ -f "$ST" ]; then cp -p "$ST" "$RUN/fpl.before.json"; else : > "$RUN/fpl.before.none"; fi
sudo systemctl stop fixgw.service
cp "$PLAN" "$ST"
sudo systemctl start fixgw.service
if netfix_up; then say "fixgw up with the plan"; else say "netfix did not answer in 90 s"; fi
sleep 5
touch "$RUN/LOCKED"
until [ -f "$RUN/DONE" ] || [ -f "$RUN/FAILED" ] || [ -f "$RUN/STOP" ]; do sleep 2; done
say "flight ended: $(ls "$RUN" | tr '\n' ' ')"
sleep 3
sudo systemctl stop fixgw.service
if [ -f "$RUN/fpl.before.json" ]; then cp -p "$RUN/fpl.before.json" "$ST"; else rm -f "$ST"; fi
sudo systemctl start fixgw.service
netfix_up && say "fixgw up with the bench's own plan" || say "netfix did not answer after the restore"
touch "$RUN/RESTORED"
