# TESS6f on X-Plane: the one COM page, both radios (AER-7528)

## Run 2: both radios pass, 11 of 11

Sim-bench session `8de9c6aed287`, flown 2026-12-09 05:00:12 to 05:16:45 UTC.
The Beelink's fixgw ran this branch at `c763622` (`run2/FGW_SHA`), with dev's
TESS9 merged in and X-Plane 12 as both COM radios. The RADIO screen's COM2
block was enabled for the session only (see run 1). Result: **11 of 11 cases
pass** (`run2/steps.jsonl`). Every value below is X-Plane's own COM dataref
over RREF (`run2/truth.jsonl`), and in every case the other radio did not move.

| Case | Input | X-Plane reported |
|---|---|---|
| 00 | panel status | `Page: COM`, connected |
| A1 | COM1 STANDBY (`AD_PRESS 3`) | `TSBTN151` pulsed; pyEfis's RADIO screen took `COMSTDFREQ1` |
| B11, B12 | knob inner, then outer, 1 detent | COM1 standby 128.150 -> 128.175 -> 129.175 |
| D1 | FLIP-FLOP (`AD_PRESS 2`) | `COMCMD1 = 1 SWAP`; COM1 active 129.175, standby 121.150 |
| S1 | COM1 standby set in X-Plane by DREF | 119.800, on the page 0.05 s later |
| A2 | COM2 STANDBY (`AD_PRESS 9`) | `TSBTN152` pulsed; the RADIO screen took `COMSTDFREQ2` |
| B21, B22 | knob inner, then outer, 1 detent | COM2 standby 121.800 -> 121.825 -> 122.825 |
| D2 | FLIP-FLOP (`AD_PRESS 8`) | `COMCMD2 = 1 SWAP`; COM2 active 122.825, standby 125.825 |
| S2 | COM2 standby set in X-Plane by DREF | 119.800, on the page 0.05 s later |

`run2/pyefis_focus.txt` lists no `no value on screen RADIO` line for either
key, so the RADIO screen took both focus pulses.

![After B12, D1, B22 and S2](run2/bench_steps.png)

Left to right, top to bottom: the page after B12 (COM1 tuned), D1 (COM1
swapped), B22 (COM2 tuned) and S2 (COM2 tuned in the sim). Each is the shipped
`com.yaml` drawn by the branch's `Page` code from the bus at that moment
(`run2/layouts/`), then by the firmware's own renderer, with the shipped
six-page rail and COM lit. VOLUME and SQUELCH are amber only because
`tess6f.py` did not log those two keys, so the drawing read them as no data;
X-Plane has no COM volume in any case. The panel has no screenshot of its own.

`run2/frames/B22.png` is pyEfis after B22: the knob's cyan focus box is on
COM2 standby (122.8...) in the COM2 block at the top left. That block covers
the top of the RADIO screen, because the stock layout puts it there; it was
enabled for this run only.

## Run 1: COM1 passes; COM2's knob went to COM1 (pyEfis, not the page)

Sim-bench session `7fa19e3bbae1`, flown 2026-12-08 05:16:51 to 05:33:06 UTC.
The Beelink's fixgw ran this branch at `790dea2` (`run1/FGW_SHA`), with X-Plane 12
as both COM radios. Result: **7 of 11 cases pass** (`run1/steps.jsonl`). X-Plane's
own values below come from its COM datarefs over RREF (`run1/truth.jsonl`).

| Case | Input | X-Plane reported | |
|---|---|---|---|
| 00 | panel status | `Page: COM`, connected; both rows show X-Plane's frequencies | pass |
| A1 | COM1 STANDBY (`AD_PRESS 3`) | `TSBTN151` pulsed | pass |
| B11, B12 | knob inner, then outer, 1 detent | COM1 standby 128.150 -> 128.175 -> 129.175 | pass |
| D1 | FLIP-FLOP (`AD_PRESS 2`) | `COMCMD1 = 1 SWAP`; COM1 active 129.175, standby 121.150 | pass |
| S1 | COM1 standby set in X-Plane by DREF | 119.800 on the bus and on the page 0.05 s later | pass |
| A2 | COM2 STANDBY (`AD_PRESS 9`) | `TSBTN152` pulsed | pass |
| B21, B22 | knob inner, then outer, 1 detent | **COM1** standby 119.800 -> 119.825 -> 120.825; COM2 unchanged | fail |
| D2 | FLIP-FLOP (`AD_PRESS 8`) | `COMCMD2 = 1 SWAP`; COM2 active 121.800, standby 125.825 | fail, only on the COM1 check |
| S2 | COM2 standby set in X-Plane by DREF | 119.800 on the bus and on the page 0.1 s later | fail, only on the COM1 check |

D2 and S2 did what they test. They fail on the check that the other radio did
not move, because B21 and B22 had already moved COM1.

**Why the knob stayed on COM1.** The page pulsed `TSBTN152`, and pyEfis's
`focus COMSTDFREQ2` found no editable COM2 standby on any screen
(`run1/pyefis_focus.txt`: every screen, RADIO included, is listed as not
taking it). Stock pyEfis's RADIO screen ships its COM2 block (`include,RADIO_COMBINED`,
`radio_id: 2`) with `disabled: true`, as an example. The PFD's Radio tab has a COM2
`com_radio`, but pyEfis gives the knob only to a value it is showing, and no key
selects that tab. So on the stock screens, COM2 STANDBY gives the knob to COM2 only
when the pilot has the PFD's Radio tab open.

**Run 2** enables the RADIO screen's COM2 block for the session only
(`enable_com2.py`; `session.sh stop` restores the file). A check on the bench
at 14:19 UTC confirmed it: with the block enabled, the RADIO screen took both
`COMSTDFREQ1` and `COMSTDFREQ2` focus. Run 2 is session `8de9c6aed287`, queued
for the night of 2026-12-08.

## How it is run

- `sim-session.sh submit profile.yaml AER-7528` (maos-workspace) queued the
  session. `sim_follow.py` on the Beelink runs `sh session.sh start` when it
  flies and `sh session.sh stop` after.
- `session.sh start`:
  - It refuses to stage if a sibling issue's live claim holds the bench.
    `bench-deploy.sh` lets an owner restage over its own claim, and every
    AVIONICS run shares that owner name.
  - Otherwise it stages this branch with `bench-deploy.sh --ref`. Under the
    bench lock it backs up the live `connections/tessera.yaml` and pyEfis's
    bindings, then cuts the rail to the COM page alone, because no script can
    tap the rail.
  - It adds a bench-only pyEfis binding, `TSBTN135`, that shows the RADIO
    screen, which carries both radios.
  - It restarts fixgw and pyEfis, and starts `tess6f.py` detached.
- `tess6f.py` works each radio's row in turn:
  - It presses COMn STANDBY with the firmware's own `AD_PRESS`, which pulses
    `TSBTN15n`.
  - It turns the knob one inner and one outer detent, as the Knobster's
    `ENC3`/`ENC4` over netfix.
  - It presses FLIP-FLOP.
  - It tunes X-Plane's standby straight by DREF, a tune made in the sim, not
    through the gateway.
  - Each case checks the bus, X-Plane's own dataref (RREF, `truth.jsonl`), the
    page drawn from the bus by the branch's `Page` code (`layouts/<case>.json`),
    and that the other radio did not move.
- `session.sh stop` restores both files (with `cmp`), runs
  `bench-deploy.sh --restore=fix-gateway` and restarts pyEfis.

## Dry run, 2026-12-07 22:38 UTC (no X-Plane)

The hooks were run once outside the window. The branch staged at `d949cf4`.
The panel connected and showed the COM page: `@xstatus` gave
`Connected: true, Page: COM`.

The staging restart loaded the bench's edited `connections/tessera.yaml`, which
still lists the old pages. The fixgw journal logged the retired-page warning for
`com_1.yaml` and `com_2.yaml`, and those pages loaded.

`stop` restored the bench to `dev` with no claim, and both files matched their
backups. `tess6f.py` waited for X-Plane, which was not running, and stopped
there.
