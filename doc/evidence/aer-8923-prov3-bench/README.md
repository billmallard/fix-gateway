# AER-8923 (PROV3): X-Plane's HSI source follows NAVSRC with XPHSISRC gone

fix-gateway#320. `XPHSISRC` was X-Plane's `HSI_source_select` numbering, a catalog key made from `NAVSRC` by a shared
compute remap and read only by the xplane plugin. The branch retires it: `dataref_writes` sends `NAVSRC` itself through
a `{code: value}` table (`{0: 0, 1: 1, 2: 2, 3: 2}`). The pilot should see no change. Only the bus loses a key.

This directory holds the bench kit and its runs.

## Result

### Live X-Plane

Not flown yet. The sim window is 23:00-06:00 Central, and the branch was ready at 10:00 Central on 2026-12-25. The
kit below flies in the next window.

### Dry run: the kit against a stand-in X-Plane, branch and dev

`kit/dry/dry.sh` in the agent sandbox, 2026-12-25. `kit/fake_xp.py` on loopback stands in for X-Plane: it applies
DREF writes and streams RREF subscriptions. A private gateway runs from each tree, with netfix on 3599, the xplane
plugin carrying that tree's shipped `dataref_writes`, and compute. `kit/hsi.py` runs against both. This proves the
plumbing only. The stand-in says nothing about what X-Plane does.

| Step | branch (`dry-branch/`) | dev `09a30237` (`dry-dev/`) |
|---|---|---|
| shipped `dataref_writes` | `NAVSRC: [HSI_source_select_pilot, {0: 0, 1: 1, 2: 2, 3: 2}]` | `XPHSISRC: HSI_source_select_pilot` |
| ready: netfix `@rXPHSISRC` | `@rXPHSISRC!001` (no such key) | `@rXPHSISRC;2.0;00000` |
| N0 NAVSRC 0 (NAV1) | HSI source 0 in 0.20 s | 0 in 0.05 s |
| N1 NAVSRC 1 (NAV2) | 1 in 0.15 s | 1 in 0.11 s |
| N2 NAVSRC 3 (GPS2) | 2 in 0.10 s | 2 in 0.21 s |
| N3 NAVSRC 1 | 1 in 0.11 s | 1 in 0.20 s |
| N4 NAVSRC 2 (GPS) | 2 in 0.20 s | 2 in 0.21 s |
| N5 NAVSRC 0 | 0 in 0.15 s | 0 in 0.20 s |
| S: the sim's source moved to NAV1 by DREF, NAVSRC 2 | back on 2 in 1.97 s | back on 2 in 2.07 s |

The branch ran from its working tree before the first commit, so its `hsi.out` names dev's head. The only change
made after it is the wording of compute's remap error, which the shipped config never reaches.

Both trees pass 8 of 8, so the behaviour is kept. On dev, compute's remap fills `XPHSISRC`, and on the branch the
plugin's table does the same job. The test that fails on dev is the plugin test,
`tests/plugins/xplane/test_xplane_navsrc_hsi.py`. With no compute running and no `XPHSISRC` in the database, a
`NAVSRC` change sends the HSI DREF. That test fails 5 of 7 on dev and passes 7 of 7 on the branch.

## The kit (`kit/`)

`kit/prov3.yaml` is an **external-controller** sim-bench session (AFC8b): an air start only, held paused. The whole
check runs in the hold, because DREF-set state moves while X-Plane is paused (AER-8475). The session is never released.

- **`kit/orchestrate.sh`** runs in the agent container, which holds `XPBENCH_TOKEN`. It submits the session and waits
  for the hold. Then it stages the branch on the bench fixgw (`bench.sh up`) and starts `hsi.py`. When `hsi.py` writes
  DONE, it cancels the session, puts the bench back (`bench.sh down`, from an EXIT trap), and fetches the files.
- **`kit/bench.sh`** runs on the Beelink. `claim` refuses another issue's staging claim. `up` runs
  `bench-deploy --ref fix-gateway=aer-8923/navsrc-provider-table`. The bench's `xplane.yaml` and `compute.yaml` are
  unedited shipped copies (the getmtime test), so the branch's copies replace them on restart. `down` writes `NAVSRC`
  back from `initial.json` and runs `bench-deploy --restore=fix-gateway`.
- **`kit/hsi.py`** writes `NAVSRC` over netfix 3490, as pyEfis's CDI button does. It reads X-Plane's
  `HSI_source_select_pilot` back over RREF from X-Plane itself, on port 49097. Steps N0-N5 and S are as in the table
  above.

### To run it

```sh
# once: the kit and bench-deploy.sh on the Beelink
scp -i $KEY kit/bench.sh kit/hsi.py pyefis@10.110.10.241:bench-scratch/aer8923/
scp -i $KEY makerplane/processes/paperclip/scripts/bench-deploy.sh pyefis@10.110.10.241:bench-scratch/aer8923/
# in the window (23:00-06:00 Central), from the agent container
KEY=$KEY sh kit/orchestrate.sh live-run1
# dry run, no sim: a stand-in X-Plane and a private gateway from a tree
sh kit/dry/dry.sh <fix-gateway tree> <run dir>
```
