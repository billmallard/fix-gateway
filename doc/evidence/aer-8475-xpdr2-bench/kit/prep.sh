#!/bin/sh
# AER-8475 (XPDR2): build the session directory on the Beelink. Run from that
# directory after copying in the kit, fgw-br.tar (`git archive <rev> src
# tests/plugins/tessera/panel.py`) and REV-br holding the rev. The bench
# checkout is not used: it may hold another agent's staged branch.
# Usage: sh prep.sh <X-Plane host> <X-Plane port>
set -eu
D=$(cd "$(dirname "$0")" && pwd)
cd "$D"
XPHOST=$1; XPPORT=$2
rm -rf fgw-br; mkdir fgw-br; tar -xf fgw-br.tar -C fgw-br
cp REV-br fgw-br/REV
rm -rf fcfg; cp -r fgw-br/src/fixgw/config fcfg
cp config/preferences.yaml.custom fcfg/
cp config/connections/compute.yaml fcfg/connections/compute.yaml
sed "s|SESSIONDIR|$D|" config/connections/tessera.yaml > fcfg/connections/tessera.yaml
sed "s/XPHOST/$XPHOST/; s/XPPORT/$XPPORT/" config/connections/xplane.yaml > fcfg/connections/xplane.yaml
sed -i "s/port: 3490/port: 3597/" fcfg/connections/netfix.yaml
# No flight plan keys: the xplane plugin's GPS steering adapter stays off
# (it needs FPLSTATE, FPLCRS, FPLCDI and GPSSRC), so this gateway never
# writes override_gps under the bench's own.
sed -i "/include: database\/flightplan.yaml/d" fcfg/database.yaml
echo "$XPHOST $XPPORT" > XP
grep -n "port" fcfg/connections/netfix.yaml | head -2
grep -n "ipaddress\|udp_\|vfr_code" fcfg/connections/xplane.yaml
grep -n "port\|page" fcfg/connections/tessera.yaml
grep -c "flightplan.yaml" fcfg/database.yaml || true
echo "prep: done br $(cat fgw-br/REV), X-Plane $XPHOST:$XPPORT"
