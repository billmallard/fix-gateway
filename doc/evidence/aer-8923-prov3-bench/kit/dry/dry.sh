#!/bin/sh
# PROV3 (AER-8923) dry run: sh dry/dry.sh <fix-gateway tree> <run dir>
# fake_xp.py on 127.0.0.1:49130, a private gateway from the tree (netfix
# 3599, the xplane plugin with the tree's shipped dataref_writes, compute),
# then hsi.py against both. PY=<python> for another interpreter.
set -u
K=$(cd "$(dirname "$0")/.." && pwd)
FGW=$(cd "$1" && pwd)
W=$2
PY=${PY:-python3}
rm -rf "$W"; mkdir -p "$W"
W=$(cd "$W" && pwd)
cp -r "$FGW/src/fixgw/config" "$W/config"
cp "$K/dry/preferences.yaml.custom" "$W/config/"
cp "$K/dry/dry_netfix.yaml" "$W/config/connections/"
"$PY" - "$FGW" "$K/dry/dry_xplane.yaml" "$W/config/connections/dry_xplane.yaml" <<'PYEOF'
import sys, yaml
shipped = yaml.safe_load(open(sys.argv[1] + "/src/fixgw/config/connections/xplane.yaml"))
cfg = yaml.safe_load(open(sys.argv[2]))
cfg["xplane"]["dataref_writes"] = shipped["xplane"]["dataref_writes"]
print("dataref_writes:", cfg["xplane"]["dataref_writes"])
yaml.safe_dump(cfg, open(sys.argv[3], "w"))
PYEOF
"$PY" "$K/fake_xp.py" --port 49130 > "$W/fake.out" 2>&1 &
FAKE=$!
cd "$W"
env PYTHONPATH="$FGW/src:${EXTRA_PATH:-}" "$PY" -c 'import sys; from fixgw.server import main; sys.exit(main())' \
    --config-file "$W/config/default.yaml" > "$W/gateway.log" 2>&1 &
GW=$!
sleep 10
timeout 120 "$PY" "$K/hsi.py" --dir "$W" --xp 127.0.0.1 --xp-port 49130 --rref-port 49132 \
    --nfx-port 3599 --fixgw "$(git -C "$FGW" log -1 --format=%h)" > "$W/hsi.out" 2>&1
kill $GW $FAKE 2>/dev/null
sleep 2
echo "PASS $(grep -c '"PASS"' "$W/steps.jsonl") FAIL $(grep -c '"FAIL"' "$W/steps.jsonl")"
