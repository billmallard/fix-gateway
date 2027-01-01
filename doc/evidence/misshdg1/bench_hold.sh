#!/bin/sh
# MISSHDG1 (AER-9630), as GOMISS3 (AER-9472): on the Beelink, under the bench lock for the whole flight. Keeps the
# bench gateway's flight plan state aside, holds the lock until the flight
# writes DONE or FAILED (or STOP), then puts the bench's own plan back (stop
# fixgw, restore the state file, start fixgw). The flight loads its own plan
# through the pyEfis FPL page, over the bus, as a pilot would.
#   setsid nohup timeout 2700 flock -w 600 /tmp/pyefis-bench.lock sh bench_hold.sh RUN_DIR &
# Writes RUN_DIR/LOCKED at once and RUN_DIR/RESTORED at the end.
# Adapted from fix-gateway doc/evidence/attexit1/bench_hold.sh (AER-9185).
set -u
RUN=$(cd "${1:?run dir}" && pwd)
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
touch "$RUN/LOCKED"
until [ -f "$RUN/DONE" ] || [ -f "$RUN/FAILED" ] || [ -f "$RUN/STOP" ]; do sleep 2; done
say "flight ended: $(ls "$RUN" | tr '\n' ' ')"
sleep 3
sudo systemctl stop fixgw.service
if [ -f "$RUN/fpl.before.json" ]; then cp -p "$RUN/fpl.before.json" "$ST"; else rm -f "$ST"; fi
sudo systemctl start fixgw.service
netfix_up && say "fixgw up with the bench's own plan" || say "netfix did not answer after the restore"
touch "$RUN/RESTORED"
