# SITLBENCH1 evidence (AER-8757, fix-gateway#662)

The standing ArduPlane SITL and its clutch relay (`tools/sitl_bench`, procedure
in `doc/sitl_bench.md`).

## The kit

| File | What it is |
|---|---|
| `rehearse.py` | Runs the service's own code (`Service`, `Sitl`, the bridge, `clutch.Relay`) against the stand-in X-Plane and a private gateway from this tree, on side ports beside the running bench gateway. With `--env-only S` it only holds that environment up, for `drive.py --no-panel` |
| `fake_xplane.py` | SITLNAV1's stand-in X-Plane on ports of its own. It logs every DREF it receives (`drefs.jsonl`), which is what "reached X-Plane". It can go quiet for a while, as X-Plane quitting does |
| `drive.py` | The pilot's side of an X-Plane session flown on the standing service: the targets over netfix, AP, HDG, ALT and NAV pressed on the Tessera, the plan committed and edited in flight as the pyEfis editor does it, and the disconnect by AP |
| `orchestrate.sh`, `profile.yaml` | That session, run from the agent container: an external-controller session whose data output goes to the Beelink's 49001 (the relay), listed in `~/sitlbench/flythrough`, with the AUTOPILOT page first on the rail and the standing route backed up and restored |

## `reh3/`: the service's code on the stand-in (Beelink, 2026-12-23)

```sh
~/pyefis-venv/bin/python fgw/doc/evidence/aer-8757-sitlbench1/rehearse.py fgw reh3 \
  --binary ~/bench-scratch/AER-8093/arduplane --kit ~/bench-scratch/AER-8093
```

It used ArduPlane 4.7.2 SITL (the AFC8b binary, md5 `d57c81e3...`) on the
stand-in X-Plane, with the private gateway's netfix on 3499. The bench gateway,
its ports and its files were not touched. Every step passed (`summary.json`):

| Step | Result |
|---|---|
| The service's start | parameters set and read back, ArduPlane armed, then the bridge opened |
| AP offered | `APCAPS` `AP,FD,LVL,HDG,NAV,VS,ALT,DISC`, `ILCAPS` `HDG,TRK,ALT,VS` |
| AOA through the relay | `AOA` 4.5, the stand-in's DATA row 18, at the gateway's udp_in |
| AP | `APENG` and `ILENG` true at 14.4 s; the clutch in at once: "ILENG engaged, APHBEAT moving, SITL writing the yoke" |
| DISC | `APENG` false; the clutch out within 0.8 s, `override_joystick` 0 sent |
| The stand-in quiet for 30 s (X-Plane gone) | the inner loop's keys old (`01000`), `APCAPS` `DISC`: AP not offered |
| The stand-in back | AP offered again within 0.4 s |
| AP again, then AP while engaged (the Tessera's disconnect) | the clutch in, then out |

What the stand-in X-Plane received (`drefs.jsonl`):

| | |
|---|---|
| `override_joystick` | 0 at the start; 1 only from 13.7 to 25.0 s and from 180.5 to 186.9 s, the two engagements; 0 after each |
| the yoke's three ratios | 2,553 writes, none outside those two windows |
| anything else from SITL | nothing (the 13 `override_gps` writes are the private gateway's own steer adapter) |
| `USEL` from SITL | 7,584 dropped (`clutch.json`), none passed |

## Two defects the rehearsals found, both fixed before `reh3/`

- **SITL de-selects DATA rows**, among them row 18, the gateway's AOA. On the
  first run, the relay passed SITL's `USEL` to the stand-in. On the real X-Plane
  that would have stopped the gateway's AOA whenever SITL ran. The relay now
  passes `DSEL` and `RREF` only (`tools/sitl_bench/clutch.py`), and a test pins
  it.
- **AP was offered before ArduPlane was armed.** The first press was refused,
  "ENG refused: not armed" (the gateway log). The bridge now opens to the gateway
  only once ArduPlane reports armed (`sitlbench.py` `tend`).

## `dry2/`: the session's driver on the stand-in (Beelink, 2026-12-23)

```sh
rehearse.py fgw env2 --binary ... --kit ... --env-only 300     # the environment
drive.py fgw dry2 --go-file dry2/GO --base ~/bench-scratch/AER-8757/env2 \
  --netfix-port 3499 --no-panel
```

It used the same environment, with the flight plan engine and compute's selects
added to the private gateway, and APCMD written over netfix in place of the
panel. The steps through NAV arming passed:

- AP engaged with the clutch in;
- HDG, then ALT;
- the plan committed and `ACT 2` taken (`XTRACK` -1.00 nm);
- NAV armed over HDG.

The stand-in does not fly, so the capture and everything after it are left to
the X-Plane session. Those steps are SITLNAV1's, flown on X-Plane on 2026-12-22.

## `xp1/`: the first X-Plane attempt (2026-12-24, session `82159462d4f8`)

The standing chain came up on the real X-Plane. The session did not fly: the
driver died before it was ready.

- **The service on X-Plane.** At the session's launch (10:27:10Z) the service
  went to `ours`: fixgw on 49011, the relay on 49001, SITL on 49005. ArduPlane
  had its parameters read back, was armed, and the bridge opened at 10:27:58Z
  (`sitlbench.journal`). By 10:37Z the relay had passed 26,431 DATA packets and
  dropped every `USEL` from SITL. No yoke write reached X-Plane, and the clutch
  stayed out: AP was never pressed.
- **The failure.** `orchestrate.sh` restarts fixgw for the rail cut and starts
  the driver at once. systemd called fixgw active before netfix listened, and
  the driver's first connect was refused (`xp1.out`). There was no READY in
  500 s, so the session was cancelled. The dry runs never hit this: their
  private gateway was already up. The driver now retries that connect for up to
  90 s.
- **Two yields, live.** At 10:24:13Z, six seconds after the switch to `ours`, the
  service saw AER-8758's session `a5fc29d01d72` on `/health` and yielded. At
  10:37:10Z, as `82159462d4f8` ended, it went down again, and AER-8789's session
  `e5d1276a0355` launched at 10:37:12Z onto the bench as it was before: fixgw
  alone on 49001, nothing on 49005, X-Plane's autopilot adapter enabled
  (`ss -uln` and `status`). The journal labels that second one "mode ours". The
  real reason is the 120 s return delay.
- **Left in `xplane`.** The bench went back to the `xplane` mode at about 10:38Z. That
  changed no file and did not restart fixgw under AER-8789's session. The bench
  stays in `xplane` until a session on `ours` passes.

## Not yet shown

- **The X-Plane session on the standing service** (`orchestrate.sh`): AP, HDG,
  ALT and NAV pressed on the Tessera in flight; our engine's plan flown; an edit
  made in flight taking effect; the disconnect. It needs the sim window.
- **A night session's yield and return**, live.
- **Bill's own flight**, flown by hand off the ground with crossfill on (`XFILL`
  2): crossfill held in flight. The xplane-bench sessions all start in the air,
  and in the window `XFILL` is 0, so that the sessions have X-Plane's
  flight-plan plugin to themselves (the bench's `xfill-window` cron).
