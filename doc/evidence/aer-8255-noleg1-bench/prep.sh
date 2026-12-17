#!/bin/sh
# AER-8255: build the session directory on the Beelink. Run from that
# directory after copying in the kit and three archives: fgw-br.tar (this
# branch's src/), fgw-dev.tar (fix-gateway dev's src/) and pr.tar (pyEfis
# dev's src/ and pyEfis.py), each made with `git archive <rev>`, and REV-br,
# REV-dev, REV-pr holding their revs. The bench checkouts are not used: they
# may hold another agent's staged branch.
set -eu
D=$(cd "$(dirname "$0")" && pwd)
cd "$D"
for s in br dev pr; do
    t=$s; [ $s != pr ] && t=fgw-$s
    rm -rf "$t"; mkdir "$t"; tar -xf "$t.tar" -C "$t"; cp "REV-$s" "$t/REV"
done
for s in br dev; do
    port=3598; [ $s = dev ] && port=3599
    rm -rf "fcfg-$s"; cp -r "fgw-$s/src/fixgw/config" "fcfg-$s"
    cp preferences.yaml.custom "fcfg-$s/"
    sed -i "s/3490/$port/" "fcfg-$s/connections/netfix.yaml"
    # The bench's KHKY-KMYR plan, restored with no leg active: the state a
    # gateway restart leaves when the plan was never activated.
    python3 - ~/makerplane/fixgw/config/flightplan_state.json "fcfg-$s/flightplan_state.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d.update(mode="NONE", act_leg=0, from_point=None, to_point=None, suspended=False, obs_crs=None,
         apr=0, map_suspended=False, missed=False, leg_phase=None, hold_entry=None,
         turning=False, turn_arc=None, df_turn=None)
json.dump(d, open(sys.argv[2], "w"))
print(d["name"], [w["id"] for w in d["route"]])
PY
    rm -rf "pcfg-$s"; cp -r ~/makerplane/pyefis/config "pcfg-$s"
    sed -i "s/FixPort: 3490/FixPort: $port/" "pcfg-$s/main/default.yaml"
done
grep -n "FixPort" pcfg-br/main/default.yaml pcfg-dev/main/default.yaml
grep -n "port" fcfg-br/connections/netfix.yaml fcfg-dev/connections/netfix.yaml | head -4
echo "prep: done br $(cat fgw-br/REV) dev $(cat fgw-dev/REV) pyEfis $(cat pr/REV)"
