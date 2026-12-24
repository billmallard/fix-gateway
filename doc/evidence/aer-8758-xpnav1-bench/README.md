# AER-8758 (XPNAV1): NAV on the Tessera while XPSTEER1 steers X-Plane's needle

fix-gateway#661. In flight X-Plane's own GPS can hold no plan (the crossfill holds it, fix-gateway#526), so
`hsi_display_horizontal_pilot` reads 0 on GPS, while the steer adapter has `override_gps` set and writes our engine's
course and deviation. X-Plane's autopilot flies that needle in NAV, but the autopilot adapter's guard refused the
press on X-Plane's flag alone: "NAV refused: no signal on GPS". The branch counts NAV on GPS1 as having a signal while
the steer adapter is steering.

This directory holds the bench kit and its runs.

## Result

### Live X-Plane

Owed: the session flies in the 05:00-12:00 UTC window (see "To run it"). The definition of done's bench line is not
met until then.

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
