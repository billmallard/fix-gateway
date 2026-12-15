# TESS6 on X-Plane: the COM1 page and the standby knob tuning the sim (AER-7228)

Sim-bench session `715de52c1187`, 2026-12-05 05:00 to 05:16 UTC. The Beelink ran
fix-gateway `dev` at `5d8d180` (#379) and pyEfis `dev` at `6961fa40` (#731).
X-Plane 12, aircraft SR22, flying V27 en route at 7,000 ft on the driver's autopilot.
X-Plane was the COM radio, through fix-gateway's `xplane` `com:` adapter.

The done-when of fix-gateway#300: "a bench run (X-Plane ...) tunes standby with
the knob and flips it from the panel, with the panel following the radio."

## Results

Every case is judged on X-Plane's own COM1 frequencies (`COMACTFREQ1`,
`COMSTDFREQ1`), as the adapter reads them back from X-Plane's datarefs, never on
the request. Times are seconds after the case's input (`run1/steps.jsonl`,
`run1/bus.jsonl.gz`).

| Case | Input | Expected | X-Plane reported | |
|---|---|---|---|---|
| A | Tessera COM1 page, STANDBY (`AD_PRESS 4`) | pyEfis's knob takes COM1 standby | the knob's next detents tune standby (B) | pass |
| B1 | knob inner, 1 detent | 125.950 -> 125.975 | 125.975 | pass |
| B2 | knob outer, 1 detent | 125.975 -> 126.975 | 126.975 | pass |
| C | knob inner, 30 detents in 0.304 s | 126.975 + 30 channels = 126.725 (the kHz wrap inside the MHz) | 126.725; 4 requests sent, the last `126725` | pass |
| D | Tessera FLIP-FLOP (`AD_PRESS 3`) | active and standby swap | 118.850 / 126.725 -> 126.725 / 118.850; `COMCMD1 = 1 SWAP` | pass |
| E | knob push (`BTN3`) | swap back | 126.725 / 118.850 -> 118.850 / 126.725; `2 SWAP` | pass |
| F | FLIP-FLOP twice, 0.15 s apart | two swaps: back where it began | 118.850 / 126.725; `3 SWAP`, `4 SWAP` | pass |
| G | `COMSTDFREQSET1 = 12050` (out of band) | refused; standby unchanged | 126.725 | pass |
| H | `COMACTFREQSET1 = 122900` with `COMACTNAMESET1 = "TESS6 NAMED"` | active 122.900, named | 122.900, `COMACTNAME1 = "TESS6 NAMED"`, 83 ms after the writes | pass, by the bus log |

Case H's check line in `tess6.py` raised a `TypeError` (a keyword clash in the
hook's `check()` call, the hook's bug) after the tune had landed. Its result is read
from `run1/bus.jsonl.gz` (+0.214 s the two writes, +0.297 s X-Plane's 122.900 and
the name), so H has no frame.

**The panel followed the radio.** `run1/tiles.txt` replays the bus log through
the shipped COM1 page (`tiles.py`). At each case, ACTIVE and STANDBY carry X-Plane's
reported frequencies above. The glass frames show the same on pyEfis's RADIO screen.

**The fast spin.** 30 detents in 0.304 s became 4 standby requests, the newest each
time (pyEfis#731 sends at most one per 0.1 s; #379's adapter sends only the newest
of those queued). The last request, 126.725, is what X-Plane reported. Nothing was
dropped and nothing backlogged.

**The X-Plane names hold.** `sim/cockpit2/radios/actuators/com1_standby_frequency_hz_833`
and `com1_frequency_hz_833` take and report kHz (B to H), and `sim/radios/com1_standy_flip`
swaps (D to F). This is their first check on the running sim.

## Frames

pyEfis's RADIO screen, x11grab at 1920x1080, after each case: `run1/frames/`.
`00_start` is the start, then one frame per case (B1, B2, C, D, E, F, G).

## How it was run

1. `bench-deploy.sh --owner AVIONICS --issue AER-7228` put both repos on `dev`, with
   the merges. It refreshed the active `database/com_radio.yaml` and
   `variables.yaml`. By hand, with backups (`*.bak-aer7228-20261204T152632Z`): the
   COM1 and COM2 pages on the active Tessera rail, the `com:` block in the active
   `xplane.yaml`, and pyEfis's active `databindings/default.yaml` refreshed from the
   checkout. That copy was older, and the checkout only adds lines to it.
2. `sim-session.sh submit profile.yaml AER-7228` (maos-workspace) queued the
   session. `sim_follow.py` ran `session.sh start` when it flew. The hook did four
   things:
   - It cut the Tessera rail to the COM1 page alone, so the panel opens on it and
     `AD_PRESS` hits COM1's keys. Nothing can tap the rail by script.
   - It added a bench-only pyEfis binding, `TSBTN135`, that shows the RADIO screen.
   - It restarted fixgw and pyEfis.
   - It ran `tess6.py`.

   `session.sh stop` restored the five-page rail and the clean bindings.
3. Presses on the panel are the firmware's own `AD_PRESS`, written to
   `/dev/tessera` from a second writer. The knob is the Knobster's keys, written
   over netfix as the knobster plugin writes them: `ENC3` inner, `ENC4` outer and
   `BTN3` push.
4. `python3 tiles.py <fix-gateway checkout> run1 > run1/tiles.txt`.

## Not covered

- **X-Plane's truth log has no COM fields** (`run1/truth.jsonl.gz` is position,
  attitude, navigator and autopilot). The radio's side is X-Plane's datarefs, read
  back by the adapter under test. A request that never reached X-Plane could not
  change what X-Plane reports, so the round trip is real. A second, independent
  reader of X-Plane's COM was not run.
- **The display during the spin.** The frames are taken after each case. That
  pyEfis shows the knob's own target while it turns, and never moves backwards, is
  pyEfis#731's unit tests, not this run.
- **The panel's glass.** The Tessera tiles are the page replayed on the logged bus,
  not a photo of the panel. As in TESS5, a photo needs a person at the panel.
- **A finger on the glass.** `AD_PRESS` skips the touch scan.
- **8.33 kHz spacing**, COM2, and the rail tap onto the page (the rail was cut to
  COM1).
