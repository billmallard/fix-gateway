# AUD1 on X-Plane: audio panel requests reaching the sim's audio panels (AER-7360)

Sim-bench session `c8c45ecc3972`, 2026-12-06 05:17 to 05:33 UTC, X-Plane 12 at
`10.110.10.167`, aircraft SR22, flying V27 en route on the driver's autopilot
(`profile.yaml`). Result: **13 of 13 cases pass** (`run1/steps.jsonl`,
`run1/summary.txt`).

The done-when of fix-gateway#392 is "on the bench: a `MIC` and a `LISTEN` request
reach X-Plane's datarefs, and `AUDACK` follows `AUDSEQ`". Cases A, B, J and K
are `MIC`. C, D and G are `LISTEN`. Every changing case shows `AUDACK`
catching up with `AUDSEQ`.

## What ran

The Beelink ran this branch at `98a79fb3` (`run1/FGW_SHA`) as a **private
gateway** beside the bench's own. The bench's fixgw and pyEfis were not touched
or restarted. The private gateway had three plugins (`overrides/`):

- netfix on port 3491;
- the `audio` plugin with `mixer: xplane`;
- the `xplane` plugin with only its `audio:` adapter, on `udp_in` 49011. It had
  no DATA rows, no datarefs, no dataref writes, and every other adapter off.

So the only datarefs written to X-Plane were the 16 audio-panel ones.

**Truth comes from outside the system under test.** `aud1.py` subscribed X-Plane's
16 audio datarefs over RREF on its own UDP socket (port 49021). Every change is
in `run1/truth.jsonl`. The gateway's keys came over netfix into `run1/bus.jsonl`.
Each case wrote one `AUDCMD` line as a panel would (`"<seq> VERB args"`). It
passed only when X-Plane reported every expected dataref, heard after the
write, and `AUDACK` then equalled the new `AUDSEQ`.

## Results

Latencies are from the `AUDCMD` write. X-Plane's RREF stream runs at 10 Hz, so
a reading lands up to 0.1 s after X-Plane applies a change.

| Case | Request | X-Plane reported (its own datarefs) | X-Plane | `AUDACK` = `AUDSEQ` | |
|---|---|---|---|---|---|
| start | (restore at startup) | the first block: com-auto 0 on both panels, both mics COM1 (6), COM1 and marker heard | +34.1 s after the hook (X-Plane answering) | `AUDSEQ` 1 acked; `AUDPATH` 4 UNKNOWN until then, then 3 SIM | pass |
| A | `MIC 2 2` | `audio_com_selection_man_copilot` 7, `audio_selection_com2_copilot` 1 | 0.020 s | 2 at +0.018 s | pass |
| B | `MIC 1 2` | `audio_com_selection` 7, `audio_selection_com2` 1 | 0.222 s | 3 at +0.206 s | pass |
| C | `LISTEN 1 NAV1 ON` | `audio_selection_nav1` 1 | 0.202 s | 4 at +0.197 s | pass |
| D | `LISTEN 1 NAV1 OFF` | `audio_selection_nav1` 0 | 0.101 s | 5 at +0.100 s | pass |
| E | `RX 2 OFF` | copilot COM1, COM2 and marker all 0, sent as `RX and <source>` | 0.121 s | 6 at +0.104 s | pass |
| F | `RX 2 ON` | the same three back to 1: the receivers were remembered | 0.202 s | 7 at +0.192 s | pass |
| G | `LISTEN 2 ADF1 ON` | `audio_selection_adf1_copilot` 1 | 0.101 s | 8 at +0.096 s | pass |
| H | a click in the sim: `audio_selection_com1` = 0, DREF from outside the gateway | 0, then back to 1 after 1.275 s (the 1 s settle, then the resend) | | `AUDACK` 8, then 0, then 8; `AUDPATH` stayed 3 | pass |
| H2 | the same switch clicked every 0.2 s for 4 s | held off the block, the adapter resending each second | | `AUDPATH` 5 NOT APPLIED once, then 3 SIM | pass |
| I | `RX 1 OFF` (refused: I1) | nothing changed | | `AUDSEQ` stayed 8 | pass |
| J | `MIC 1 1` | `audio_com_selection` 6 | 0.222 s | 9 at +0.207 s | pass |
| K | `MIC 2 1` | `audio_com_selection_man_copilot` 6 | 0.202 s | 10 at +0.196 s | pass |

**The X-Plane names hold.** These are their first check on the running sim. All 16
datarefs, the copilot's included (X-Plane 12), take a DREF and report it back.
Whether `audio_com_selection` 7 turns COM2 listen on by itself, as Laminar
documents, is not shown: the block sent COM2 listen 1 too (`MIC` turns that
COM's listen on, brief 2.3).

**The read-back is a read-back.** `AUDACK` moved only after X-Plane reported
the block (the AUDSEQ table in `run1/summary.txt`). In H, X-Plane left the
confirmed block, and `AUDACK` went to 0 within one RREF period. The adapter
logged `audio station 1 COM1: X-Plane holds 0.0, the panel 1; sent again`
once (`run1/gateway.log`).

**H2 shows NOT APPLIED, briefly.** `AUDPATH` flips to 5 only when `AUDACK` has
been behind for more than 2 s without a break. In H2 the script re-clicked
every 0.2 s, and the adapter resent once a second. X-Plane was off the block
from +38.10 to +40.23 s, a continuous 2.13 s, and `AUDPATH` read 5 from +40.14
to +40.24. After that each resend briefly put the block back, the read-back
re-acked it, and the later departures (about 1.1 s each) stayed under 2 s.
That is the design: a departure the mixer undoes within 2 s is not
annunciated. But the run shows NOT APPLIED for 0.1 s, not for the whole hold.

## Not covered

- **The bus logger reconnected 17 times** in the first 34 s (`run1/steps.jsonl`,
  `bus logger reconnecting`). That was before X-Plane answered, while the private
  bus was quiet: a 1 s read timeout broke its socket file. After X-Plane came up,
  the longest gap in `run1/bus.jsonl` is 0.57 s, and every case read the bus. The
  logger's timeout handling is the script's fault, not the gateway's.
- **X-Plane's own panel before the gateway's first block** is not in the truth log.
  The block had already landed by the first reading at +34.1 s (com-auto 0).
- **Stations 3 to 8, the intercom, isolation, the levels and the alerts** are
  gateway state only: X-Plane models none of them (brief 7.1). They are proven by
  the unit tests, not by this run.
- **No audio was listened to.** The datarefs are what X-Plane's panel uses. Whether
  the sim's sound followed them was not heard.
- **The display.** No page draws the lamps yet (AUD2).

## How it was run

1. The kit (`profile.yaml`, `session.sh`, `aud1.py`, `overrides/`) and a
   `git archive` of `98a79fb3`'s `src/` went to `~/bench-scratch/aer-7360/run1/`
   on the Beelink.
2. A rehearsal against a stand-in X-Plane (`fake_xplane.py`, in the sandbox and on
   the Beelink, 13/13) came first. It found two timer defects, fixed in
   `608836c` before the session.
3. `sim-session.sh submit profile.yaml AER-7360` (maos-workspace) queued it. Then
   `sim_follow.py --sid c8c45ecc3972 --on-start "sh session.sh start" --on-end
   "sh session.sh stop"` ran the hooks when it flew (`run1/events.log`).
4. `python3 summarize.py run1 > run1/summary.txt` built the summary.
