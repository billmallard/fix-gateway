# TESS5 on X-Plane: the Tessera autopilot page driving the sim (AER-7033)

Sim-bench session `8da4881a2382`, 2026-12-01 07:02 to 07:25 UTC. The Beelink ran
fix-gateway `dev` at 3a290a3 (#352) and pyEfis `dev` at c12393a7. Its live
`connections/tessera.yaml` had `tessera/autopilot.yaml` as the third rail page.
The panel was a GUITION board on Tessera firmware 1.2.12, showing the
AUTOPILOT page.

This answers Bill's first look on the bench (2026-12-01): "Vertical speed
select and NAV mode did not work." For each case it shows which link held and
which broke: the head, the command, the X-Plane mapping, or the lamp source.

## Results

Times are seconds from the hook's start (`run2/lamps.txt`). The truth times are
X-Plane's session clock, about 4 s earlier.

| Case | Press | Request on the bus | X-Plane (its own truth) | Lamp (plugin `lamp()`) |
|---|---|---|---|---|
| A1: HDG | key 7 at 95.0 | `APCMD=HDG`, `APCMDSEQ` 3 to 4 | `hmode` 2 to 1 at 91.3 | HDG active at 95.1 |
| A2: NAV, HSI on NAV1 | key 13 at 99.2 | `APCMD=NAV`, seq 4 to 5 | refused: `APMSG` "NAV refused: no signal on NAV1"; `hmode` stays 1 | HDG stays active, NAV off |
| B: HDG to NAV | key 13 at 199.8, 1.16 nm right of the VTU leg on a 30 deg intercept | `APCMD=NAV`, seq 5 to 6 | `hmode` 1 to 2 at 196.1; it rejoins the leg, cross-track +1.16 to +0.004 nm by 494 s | NAV active at 199.9, HDG off |
| C: VS to ALT | key 9 at 224.0, `ALTSEL` 7400 and `VSSEL` +500 set first | `APCMD=VS`, seq 6 to 7 | `alt_status` 1 (armed) at 220.2; climbs at 502 to 510 fpm; `alt_status` 2 at 268.0, 7,326 ft; level at 7,392 ft geometric | VS active and ALT armed at 224.1; ALT active and VS off at 271.8 |

So on this bench every link holds for HDG, NAV and VS. The head sends each
press, the command reaches the bus, X-Plane acts on it, and the lamps follow
the reported state within 0.1 s of the bus.

There are two differences from a real autopilot, both of them X-Plane's:

- **NAV on GPS never shows armed.** X-Plane's NAV on GPS reports captured
  (`nav_status` 2) as soon as it is pressed, even 1.16 nm off the leg, then
  flies the intercept itself. The NAV lamp therefore goes straight to active.
  The lamp shows the source truthfully.
- **The capture starts about 75 ft short of the target.** X-Plane reports ALT
  captured at 7,326 ft and levels at 7,392 ft geometric. The 7,400 is
  presumably indicated altitude, and the Beelink's ALT is geometric elevation.

## What this means for Bill's two failures

- **NAV.** Case A2 reproduces it. With no lateral signal on the HSI source, the
  X-Plane adapter refuses NAV and sends nothing (`plugins/xplane/autopilot.py`,
  `_command`). The refusal appears only on `APMSG`, for a few seconds. Neither
  the Tessera page nor any screen on the bench shows `APMSG`, so the press
  looks dead. During Bill's flight the source was GPS (`NAVSRC=2`). X-Plane's
  own GPS gets a plan only when one is loaded in X-Plane; the driver loads one
  for each session. On X-Plane, NAV flies X-Plane's GPS, never the gateway's
  flight plan.
- **VS SEL.** The VS mode key works (case C). The VS SEL target tap is what
  failed. It pulses `TSBTN{id}42`, and pyEfis refused that focus on every
  screen ("focus VSSEL: no value on screen <S> edits it", user journal,
  01:41:17 and 01:41:22 UTC). No screen on the bench shows VSSEL; only
  `autopilot_panel` does.

## How it was run

- `profile.yaml` is an en-route profile: V27 at 7,000 ft from 3 nm before
  HENER. Submitted inline:
  `sh makerplane/processes/paperclip/scripts/sim-session.sh submit profile.yaml AER-7033`
  in maos-workspace. On en-route legs the xplane-bench driver engages the
  autopilot (AP, NAV on GPS, ALT) and then presses no autopilot command
  (`driver/xpbench/session.py`, `fly_enroute`). So every mode change after
  that comes from the panel.
- `sim_follow.py` (maos-workspace) runs `session.sh start` on the Beelink when
  the session flies. That runs `tess5.py`, which presses the page's keys with
  the firmware's own `AD_PRESS <key id>`, written to `/dev/tessera` by a second
  writer. This is the queue a touch tile's click goes into
  (`aer-6622-tessera-bench/README.md`). It logs every change of the request,
  state and target keys to `bus.jsonl`, and each step to `steps.jsonl`. On the
  bus it writes only `HEADBUG`, `ALTSEL`, `VSSEL` and `NAVSRC`, as pyEfis's knob
  and source button do. Nothing was restarted.
- `python3 lamps.py <fix-gateway checkout> run2 > run2/lamps.txt` replays the bus
  log through the plugin's `lamp()`.
  `python3 truth_summary.py <(zcat run2/truth.jsonl.gz) 500 > run2/truth_summary.txt`
  prints X-Plane's own record.
- `run2/bus.jsonl` keeps every change of every key except HEAD, TRACK, ALT, VS
  and IAS, which are kept at 1 Hz. The bench's full 82,179-line log gives the
  same `lamps.txt`.

## Not covered

- **The panel's glass.** The lamps here are `lamp()` evaluated on the logged
  keys, not what the panel drew. The plugin tests check that a push carries
  `lamp()`; a photo needs a person at the panel.
- **A finger on the glass.** `AD_PRESS` skips the touch scan and the finger
  lift.
- **Run 1** (session `58196a342d7f`, 05:49 UTC) produced nothing. The hook's
  bus logger had a 5 s read timeout and died while the bus was quiet, before
  X-Plane's first reply. The logger now blocks and reconnects.
- **The VS SEL tap with `autopilot_panel` on screen.** No bench screen carries
  it, and adding one is a change to the bench's live pyEfis config.
