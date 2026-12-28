#!/bin/sh
# Put this tree's HEAD on the Beelink at ~/bench-scratch/AER-9185/fgw, and the
# plan beside it.
#   KEY=<beelink key> sh push.sh
set -eu
K=${KEY:?ssh key path}
T=$(git rev-parse --show-toplevel)
SHA=$(git -C "$T" rev-parse HEAD)
git -C "$T" archive --format=tar HEAD | ssh -o BatchMode=yes -i "$K" pyefis@10.110.10.241 \
  "rm -rf ~/bench-scratch/AER-9185/fgw; mkdir -p ~/bench-scratch/AER-9185/fgw; tar -x -C ~/bench-scratch/AER-9185/fgw; echo $SHA > ~/bench-scratch/AER-9185/fgw/HEAD_SHA; cd ~/bench-scratch/AER-9185; python3 fgw/doc/evidence/attexit1/plan.py plan.json; cat fgw/HEAD_SHA"
