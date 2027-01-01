#!/bin/sh
# ILOOP4 (AER-9634): the box, our own inner loop, beside the core side's private
# gateway (gateway.sh), on ILOOP3's t3 gains, the ones the tune sequence set for
# X-Plane's SR22 (../iloop3/t3/tune.json.gz). It builds the core with the
# Beelink's cc into <home>/ilcore.
#   sh box.sh <tree> <home>
# A kill of the pid in <home>/box.pid stops it (it lets go first). XP, XP_PORT
# and PY as in gateway.sh.
set -eu
TREE=$(cd "${1:?fix-gateway tree}" && pwd)
HOME_DIR=$(cd "${2:?the core side's home}" && pwd)
XP=${XP:-10.110.10.167}
XP_PORT=${XP_PORT:-49000}
PY=${PY:-$HOME/pyefis-venv/bin/python}
gzip -dc "$TREE/doc/evidence/iloop3/t3/tune.json.gz" > "$HOME_DIR/tune.json"
ILCORE_CACHE=$HOME_DIR/ilcore PYTHONPATH=$TREE/src "$PY" -m fixgw.ilbox \
    --xplane "$XP" --xplane-port "$XP_PORT" --gateway 127.0.0.1:3492 --params "$HOME_DIR/tune.json" \
    > "$HOME_DIR/box.log" 2>&1 &
echo $! > "$HOME_DIR/box.pid"
echo "box pid $(cat "$HOME_DIR/box.pid")"
