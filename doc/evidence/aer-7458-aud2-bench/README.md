# AUD2 on the bench Tessera: the AUDIO page pressed on the real panel (AER-7458)

## Run B: the page after Bill's layout notes (no sim)

2026-12-06 22:58 to 22:59 UTC, the Beelink, its own fixgw on this branch at
`97c8d5c` (`runB/FGW_SHA`), the same panel and the same no-mixer setup as run A.
This is the page as it ships now: SEAT on key 1, one MODE key on key 2, ICS and
ALERTS on keys 3 and 4. Result: **33 of 33 cases pass**, 32 presses and the start check (`runB/steps.jsonl`,
`runB/aud2.out`).

The steps are run A's, on the new key ids, with the three mode presses moved to
the MODE key. They step it ALL, ISO, CREW and, at the end, ALL again:

| Seat | MODE shown | `AUDCMD` the press wrote | Bus after | MODE then shows |
|---|---|---|---|---|
| 1 | ALL | `10 MODE ISO` | `AUDMODE` 1, `AUD2RX` false (the ISO preset) | ISO |
| 1 | ISO | `11 MODE CREW` | `AUDMODE` 2, `AUD2RX` true, `AUD3RX` false | CREW |
| 1 | CREW | `26 MODE ALL` | `AUDMODE` 3, `AUD3RX` true | ALL |

Every other case matches run A on its new key, every write came 2 to 4 ms after
its `AD_PRESS`, and the fixed keys (RADIOS at seat 1, ALERTS at seat 1, MIC 1 at
seat 3) wrote nothing.

![After H (MODE ISO), H2 (MODE CREW), O (passenger off the intercom), ZB (MODE ALL)](runB/bench_steps.png)

Left to right, top to bottom: after case H, H2, O and ZB, drawn by the
firmware's own renderer from `runB/layouts/`, with a rail of the keys button
alone, as for run A.

## Run A: the panel, the gateway and the lamps (no sim)

The page before Bill's layout notes: ISO, CREW and ALL on keys 1 to 3, SEAT on
key 4, ICS on 12 and ALERTS on 17. The run below used those ids.

2026-12-06 16:31 to 16:32 UTC, the Beelink. Its own fixgw ran this branch at
`5072228` (`runA/FGW_SHA`), staged with `bench-deploy.sh --ref
fix-gateway=aer-7458/aud2-audio-rail`. The audio plugin ran with no mixer
(`AUDPATH` 0 NONE). The panel was the bench's GUITION board on Tessera 1.2.12.
Result: **31 of 31 cases pass** (`runA/steps.jsonl`, `runA/aud2.out`).

| Seat, view | Key pressed | `AUDCMD` the press wrote | Bus after | Lamp |
|---|---|---|---|---|
| 1, LISTEN | NAV 1, twice | `1 LISTEN 1 NAV1 ON`, then `2 LISTEN 1 NAV1 OFF` | `AUD1NAV1` true, then false | ON, then OFF |
| 1 | MIC 2, twice; MIC 1 | `MIC 1 2`, `MIC 1 0`, `MIC 1 1` | `AUD1MIC` 2 (and `AUD1COM2` on), 0, 1 | MIC 2 ON, OFF; MIC 1 ON |
| 1 | COM 2 | `LISTEN 1 COM2 OFF` | `AUD1COM2` false | OFF |
| 1 | RADIOS, ALERTS | **nothing** (I1, I2) | unchanged | ALWAYS ON |
| 1 | CREW | `MODE CREW` | `AUDMODE` 2, `AUD3RX` false | ON |
| 2 (SEAT, wrote nothing) | RADIOS, twice | `RX 2 OFF`, `RX 2 ON` | `AUD2RX` false, true | OFF, ON |
| 2 | ADF, twice | `LISTEN 2 ADF1 ON`, `OFF` | `AUD2ADF1` | ON, OFF |
| 3 | MIC 1 | **nothing** (I3) | `AUD3MIC` 0 | CREW ONLY |
| 3 | ALERTS, ICS, ICS, ALERTS | `LISTEN 3 ALRT ON`, `ISO 3 ON`, `ISO 3 OFF`, `LISTEN 3 ALRT OFF` | `AUD3ALRT`, `AUD3ISO` (`AUD3GRP` 0 while off the intercom) | as the bus |
| 4, then 1 | SEAT | nothing | | SEAT 4 PASSENGER, SEAT 1 PILOT |
| 1, LEVELS | VOLUME -, +; ALERT LEVEL +, -; SQUELCH +, - | `VOLSTEP 1 -2`, `+2`, `ALRTSTEP 1 +2`, `-2`, `SQLSTEP +1`, `-1` | `AUD1VOL` -14, -12; `AUD1ALRTV` 12, 10; `AUDSQL` 4, 3 | the values |
| 1, LISTEN | ALL | `MODE ALL` | `AUDMODE` 3 | ON |

Every press that should write wrote exactly one `AUDCMD` line, 1 to 4 ms after
the `AD_PRESS`, and every press that should not write wrote none in 1.5 s.

**What this proves on the hardware.** The verb is chosen by the plugin from
the page the panel last accepted. So `RX 2 OFF` after the SEAT press shows the
panel had taken the seat-2 page. And `ON` against a dark lamp, `OFF` against a
lit one, shows the plugin picked the verb from the lamp it had drawn. The
lamp column is the shipped page drawn by the branch's own `Page` code from the
bench bus at that moment (`runA/layouts/<case>.json`). The four below are
drawn by the firmware's own renderer from those layouts:

![After C (MIC 2 on), J (copilot radios off), O (passenger off the intercom), U (volume -2)](runA/bench_steps.png)

Left to right, top to bottom: after case C, J, O and U. The rail shows only the
keys button because the run cut the rail to the AUDIO page (below).

## Run C: the seat's ISO key and MODE at a passenger's seat (no sim)

Bill's 2026-12-07 ruling. Key 3 reads ISO, lit while the seat is isolated.
MODE takes a press only at seats 1 and 2, and its centre is blue. Run
2026-12-07 14:34 UTC on the Beelink, fixgw on this branch at `604f420`
(`runC/FGW_SHA`), the same panel and the same no-mixer setup as run B.
Result: **34 of 34 cases pass**, 33 presses and the start check
(`runC/steps.jsonl`, `runC/aud2.out`).

The steps are run B's with key 3's lamps inverted, plus one new case:

| Seat | Key pressed | `AUDCMD` the press wrote | Bus after | Key then shows |
|---|---|---|---|---|
| 3 | ISO (dark) | `ISO 3 ON` | `AUD3ISO` true, `AUD3GRP` 0 | ISO, ON (lit) |
| 3 | ISO (lit) | `ISO 3 OFF` | `AUD3ISO` false | ISO, OFF |
| 3 | MODE (showing CREW) | **nothing** | `AUDMODE` still 2 | CREW, SET BY CREW |

MODE at seat 1 still stepped ALL to ISO, ISO to CREW and CREW to ALL. No verb
changed, so run 1's X-Plane results stand for every press.

![After MODE ISO, seat 3 ISO on, MODE at seat 3, MODE ALL](runC/bench_steps.png)

Left to right, top to bottom: after case H, O, P2 and ZB, drawn by the
firmware's own renderer from `runC/layouts/`, with a rail of the keys button
alone.

## Run 1: through to X-Plane

Sim-bench session `bcb249a587b8`, flown 2026-12-07 05:15:52 to 05:32:22 UTC in
the 23:00-06:00 Central window, after AER-7434. `sim_follow.py` on the Beelink
called `sh session.sh start sim` and `stop` (`run1/follow_events.txt`). The
bench fixgw was on this branch at `97c8d5c` (`run1/FGW_SHA`), with the audio
plugin on `mixer: xplane` and the xplane plugin's `audio:` adapter on.
`AUDPATH` read 3 (SIM) before the first press. The steps are run B's.

Result: **33 of 33 cases pass**, 32 presses and the start check
(`run1/steps.jsonl`, `run1/aud2.out`). Each write landed 1 to 7 ms after its
`AD_PRESS`. X-Plane's own audio datarefs, read over RREF on the script's own
socket (`run1/truth.jsonl`), changed after the press in all 11 cases that
check them, 0.04 to 0.14 s after it:

| Case | `AUDCMD` | X-Plane dataref after the press |
|---|---|---|
| A, B | `LISTEN 1 NAV1 ON`, `OFF` | `audio_selection_nav1` 1, 0 |
| C | `MIC 1 2` | `audio_com_selection` 7, `audio_selection_com2` 1 |
| E | `MIC 1 1` | `audio_com_selection` 6 |
| E2 | `LISTEN 1 COM2 OFF` | `audio_selection_com2` 0 |
| H (MODE from ALL) | `MODE ISO` | `audio_selection_com1_copilot` 0 |
| H2 (MODE from ISO) | `MODE CREW` | `audio_selection_com1_copilot` 1 |
| J, K | `RX 2 OFF`, `RX 2 ON` | `audio_selection_com1_copilot` 0, 1 |
| K2, K3 | `LISTEN 2 ADF1 ON`, `OFF` | `audio_selection_adf1_copilot` 1, 0 |

The other cases are judged on the gateway state and the lamp, as in run B:
stations 3 and 4, the intercom, the levels and the alerts have no X-Plane
dataref.

## How it was run

- `session.sh start [sim]`, under the bench lock: back up the live
  `connections/tessera.yaml`, `connections/audio.yaml`, `audio_state.json`
  (and `connections/xplane.yaml`). Cut the rail to the AUDIO page alone, so
  the panel opens on it: no script can tap the rail. Remove
  `audio_state.json`, so the audio plugin starts from first boot. With `sim`,
  also set `mixer: xplane` and add `audio: {enabled: true}` to the xplane
  plugin. Restart fixgw, then start `aud2.py` detached.
- `aud2.py <dir> [<x-plane host>]` presses each key with the firmware's own
  `AD_PRESS <id>`, written to `/dev/tessera` from a second writer: the queue a
  touch goes into (`aer-6622-tessera-bench/README.md`). It logs the bus over
  netfix (port 3490) to `bus.jsonl`, and each case to `steps.jsonl`.
- `session.sh stop`: remove each file and copy the backup back, `cmp` it,
  restart fixgw.
- `bench_steps.png`: the steps in `doc/plugins/images/tessera/README.md`
  ("The audio page"), with `runA/layouts/{C_mic2,J_rx2_off,O_ics3_off,U_vol_down}.json`
  and a rail of the keys button alone.

## Not covered

- **The glass itself.** The panel has no screenshot. The lamps are the page
  drawn from the logged bus by the same code the plugin runs, not a photograph.
- **A finger and the rail tap.** `AD_PRESS` skips the touch scan, and the rail
  was cut to one page. The six-page rail with AUDIO is the bench's live rail
  outside these runs.
- **Two heads.** One panel is on the bench.
- **Audio.** Nothing was listened to. Stations 3 and 4, the intercom, the levels
  and the alerts are gateway state only; X-Plane models none of them.
