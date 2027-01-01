# AUD0d on X-Plane: the audio panel with no RADIOS layer (AER-8024)

Sim-bench session `4c8dddd28cb6`, flown 2026-12-14 05:34:55 to 05:51:14 UTC, X-Plane 12 at `10.110.10.167`, on V27 en route (`profile.yaml`). **Result: 19 of 19 cases pass** (`run1/steps.jsonl`, `run1/summary.txt`): 15 requests, 3 refusals and the start check.

The done-when of fix-gateway#428 asks for "an X-Plane bench run of the AUD2 cases that touched RADIOS, plus a MODE round trip ALL to CREW to ALL on a passenger seat". AUD2 touched RADIOS in its MODE ISO and MODE CREW presets (`aer-7458-aud2-bench`, H and H2) and in the copilot's RADIOS off and on (J and K). AUD1 touched it in `RX 2 OFF` and `RX 2 ON` (E and F) and in the refused `RX 1 OFF` (I). Here each of these runs on the receiver keys, which are now the whole listen.

## What ran

The Beelink ran this branch at `9bef0867` (`run1/FGW_SHA`) as a **private gateway** beside the bench's own, as AUD1's kit did (`aer-7360-aud1-bench`): netfix on 3491, the `audio` plugin with `mixer: xplane`, and the `xplane` plugin with only its `audio:` adapter. The bench's fixgw and pyEfis were not touched. `9bef0867`'s audio, X-Plane and netfix code is identical to the PR's later merge of `dev`.

**Truth comes from outside the system under test.** `aud0d.py` subscribed X-Plane's 16 audio datarefs over RREF on its own socket (`run1/truth.jsonl`). The gateway's keys came over netfix (`run1/bus.jsonl`). A case passed only when:
- X-Plane reported every expected dataref, heard after the write;
- every expected bus key read its value;
- `AUDACK` caught up with the new `AUDSEQ`.

A refusal passed only when `AUDSEQ` and every X-Plane dataref stayed put for 2 s.

## Results

Latencies run from the `AUDCMD` write. X-Plane's RREF stream runs at 10 Hz.

| Case | Request | X-Plane reported, or the bus for station 3 | Latency | |
|---|---|---|---|---|
| A | `MODE ALL` from first boot | `audio_selection_com2` and `_copilot` 1: COM2 joins ALL's default set | 0.18 s | pass |
| B (AUD2 H) | `MODE ISO` | copilot COM1, COM2 and marker 0; pilot unchanged | 0.22 s | pass |
| C (AUD2 K, AUD1 F) | `LISTEN 2 COM1 ON` | `audio_selection_com1_copilot` 1, COM2 still 0 | 0.10 s | pass |
| D (AUD2 H2) | `MODE CREW` | copilot COM2 and marker back to 1: the crew's default set | 0.10 s | pass |
| E, F (AUD2 J and K, AUD1 E and F) | `LISTEN 2 COM1 OFF`, `ON` | `audio_selection_com1_copilot` 0, then 1 | 0.12 s, 0.10 s | pass |
| G1 | `MODE ALL` | `AUD3COM1` and `AUD3COM2` true, `AUD3NAV1` and `AUD3MKR` false | 0.10 s | pass |
| G2, G3 | `LISTEN 3 NAV1 ON`, `LISTEN 3 COM1 OFF` | the passenger's own picks | ack 0.22 s, 0.10 s | pass |
| G4 | `MODE CREW` | all four of station 3's receivers false | 0.10 s | pass |
| G5 | `MODE ALL` | COM1 and COM2 back, NAV1 gone: the picks do not survive, as Bill accepted | 0.12 s | pass |
| H (AUD1 I) | `LISTEN 1 COM1 OFF`, the pilot's mic on COM1 | refused (I1): nothing moved, logged `the pilot always hears the COM their mic selects (I1)` | | pass |
| I | `LISTEN 1 COM2 OFF` | `audio_selection_com2` 0; COM1 still 1 | 0.20 s | pass |
| J | `RX 2 OFF` | refused, logged `unknown verb 'RX'`; nothing moved | | pass |
| K | `MIC 1 2` | `audio_com_selection` 7, `audio_selection_com2` 1 | 0.04 s | pass |
| L | `LISTEN 1 COM2 OFF`, the mic now on COM2 | refused (I1): nothing moved. Not logged again, because a refusal is logged once per cause | | pass |
| M, N | `LISTEN 1 COM1 OFF`; `MIC 1 1` | `audio_selection_com1` 0; then `audio_com_selection` 6 and COM1 1 | 0.16 s, 0.20 s | pass |

`AUDACK` followed every one of the 16 `AUDSEQ` values, 0.02 to 0.21 s after each (`run1/summary.txt`). `AUDPATH` read 4 UNKNOWN until X-Plane answered, at +46.7 s, then 3 SIM for the rest of the run.

The gateway log has one other warning, `xplane: recv error ([Errno 9] Bad file descriptor)` at 05:51:15. That is the stop hook closing the gateway's socket, after the last case.

## Not covered

- **Station 3 is gateway state only**: X-Plane has no third audio panel (brief 7.1). G1 to G5 are judged on the bus, not on the sim.
- **The panel.** This drove `AUDCMD` over netfix, as a panel writes it, not by pressing the Tessera. The page's change (RADIOS gone, key 11 free) is covered by `tests/plugins/tessera/test_tessera_audio.py` and the render sheet. A press there writes exactly these verbs.
- **No audio was listened to.**

## How it was run

1. The kit (`profile.yaml`, `session.sh`, `aud0d.py`, `overrides/`) and a `git archive` of `9bef0867`'s `src/` went to `~/bench-scratch/aer-8024/` on the Beelink.
2. A rehearsal against AUD1's stand-in X-Plane (`fake_xplane.py` on 127.0.0.1) passed 19 of 19 first.
3. `sim-session.sh submit profile.yaml AER-8024` (maos-workspace) queued the session. Then `sim_follow.py --sid 4c8dddd28cb6 --on-start "sh session.sh start" --on-end "sh session.sh stop"` ran the hooks when it flew (`run1/events.log`).
4. `python3 summarize.py run1 > run1/summary.txt` built the summary.
