#!/bin/sh
# AER-8478 (GLIDE3): build the session directory on the Beelink. Run from that
# directory after copying in the kit and fgw-br.tar (`git archive <rev> src`
# of the GLIDE3 branch) with REV-br holding the rev. The bench checkout is not
# used: it may hold another agent's staged branch.
# Usage: sh prep.sh <X-Plane host> <X-Plane port>
set -eu
D=$(cd "$(dirname "$0")" && pwd)
cd "$D"
XPHOST=$1; XPPORT=$2
rm -rf fgw-br; mkdir fgw-br; tar -xf fgw-br.tar -C fgw-br
cp REV-br fgw-br/REV
rm -rf fcfg; cp -r fgw-br/src/fixgw/config fcfg
cp config/preferences.yaml.custom fcfg/
sed "s/XPHOST/$XPHOST/; s/XPPORT/$XPPORT/" config/connections/xplane.yaml > fcfg/connections/xplane.yaml
cp config/connections/glide.yaml fcfg/connections/glide.yaml
cat config/init_data/custom.ini.append >> fcfg/init_data/custom.ini
sed -i "s/port: 3490/port: 3593/" fcfg/connections/netfix.yaml
echo "$XPHOST $XPPORT" > XP
grep -n "port" fcfg/connections/netfix.yaml | head -2
grep -n "ipaddress\|udp_" fcfg/connections/xplane.yaml
grep -n "IAS.Vg" fcfg/init_data/custom.ini
grep -n "GLIDE" fcfg/preferences.yaml.custom
echo "prep: done br $(cat fgw-br/REV), X-Plane $XPHOST:$XPPORT"
