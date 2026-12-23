#!/bin/sh
# AER-8763: build the session directory on the Beelink. Run from that
# directory after copying in the kit, fgw.tar (this branch's src/, made with
# `git archive`) and REV. The bench checkouts are not used: they may hold
# another agent's staged branch.
#   fcfg-shipped  the branch's shipped config as an install boots it (DEMO
#                 on), netfix moved to 3596
#   fcfg-driven   the same with DEMO, STATE_PERSIST and FLIGHTPLAN off, so
#                 drive.py is the only engine source, netfix on 3597
set -eu
D=$(cd "$(dirname "$0")" && pwd)
cd "$D"
rm -rf fgw; mkdir fgw; tar -xf fgw.tar -C fgw; cp REV fgw/REV
for s in shipped driven; do
    port=3596; [ $s = driven ] && port=3597
    rm -rf "fcfg-$s"; cp -r fgw/src/fixgw/config "fcfg-$s"
    [ $s = driven ] && cp preferences.yaml.custom "fcfg-$s/"
    sed -i "s/3490/$port/" "fcfg-$s/connections/netfix.yaml"
done
grep -n "port" fcfg-shipped/connections/netfix.yaml fcfg-driven/connections/netfix.yaml | head -4
echo "prep: done $(cat fgw/REV)"
