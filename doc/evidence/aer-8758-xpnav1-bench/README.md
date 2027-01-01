# AER-8758 (XPNAV1): NAV on the Tessera while XPSTEER1 steers X-Plane's needle

fix-gateway#661. In flight X-Plane's own GPS can hold no plan (the crossfill holds it, fix-gateway#526), so
`hsi_display_horizontal_pilot` reads 0 on GPS, while the steer adapter has `override_gps` set and writes our engine's
course and deviation. X-Plane's autopilot flies that needle in NAV, but the autopilot adapter's guard refused the
press on X-Plane's flag alone: "NAV refused: no signal on GPS". The branch counts NAV on GPS1 as having a signal while
the steer adapter is steering.

This directory holds the bench kit and its runs.

## Result

### Live X-Plane

**Met on 2026-12-25 with a follow-up to `steer.py` (branch `aer-8758/xpnav1-steer-fromto`).** The guard fix on
dev was right, but not enough. Under `override_gps`, X-Plane also hands its TO/FROM (`gps_fromto`) to the writer.
The steer adapter did not write it, so it read OFF. X-Plane's HSI flag went to 0 the moment the override was set,
and an armed NAV never captured. The follow-up writes the engine's `FPLTF` there.

![XPNAV1 strip: dev arms and never captures; the branch captures](xpnav1_strip.png)

`xpnav1_strip.png` (from `plot_strip.py`): the NAV press under steering, dev against the branch. Rows: `FPLCDI`,
X-Plane's `nav_status`, `APLAT` and X-Plane's HSI flag.

| Run | Session | fixgw | Result |
|---|---|---|---|
| 3 (`live-run3-no-capture/`) | `4c07ac1c516f` | dev `f07147a2` | NAV accepted with flag 0, armed (`nav_status` 1). No capture: step C left the aircraft flying away from the leg. Kit fault: the probe now turns to a 30 deg intercept before the press. |
| 4 (`live-run4-crossed-no-capture/`) | `2b3155c9c552` | dev `f07147a2` | Accepted and armed on the intercept. The aircraft **flew through our needle** (-1.4 to +2.5 dots), and `nav_status` stayed 1 for 300 s. The flag dropped to 0 the moment the override was set. |
| 5 (`live-run5-fromto-from-b/`) | `59d9bad69462` | dev | The probe wrote `gps_fromto` TO from step B: X-Plane's flag read 1 under the override. B expects flag 0, so the probe stopped there. |
| 6 (`live-run6-fromto-captured/`) | `5e469775fd76` | dev | The probe wrote TO only after the press. NAV accepted with flag 0, then **captured** in 57.6 s: `nav_status` 2, `APLAT` GPS, `FPLCDI` -0.05. |
| 7 (`live-run7-staging-failed/`) | `d777091f371c` | - | `bench-deploy --ref` without `fix-gateway=` looked in pyEfis. Nothing staged; cancelled. |
| 8 (`live-run8-branch-flag1/`) | `dcea240f8d2c` | branch `4fc26172` | With the branch staged, X-Plane's flag read 1 while steering (`gps_fromto` 1). B still expected 0, so the probe stopped. |
| 9 (`live-run9-branch-captured/`) | `6388d1663c4c` | branch `4fc26172` | **The definition of done.** In flight with X-Plane's plan held by crossfill (`XP HELD IN FLIGHT`), NAV pressed on the Tessera: accepted, captured at once (`nav_status` 2, `APLAT` GPS), on our needle in 57.2 s (`FPLCDI` -0.05, track 69.4 on course 73.1). No `--fromto` from the probe: only the gateway wrote the TO/FROM. |

After every run, `bench.sh down` put the bench back: fixgw on dev `f07147a2`, `GPSSRC` 0, `NAVSRC` 2, `XFILL` 0,
and the two files compared with `cmp`. Runs 4 and 5 lost the `GPSSRC`/`NAVSRC`/`XFILL` restore to a fixgw restart
(netfix refused). Run 5 then recorded `XFILL` 1 as its starting value. I set it back to 0, the value runs 3 and 4
recorded, and `down` now retries netfix for 60 s. Each run's `strip.csv` from run 5 on is that run alone. Run 4's
was cut at run 3's restore (10:27:46Z), because the bench file had been appended.

**Run 1, 2026-12-24, session `a5fc29d01d72`: aborted by the kit, not a result** (`live-run1-aborted/`). The bench
fixgw was on dev `257ba4b6`, which holds the fix. Steps ready, panel and plan passed. Step B reproduced Bill's state:
`override_gps` 1, X-Plane's flag 0, `FPLCRS` on X-Plane's GPS course, `XFMSG` "XP HELD IN FLIGHT". Two kit faults
ended it before the press under steering:
- after the hand-over the SR22 bled from 128 to 78 KIAS in about 50 s, and the bench's low-airspeed guard ended the
  session at 168.6 s, because the probe's one throttle write at READY did not hold;
- X-Plane's own GPS read a signal at step A (flag 1), so that press passed the guard and dropped X-Plane from HDG
  into ROL.

The probe now re-sends throttle 0.85 and full mixture every second and logs both, skips step A's press off Bill's
state, and re-engages HDG at step C. Run 2 (`aa982ad8b84c`) sat queued behind two sessions, and the bench would
not start it: its estimate (`max_s` plus about 18 min) ran past 06:00 Central. It was cancelled. `max_s` is now 900.

### Dry run: the kit against a stand-in X-Plane, branch and dev

`dry/dry.sh` on the Beelink, 2026-12-23: `fake_nav1.py` on loopback (an X-Plane stand-in whose GPS has no plan, so its
HSI flag reads 0 always; NAV captures at once, as X-Plane does on GPS), a private gateway from each tree on netfix
3598, and `nav1.py --dry` pressing over netfix. Plumbing only: the stand-in says nothing about what X-Plane does.

| Step | branch `687ac54c` (`dry-branch/`) | dev `dc4f52d9` (`dry-dev/`) |
|---|---|---|
| A: GPSSRC 1, no steering, flag 0: NAV | refused, "NAV refused: no signal on GPS" | refused, same text |
| B: GPSSRC 0: steering, flag still 0 | override 1, GPS course on `FPLCRS` | same |
| C: 30 deg off the leg in HDG | `FPLCDI` -0.36 after 14.5 s | -0.36 after 14.5 s |
| D: NAV pressed | accepted in 0.2 s: `nav_status` 2, `APLAT` GPS | **refused**, "NAV refused: no signal on GPS", `APLAT` HDG |
| E: capture | `FPLCDI` -0.04, track within 10 deg, 30.8 s | not reached |

The panel step fails on both by design: a private gateway has no Tessera, so the presses go over netfix as the
tessera plugin writes them (`APCMD` "<seq> NAV").

## The kit (`kit/`)

`kit/xpnav1.yaml` is an **external-controller** sim-bench session (AFC8b): the air start only, 4 nm before DEANO on
V27 at 7,000 ft, X-Plane's autopilot left off and **no plan loaded into X-Plane**. In flight, X-Plane's navigator is
empty, as in Bill's report.

- **`kit/orchestrate.sh`** runs in the agent container (it holds `XPBENCH_TOKEN`). It submits the session, waits for
  the hold, stages the branch, starts `nav1.py`, waits for READY, releases the session, writes GO, follows to DONE,
  cancels the session and puts the bench back, whatever happened after staging (an EXIT trap).
- **`kit/bench.sh`** runs on the Beelink:
  - `up` puts the **bench's own fixgw** on dev with the fix (`96165edf`, the merge of fix-gateway#668): the routine
    `bench-deploy.sh` when the bench is older, or a restart in place. Nothing is staged; the PR branch is gone. Before
    that, it writes a temporary `tessera.yaml.custom` overlay whose `pages:` list holds only the autopilot page, so a
    restarted fixgw opens the Tessera on the page the presses are for (`AD_PRESS` is page-relative). It backs up the
    overlay and `flightplan_state.json` first. It refuses when another issue holds the bench claim, because
    bench-deploy lets the same owner restage over a claim, and every AVIONICS run is the same owner.
  - `down` writes `GPSSRC`, `NAVSRC` and `XFILL` back from `initial.json`, then runs `--restore=fix-gateway` (only
    after its own staging). It puts the two files back, checks them with `cmp`, and restarts fixgw and pyEfis.
  - `up-private` and `down-private` are the fallback while another issue holds the bench: a private gateway from the
    branch against the live X-Plane, with presses over netfix. `orchestrate.sh` picks it on its own when the claim
    is held.
- **`kit/nav1.py`** is the probe. It presses NAV on the real Tessera (`AD_PRESS 13` on `/dev/tessera`), so the press
  takes panel -> tessera plugin -> `APCMD` -> the adapter's guard -> X-Plane. It commits the plan through pyEfis's
  FixBridge (the FPL page's writer) and activates it with `FPLCMD` "ACT n", as the editor does. Steps:
  - ready: `XFILL` 1, `GPSSRC` 1, `NAVSRC` 2, X-Plane's autopilot coupled in HDG and ALT;
  - panel: the Tessera is connected on AUTOPILOT;
  - plan: KSBA RZS GVO V27 AVOLS KSMX, our engine active on DEANO;
  - **A**: the kept refusal, with no steering;
  - **B**: `GPSSRC` 0, steering, X-Plane's flag still 0 (Bill's state);
  - **C**: 30 deg off the leg in HDG;
  - **D**: NAV accepted;
  - **E**: the capture, with `nav_status` 2, `|FPLCDI|` < 0.1 and the track within 10 deg, held 10 s.

  `strip.csv` (5 Hz) logs `APLAT`, `APLATARM`, `APMSG`, X-Plane's `nav_status`, `gpss_status` and `heading_status`,
  the HSI flag and source, `override_gps`, the GPS course and deviation, `FPLCRS`, `FPLCDI`, `FPLSTATE`, `GPSSRC`,
  the crossfill's `XFSTAT`/`XFMSG`, and the track.
- **`kit/fake_nav1.py`** and **`kit/dry/`** are the day-time stand-in and the dry run's private-gateway config.

`nav1.py` imports FPLX5's `xf5f.py`, `nfx.py` and `nfxdb.py` (`../aer-8026-fplx5-bench/follow/kit/`), copied beside it,
and a pyEfis `src/` tree at `pyefis/` for FixBridge.

## To run it

```sh
# on the QNAP: the kit, the branch and pyEfis dev onto the Beelink
A="ssh -i <BEELINK_SSH_KEY> pyefis@10.110.10.241"; R=bench-scratch/aer8758
$A "rm -rf $R; mkdir -p $R/fgw $R/pyefis"
git archive 96165edf src | $A "tar xf - -C $R/fgw"
git -C <pyEfis clone> archive <pyEfis dev sha> src | $A "tar xf - -C $R/pyefis"
tar cf - -C doc/evidence/aer-8758-xpnav1-bench/kit . | $A "tar xf - -C $R"
tar cf - -C doc/evidence/aer-8026-fplx5-bench/follow/kit xf5f.py nfx.py nfxdb.py | $A "tar xf - -C $R"
$A "cat > $R/bench-deploy.sh" < <maos-workspace>/makerplane/processes/paperclip/scripts/bench-deploy.sh
$A "echo 96165edf > $R/FGW_SHA; echo 10.110.10.167 > $R/XP"
# by day: the dry run, branch then dev
$A "cd $R && sh dry/dry.sh"
git archive origin/dev src | $A "mkdir -p $R/fgw-dev && tar xf - -C $R/fgw-dev"
$A "cd $R && FGW=\$PWD/fgw-dev RUNDIR=dryrun-dev sh dry/dry.sh"
# in the window, from the agent container, in the background with a long timeout (>= 90 min)
KEY=<key file> sh doc/evidence/aer-8758-xpnav1-bench/kit/orchestrate.sh run1
```
