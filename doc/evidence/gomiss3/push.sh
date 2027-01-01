#!/bin/sh
# GOMISS3 (AER-9472): put a pyEfis tree's committed src (the FPL page) and
# this kit on the Beelink at ~/bench-scratch/AER-9472, beside nothing that
# runs. The gateway flown is the bench's own, with this branch staged on it.
#   KEY=<beelink key> PYEFIS=<pyEfis checkout> [REF=origin/dev] sh push.sh
set -eu
K=${KEY:?ssh key path}
P=${PYEFIS:?pyEfis checkout}
REF=${REF:-origin/dev}
D=$(cd "$(dirname "$0")" && pwd)
SHA=$(git -C "$P" rev-parse "$REF")
BL="ssh -o BatchMode=yes -i $K pyefis@10.110.10.241"
$BL "rm -rf ~/bench-scratch/AER-9472/pyefis ~/bench-scratch/AER-9472/kit; mkdir -p ~/bench-scratch/AER-9472/pyefis ~/bench-scratch/AER-9472/kit"
git -C "$P" archive "$REF" src | $BL "tar -x -C ~/bench-scratch/AER-9472/pyefis; echo $SHA > ~/bench-scratch/AER-9472/pyefis/HEAD_SHA"
tar -C "$D" -cf - --exclude='m1*' --exclude='t1*' --exclude=__pycache__ . | $BL "tar -x -C ~/bench-scratch/AER-9472/kit"
$BL "cat ~/bench-scratch/AER-9472/pyefis/HEAD_SHA; ls ~/bench-scratch/AER-9472/kit"
