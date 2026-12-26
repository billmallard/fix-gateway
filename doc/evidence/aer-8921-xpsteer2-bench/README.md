# AER-8921 (XPSTEER2): a steering gateway dies, and X-Plane gets its needle back

fix-gateway#627. XPSTEER1 (#610) sets X-Plane's `override_gps` while our engine steers X-Plane's autopilot. If the
gateway died with the flag set, the autopilot in NAV flew the last needle written. xplane-fpl-bridge 0.2.0
(xplane-fpl-bridge#2) now clears the flag when a gateway that said it steers drops the link or goes silent for
`watchdog_ms` (2 s). fix-gateway#700 supplies the heartbeat it watches: `{"op": "hb", "steer": 0|1}`, once a second.

This directory holds the bench run on live X-Plane, the last item of the definition of done.

## Result

**Met on 2026-12-26, session `84a15579ff29`** (X-Plane `12441` by the plugin's hello, SR22, xplane-fpl-bridge 0.2.0 installed from the
v0.2.0 release, `win.xpl` SHA-256 `956e13ce...`, fix-gateway dev `4c4b5111`, which holds #700). All ten steps passed.

![XPSTEER2 strip: A keeps the frozen needle, B and C clear it](xps2_strip.png)

`xps2_strip.png` (from `plot_strip.py live-run1`): X-Plane's own datarefs at 10 Hz, 10 s before each signal to 15 s
after. Rows: `override_gps`, the needle in dots, and roll. The dashed line is the needle for the kit's leg, still
computed after the gateway is gone: what an honest needle would show.

| Case | Gateway | Signal | `override_gps` | What X-Plane did |
|---|---|---|---|---|
| A | crossfill off: no link, no heartbeat | SIGKILL | **still 1 after 15 s** | The needle froze at 0.64 dots while the true needle went on to 0.2. NAV stayed engaged, and the autopilot kept banking about 3 deg toward the stale needle. This is the hazard, and it remains with crossfill off. |
| B | crossfill on, `hb` steer 1 | SIGSTOP: the link stays open and goes silent | **0 at +1.30 s** | The gateway's last line was 0.91 s before the stop, so this is 2.21 s after the last line: `watchdog_ms` plus the plugin's 10 Hz loop and the RREF period. NAV dropped, the needle went to 0, and the aircraft rolled level. |
| C | crossfill on, `hb` steer 1 | SIGKILL: the link drops | **0 at +0.10 s** | Same as B, at once. |

The plugin's own `hello` read `"plugin":"0.2.0" ... "watchdog_ms":2000` (`live-run1/raw-B.jsonl`), and the gateway's
crossfill sent `hb` with `steer` 0 before steering and 1 after (the same file). After case A the kit wrote
`override_gps` 0 itself, before B.

The bench was put back afterwards: the bench gateway's `GPSSRC` 0, `NAVSRC` 0 and `XFILL` 2, written back from
`live-run1/initial.json` and read back (`kit/live-run1.orch.log` lines `bench down`).

**Not covered.**
- The needle is the kit's: a straight leg 0.3 nm right of the aircraft at each case's start, 1 nm full scale,
  written over netfix to the private gateway as `FPLCRS`, `FPLCDI`, `FPLTF` and `FPLSTATE`. It was not computed by
  the flight plan engine. The watchdog acts on the flag, whoever computed the needle.
- The gateway was a private one beside the bench's own, run by the kit (below). The bench gateway was taken off X-Plane's
  needle and off the bridge for the run (`GPSSRC` 1, `XFILL` 0). A killed bench gateway would be restarted by
  systemd, and its restart clears the flag itself (steer.py), which would hide the plugin's part.
- Case A is the residual with crossfill off, as #700 and the plugin's `PROTOCOL.md` say.

## The kit (`kit/`)

`kit/xps2.yaml` is an external-controller sim-bench session (AFC8b): the air start only, 4 nm before DEANO on V27
at 7,000 ft, X-Plane's autopilot off, no plan in X-Plane. It was flown by day on the bench's any-time pass. That pass
is for the autopilot epic (pyEfis#651), and XPSTEER2 is not in it (CAP-205, no parent). The installing session read
the pass as covering this run, because ATTWDOG1, which is in the epic, waits on this item, and said so on AER-8921.
That was a reading, not a ruling from Bill. Its correction reached the issue before the session flew, and was missed
here. The night window is where a rerun goes.

- **`kit/orchestrate.sh`** runs in the agent container (it holds `XPBENCH_TOKEN`). It submits, waits for the hold,
  starts `xps2.py`, waits for READY, releases, writes GO, follows to DONE, cancels, and puts the bench back with an
  EXIT trap.
- **`kit/bench.sh`** runs on the Beelink: `run` starts `xps2.py` detached; `down` stops only the kit's own pids,
  writes `override_gps` 0 three times, and writes the bench gateway's `GPSSRC`, `NAVSRC` and `XFILL` back from
  `initial.json`, retrying for 60 s; `dry` is the dry run below.
- **`kit/xps2.py`** is the probe. For each case it starts a private gateway from `fgw/` with netfix on 3598 and the
  xplane plugin on udp_in 49123 against X-Plane's 49000. The plugin runs the steer adapter, and in B and C the
  crossfill, with a raw log. The probe writes the needle at 5 Hz, couples X-Plane's autopilot by CMND (HDG, ALT,
  then NAV on GPS), and sends the signal to the gateway's own pid. It logs X-Plane's view at 10 Hz in `strip.csv`.
  Before each case it re-checks that the bench gateway still has `GPSSRC` 1 and `XFILL` 0, since sitlbench's
  switch at a session's start restarts fixgw.
- **`kit/gw/`** is the private gateway's config: preferences, netfix and xplane. `xps2.py` fills in X-Plane's
  address, the crossfill switch and the raw log path.
- **`kit/fake_xps2.py`** is the day-time stand-in: an X-Plane on loopback UDP 49000, and a bridge on TCP 49820 with
  the 0.2.0 watchdog, written in Python from `PROTOCOL.md`.

### Dry run (`dry/`)

`sh bench.sh dry` on the Beelink, 2026-12-26 18:25Z: the same probe and the dev gateway against `fake_xps2.py`, with
the bench gateway untouched (`--no-bench`). All ten steps passed: A kept the flag, B cleared it 1.66 s after the stop,
and C cleared it at 0.1 s. This tests plumbing only: the stand-in says nothing about X-Plane or the C plugin.

## To run it

```sh
A="ssh -i <BEELINK_SSH_KEY> pyefis@10.110.10.241"; R=bench-scratch/aer8921
$A "rm -rf $R; mkdir -p $R/fgw"
git archive origin/dev src | $A "tar xf - -C $R/fgw"
tar cf - -C doc/evidence/aer-8921-xpsteer2-bench/kit . | $A "tar xf - -C $R && echo 10.110.10.167 > $R/XP"
$A "cd $R && sh bench.sh dry"                         # by day, against the stand-in
KEY=<key file> sh doc/evidence/aer-8921-xpsteer2-bench/kit/orchestrate.sh live-run1   # background, >= 90 min timeout
python3 doc/evidence/aer-8921-xpsteer2-bench/plot_strip.py live-run1 xps2_strip.png   # from this directory
```
