#!/bin/sh
# AER-8363: build the session directory on the Beelink. Run from that
# directory after copying in the kit and two archives: fgw-br.tar (this
# branch's src/) and pr.tar (pyEfis dev's src/ and pyEfis.py), each made
# with `git archive <rev>`, and REV-br, REV-pr holding their revs. The bench
# checkouts are not used: they may hold another agent's staged branch.
# Usage: sh prep.sh <X-Plane host> <X-Plane port>
set -eu
D=$(cd "$(dirname "$0")" && pwd)
cd "$D"
XPHOST=$1; XPPORT=$2
for t in fgw-br pr; do
    rm -rf "$t"; mkdir "$t"; tar -xf "$t.tar" -C "$t"
done
cp REV-br fgw-br/REV; cp REV-pr pr/REV
rm -rf fcfg; cp -r fgw-br/src/fixgw/config fcfg
cp config/preferences.yaml.custom fcfg/
sed "s/XPHOST/$XPHOST/; s/XPPORT/$XPPORT/" config/connections/xplane.yaml > fcfg/connections/xplane.yaml
sed -i "s/port: 3490/port: 3593/" fcfg/connections/netfix.yaml
rm -rf pcfg; cp -r ~/makerplane/pyefis/config pcfg
sed -i "s/FixPort: 3490/FixPort: 3593/" pcfg/main/default.yaml
echo "$XPHOST $XPPORT" > XP
grep -n "FixPort" pcfg/main/default.yaml
grep -n "port" fcfg/connections/netfix.yaml | head -2
grep -n "ipaddress\|udp_" fcfg/connections/xplane.yaml
echo "prep: done br $(cat fgw-br/REV) pyEfis $(cat pr/REV), X-Plane $XPHOST:$XPPORT"
