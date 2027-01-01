#!/bin/sh
# ILOOP4 (AER-9634): put this tree's HEAD on the Beelink at ~/bench-scratch/AER-9634/fgw.
#   KEY=<beelink key> sh push.sh
set -eu
K=${KEY:?ssh key path}
T=$(git rev-parse --show-toplevel)
SHA=$(git -C "$T" rev-parse HEAD)
git -C "$T" archive --format=tar HEAD | ssh -o BatchMode=yes -i "$K" pyefis@10.110.10.241 \
  "rm -rf ~/bench-scratch/AER-9634/fgw; mkdir -p ~/bench-scratch/AER-9634/fgw; tar -x -C ~/bench-scratch/AER-9634/fgw; echo $SHA > ~/bench-scratch/AER-9634/fgw/HEAD_SHA; cat ~/bench-scratch/AER-9634/fgw/HEAD_SHA"
