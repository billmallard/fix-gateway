#!/bin/sh
# AER-8758 (XPNAV1) dry run on the Beelink: sh dry.sh   (from the kit dir)
# fake_nav1.py on 127.0.0.1:49120, a private gateway from fgw/ (the branch)
# on netfix 3598, then nav1.py --dry pressing over netfix. ~6 min at --speed 3.
# FGW=<tree> RUNDIR=<name> for another tree (the A-B against dev).
set -u
D=$(cd "$(dirname "$0")/.." && pwd)
PY=$HOME/pyefis-venv/bin/python
W=$D/${RUNDIR:-dryrun}
FGW=${FGW:-$D/fgw}
rm -rf "$W"; mkdir -p "$W"
cp -r "$FGW/src/fixgw/config" "$W/config"
cp "$D/dry/preferences.yaml.custom" "$W/config/"
cp "$D/dry/dry_netfix.yaml" "$D/dry/dry_xplane.yaml" "$W/config/connections/"
rm -f "$W/config/flightplan_state.json"
"$PY" "$D/fake_nav1.py" --xp-port 49120 --speed 3 > "$W/fake.out" 2>&1 &
FAKE=$!
cd "$W"
env -u INVOCATION_ID PYTHONPATH="$FGW/src" "$PY" -c 'import sys; from fixgw.server import main; sys.exit(main())' \
    --config-file "$W/config/default.yaml" > "$W/gateway.log" 2>&1 &
GW=$!
sleep 8
cp "$D/nav1.py" "$D/xf5f.py" "$D/nfx.py" "$D/nfxdb.py" "$W/"
ln -s "$D/pyefis" "$W/pyefis"
timeout 900 "$PY" "$W/nav1.py" --dir "$W" --xp 127.0.0.1 --xp-port 49120 --rref-port 49122 \
    --nfx-port 3598 --tessera netfix --dry > "$W/nav1.out" 2>&1 &
NAV=$!
while kill -0 $NAV 2>/dev/null && [ ! -f "$W/DONE" ]; do sleep 5; done
touch "$W/STOP"; sleep 3
kill $NAV $GW $FAKE 2>/dev/null
grep -c '"PASS"' "$W/steps.jsonl"; grep -c '"FAIL"' "$W/steps.jsonl"
python3 -c "
import json
for l in open('$W/steps.jsonl'):
    r = json.loads(l); r.pop('snap', None); print(r['result'], r['step'], json.dumps({k: v for k, v in r.items() if k not in ('t', 'step', 'result')})[:300])"
