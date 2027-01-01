#!/bin/sh
# ILOOP4 (AER-9634): the bench gateway's flight plan, kept and put back. The
# flight writes its own plan into the bench engine over netfix for side A's
# NAV, and the engine persists it, so the bench's own plan is saved before and
# restored after (ATTEXIT1's bench_hold.sh): stop fixgw, put the file back,
# start fixgw, all under the bench lock.
#   sh bench_plan.sh save RUN_DIR
#   flock -w 600 /tmp/pyefis-bench.lock sh bench_plan.sh restore RUN_DIR
set -u
ST=$HOME/makerplane/fixgw/config/flightplan_state.json
RUN=$(cd "${2:?run dir}" && pwd)
case "${1:?save or restore}" in
  save)
    if [ -f "$ST" ]; then cp -p "$ST" "$RUN/fpl.before.json"; else : > "$RUN/fpl.before.none"; fi
    md5sum "$ST" 2>/dev/null | tee "$RUN/fpl.before.md5" ;;
  restore)
    if [ -f "$RUN/fpl.before.json" ] && cmp -s "$RUN/fpl.before.json" "$ST"; then
      echo "the bench's plan is unchanged"; exit 0
    fi
    cp -p "$ST" "$RUN/fpl.after.json" 2>/dev/null
    sudo systemctl stop fixgw.service
    if [ -f "$RUN/fpl.before.json" ]; then cp -p "$RUN/fpl.before.json" "$ST"; else rm -f "$ST"; fi
    sudo systemctl start fixgw.service
    i=0
    until python3 -c "import socket; socket.create_connection(('127.0.0.1', 3490), 2).close()" 2>/dev/null; do
      i=$((i+1)); [ $i -gt 90 ] && { echo "netfix did not answer after the restore"; exit 1; }; sleep 1
    done
    md5sum "$ST"; echo "the bench's own plan is back" ;;
esac
