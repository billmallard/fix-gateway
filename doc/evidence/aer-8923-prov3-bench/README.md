# AER-8923 (PROV3): X-Plane's HSI source follows NAVSRC with XPHSISRC gone

fix-gateway#320. `XPHSISRC` was X-Plane's `HSI_source_select` numbering, a catalog key made from `NAVSRC` by a shared
compute remap and read only by the xplane plugin. The branch retires it: `dataref_writes` sends `NAVSRC` itself through
a `{code: value}` table (`{0: 0, 1: 1, 2: 2, 3: 2}`). The pilot should see no change. Only the bus loses a key.

This directory holds the bench kit and its runs.

## Result

### Live X-Plane

**Met on 2026-12-26, session `7373af321192` (`live-run2/`).** The setup:

- X-Plane 12 held paused after an air start, with the SR22 4 nm before DEANO at 7,000 ft.
- The bench's own fixgw on dev `e7e97343`, which holds #696's merge `29799e8b`. Nothing was deployed, because the
  nightly deploy had already brought the bench to dev.
- The live `xplane.yaml` carries the shipped `NAVSRC` table line.
- `hsi.py` wrote `NAVSRC` over netfix 3490 and read X-Plane's `HSI_source_select_pilot` back over RREF from
  X-Plane itself (10.110.10.167:49000).

| Step | NAVSRC | X-Plane's HSI source | Time |
|---|---|---|---|
| ready: netfix `@rXPHSISRC` | | `@rXPHSISRC!001` (no such key); source 0 | |
| N0 | 0 (NAV1) | 0 | already 0 (the bench's starting value) |
| N1 | 1 (NAV2) | 1 | 0.05 s |
| N2 | 3 (GPS2) | 2 (X-Plane's one GPS) | 0.10 s |
| N3 | 1 (NAV2) | 1 | 0.15 s |
| N4 | 2 (GPS) | 2 | 0.10 s |
| N5 | 0 (NAV1) | 0 | 0.10 s |
| S: moved to NAV1 in the sim by a DREF, NAVSRC 2 | 2 | 0, then back on 2 | 1.2 s (the 5 s re-assert) |

All 8 steps passed. N0 started where the bench already was. N5 is the NAV1 case that moves the HSI.

`bench.sh down` wrote `NAVSRC` back to 0, the value from before the run, and the session was cancelled after 98.7 s.
fixgw and pyEfis were both active afterwards. `strip.csv` holds the 5 Hz NAVSRC and HSI source trace.

**Run 1 (`live-run1-claim-refused/`), session `6313806203ff`, was refused by the kit, not a result.** AER-8978 held a
pyEfis staging claim, and the kit's `claim` check ran before it looked at fixgw. Since the bench fixgw already had the
merge, the kit now uses the bench as it stands and deploys only when the fix is missing. A deploy would have touched
AER-8978's staging.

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
- **`kit/bench.sh`** runs on the Beelink. `claim` names another issue's staging claim. `up` does nothing when the
  bench fixgw already has `29799e8b`. Otherwise it runs the routine deploy to dev, which refuses another issue's claim. The bench's `xplane.yaml` and `compute.yaml` are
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
