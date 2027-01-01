# AER-9097 (ATTWDOG1): a gateway flying X-Plane's servos dies, and X-Plane lets go

fix-gateway#773. `xplane_inner` (ATTX1, #771) flies X-Plane's servos through `override_flightdir`, and X-Plane flies
the last pitch and bank written for as long as the override is set (XPB-035). xplane-fpl-bridge 0.3.0
(xplane-fpl-bridge#3) now turns the servos off and clears the override when the gateway whose heartbeat said `fd` 1
drops the link or goes silent for `watchdog_ms` (2 s). This branch supplies that heartbeat:
`{"op": "hb", "steer": 0|1, "fd": 0|1}`, once a second and at once on a change.

This directory holds the bench run on live X-Plane, which is the definition of done.

## Result

**Met on 2026-12-26, session `0371b6f1e6c0`** (X-Plane `12441` by the plugin's hello, SR22, xplane-fpl-bridge 0.3.0
installed from the v0.3.0 release, `win.xpl` SHA-256 `fcef05a4...e000`, fix-gateway `5c88d37e`, the head of this branch
before this commit). All ten steps passed (`live-run1/steps.jsonl`).

![ATTWDOG1 strip: A keeps the override and the servos on, B and C turn both off](attw_strip.png)

`attw_strip.png` (from `plot_strip.py live-run1`): X-Plane's own datarefs at 10 Hz, 10 s before each signal to 15 s
after. Top: `override_flightdir` and `servos_on` (servos drawn a hair low so the two steps stay apart). Bottom: roll and
pitch. The command in every case was pitch 3, bank 12, written as `ILCMD` ATT at 10 Hz.

| Case | Gateway | Signal | Override and servos | What X-Plane did |
|---|---|---|---|---|
| A | crossfill off: no link, no heartbeat | SIGKILL | **both still on after 15 s** | Went on to the command (bank 13.3 to 12.0, pitch -0.4 to 3.0 within about 2 s, the engage still settling) and held it to +15 s, climbing about 210 ft, with nothing alive writing the command. This is XPB-035's hazard, and it remains with no crossfill link. |
| B | crossfill on, `hb` fd 1 | SIGSTOP: the link stays open and goes silent | **both off at +1.65 s** (the strip's 10 Hz sample: +1.60 s) | The gateway's last line was 0.56 s before the stop, so this is about 2.2 s after the last line: `watchdog_ms` plus the plugin's 10 Hz loop and the RREF period. |
| C | crossfill on, `hb` fd 1 | SIGKILL: the link drops | **both off at +0.15 s** | At once. |

The plugin's `hello` read `"plugin":"0.3.0" ... "watchdog_ms":2000,"watchdog_fd":1` (`live-run1/raw-B.jsonl`), and
the gateway's crossfill sent `hb` with `fd` 0 before ENG and 1 from the next cycle on (the same file). `override_flightdir_ptch`
and `override_flightdir_roll` read 0 throughout: `xplane_inner` sets only `override_flightdir`. After case A the kit
let go itself (`servos_fdir_off`, the three overrides 0) before B.

After B and C the airplane is the pilot's: with the servos off and no hand on the yoke, the SR22 rolled on from about
10 to 32-35 deg of bank and its nose dropped to -4 to -7 deg over the 15 s, its own hands-off spiral. That is what
letting go means; nothing in the kit flew it.

The bench was put back afterwards: the bench gateway's `XFILL` 2, written back from `live-run1/initial.json` and read
back; the kit's pids gone; the session off `~/sitlbench/flythrough` (`kit/live-run1.orch.log`, lines `bench down`).

**Not covered.**
- The command is the kit's (`ILCMD` over netfix), not the guidance computer's. The watchdog acts on the override,
  whoever wrote the command.
- The gateway was a private one beside the bench's own, run by the kit. The bench gateway was taken off the bridge
  for the run (`XFILL` 0), because the plugin keeps only its newest peer, and a killed bench gateway would be restarted
  by systemd, whose `xplane_inner` clears the override at its start, hiding the plugin's part.
- The plugin's own log line on the workstation (`flight director override cleared, servos off: ...`) was not read;
  X-Plane's datarefs are the evidence.
- Case A is the residual with no crossfill link (no `crossfill:` block, or `XFILL` 0), as the PR and the plugin's
  `PROTOCOL.md` say.

## The kit (`kit/`)

After XPSTEER2's (`doc/evidence/aer-8921-xpsteer2-bench/`). `kit/attw.yaml` is an external-controller sim-bench
session: the air start only, 4 nm before DEANO on V27 at 7,000 ft, X-Plane's autopilot off, no plan in X-Plane, flown
by day on the autopilot epic's any-time pass (pyEfis#651, which ATTWDOG1 is in).

- **`kit/orchestrate.sh`** runs in the agent container (it holds `XPBENCH_TOKEN`). It submits, lists the session in
  `~/sitlbench/flythrough` so the standing service restarts nothing, waits for the hold, starts `attw.py`, waits for
  READY, releases, writes GO, follows to DONE, cancels, and puts the bench back with an EXIT trap.
- **`kit/bench.sh`** runs on the Beelink: `run` starts `attw.py` detached; `down` stops only the kit's own pids,
  sends `servos_fdir_off` and the three overrides 0, and writes the bench gateway's `XFILL` back from `initial.json`,
  retrying for 60 s; `dry` is the dry run below.
- **`kit/attw.py`** is the probe. For each case it starts a private gateway from `fgw/` with netfix on 3598,
  `xplane_inner` against X-Plane's 49000, and the xplane plugin on udp_in 49123 for its crossfill link (B and C, with a
  raw log). The probe writes `ILCMD` ENG and then ATT at 10 Hz, waits for the servos and the override to read on, and
  sends the signal to the gateway's own pid. It logs X-Plane's view at 10 Hz in `strip.csv`.
- **`kit/gw/`** is the private gateway's config. `attw.py` fills in X-Plane's address, the crossfill switch and the
  raw log path.
- **`kit/fake_attw.py`** is the day-time stand-in: an X-Plane on loopback UDP 49000 that takes the flight director's
  attitude while its servos are on, and a bridge on TCP 49820 with the 0.3.0 watchdog, written in Python from
  `PROTOCOL.md`.

### Dry run

`sh bench.sh dry` on the Beelink, 2026-12-26 22:12Z, the same probe and this branch against `fake_attw.py`, the bench
gateway untouched: all ten steps passed (A kept both on, B let go 1.66 s after the stop, C at 0.05 s). Plumbing only:
the stand-in says nothing about X-Plane or the C plugin.

## To run it

```sh
A="ssh -i <BEELINK_SSH_KEY> pyefis@10.110.10.241"; R=bench-scratch/aer9097
$A "rm -rf $R; mkdir -p $R/fgw"
git archive HEAD src | $A "tar xf - -C $R/fgw"
tar cf - -C doc/evidence/aer-9097-attwdog1-bench/kit . | $A "tar xf - -C $R && echo 10.110.10.167 > $R/XP"
$A "cd $R && sh bench.sh dry"                                   # against the stand-in
KEY=<key file> sh doc/evidence/aer-9097-attwdog1-bench/kit/orchestrate.sh live-run1   # about 4 min once held
python3 doc/evidence/aer-9097-attwdog1-bench/plot_strip.py live-run1 attw_strip.png   # from this directory
```
