#!/bin/sh
# AER-8254: build the session directory on the Beelink. Run from that
# directory after copying in the kit and three archives: fgw-br.tar (this
# branch), fgw-dev.tar (fix-gateway dev) and pr.tar (pyEfis dev), each made
# with `git archive <rev>`, and REV-br, REV-dev, REV-pr holding their revs.
set -eu
D=$(cd "$(dirname "$0")" && pwd)
cd "$D"
cp ~/makerplane/pyefis/config/aircraft_profile.json profile.json
for s in br dev pr; do
    t=$s; [ $s != pr ] && t=fgw-$s
    rm -rf "$t"; mkdir "$t"; tar -xf "$t.tar" -C "$t"; cp "REV-$s" "$t/REV"
done
for s in br dev; do
    port=3594; udp=49044; [ $s = dev ] && { port=3595; udp=49045; }
    rm -rf "fcfg-$s"; cp -r "fgw-$s/src/fixgw/config" "fcfg-$s"
    cp config/preferences.yaml.custom "fcfg-$s/"
    cp config/init_data/custom.ini "fcfg-$s/init_data/"
    sed "s|__UDP_IN__|$udp|; s|__PROFILE__|$D/profile.json|" config/connections/xplane.yaml \
        > "fcfg-$s/connections/xplane.yaml"
    sed -i "s/3490/$port/" "fcfg-$s/connections/netfix.yaml"
    # The bench's own panel, on this gateway's port, opening on the Engine
    # tab (the tank gauges), with R Fuel on FUELQ2 (the bench binds it to
    # FUELQ1).
    rm -rf "pcfg-$s"; cp -r ~/makerplane/pyefis/config "pcfg-$s"
    sed -i "s/FixPort: 3490/FixPort: $port/" "pcfg-$s/main/default.yaml"
    python3 - "pcfg-$s/screens/managed.yaml" <<'PY'
import sys
p = sys.argv[1]
lines = open(p).read().split("\n")
i = next(i for i, l in enumerate(lines) if l.strip().lstrip("- ") == "type: tab_section")
j = next(j for j in range(i, len(lines)) if lines[j].strip() == "default_tab: 0")
lines[j] = lines[j].replace("default_tab: 0", "default_tab: 2")
k = next(k for k, l in enumerate(lines) if l.strip() == "name: R Fuel")
assert lines[k + 1].strip() == "dbkey: FUELQ1", lines[k + 1]
lines[k + 1] = lines[k + 1].replace("FUELQ1", "FUELQ2")
open(p, "w").write("\n".join(lines))
PY
done
grep -n "FixPort" pcfg-br/main/default.yaml pcfg-dev/main/default.yaml
grep -n "port" fcfg-br/connections/netfix.yaml fcfg-dev/connections/netfix.yaml | head -4
echo "prep: done"
