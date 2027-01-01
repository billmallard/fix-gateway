#!/bin/sh
# Put a fix-gateway tree on the Beelink at ~/bench-scratch/AER-9183/<dir>:
# this branch's HEAD at fgw, or another ref (dev, for the A-B) at its own dir.
#   KEY=<beelink key> sh push.sh                 # HEAD -> fgw
#   KEY=<beelink key> sh push.sh origin/dev dev  # origin/dev -> dev
set -eu
K=${KEY:?ssh key path}
REF=${1:-HEAD}
DIR=${2:-fgw}
T=$(git rev-parse --show-toplevel)
SHA=$(git -C "$T" rev-parse "$REF")
git -C "$T" archive --format=tar "$REF" | ssh -o BatchMode=yes -i "$K" pyefis@10.110.10.241 \
  "rm -rf ~/bench-scratch/AER-9183/$DIR; mkdir -p ~/bench-scratch/AER-9183/$DIR; tar -x -C ~/bench-scratch/AER-9183/$DIR; echo $SHA > ~/bench-scratch/AER-9183/$DIR/HEAD_SHA; cat ~/bench-scratch/AER-9183/$DIR/HEAD_SHA"
