# ILCAPS2 evidence (AER-8907, fix-gateway#692)

In every SITLBENCH1 X-Plane run (xp2 to xp4), `APCAPS` was not offered through
the session's paused hold. It came on at the release, then dropped to `DISC` for
0.4 to 1 s about 2 s later. The inner loop writes its keys only while
ArduPlane's heartbeat is at most 1.5 s old (`HOLD_S`). The item named two
suspects: a stall and catch-up in SITL at the unpause, or the bridge cutting
MAVLink frames at the pty. Timestamping the heartbeat at each hop found a cause
behind each, and a third that neither named:

| Where | What | Fix |
|---|---|---|
| SITL's clock | SITL keeps its clock by the mission time in X-Plane's DATA row 1 (ArduPilot `SIM_XPlane.cpp`, `Times`). X-Plane stops that time while paused, but DATA keeps coming. SITL's clock then ran at 0.22x wall time, and SITL itself sent its 1 Hz heartbeat 2.6 to 5.6 s apart | `clutch.SitlClock`: the relay sends SITL X-Plane's own time while it moves, and adds wall time once it has stood for 0.1 s |
| the bridge | A short write to the pty was not finished, and a full pty dropped the whole chunk. On the stand-in this cut nothing (its traffic is small), but a test with a slow reader got 13,824 of 48,000 bytes through dev's bridge | `sitlbench.Outbox`: the rest of a short write is kept and written when the pty can take it; only a backlog past 64 kB is dropped, whole |
| the gateway | `Mav.request_ids` waited for each `COMMAND_ACK` with `recv_match(type="COMMAND_ACK")`, which throws away every other message it reads. It runs every 16 empty 0.1 s polls (the counter never resets). It ate a heartbeat the bridge had delivered in full, every 7 to 37 s in `fix1/`: a 2.0 s gap at the inner loop | the requests are sent without waiting; `process()` logs their acks |

The "113 FPS" in SITL's log is not a burst. SITL reports packets per second of
its own clock, and with that clock at a third of wall time, X-Plane's 50 a
second read as about 150 (the 151.1 FPS line of the bench's `sitl.log`).

## The kit

| File | What it is |
|---|---|
| `probe.py` | SITLBENCH1's rehearsal environment (`../aer-8757-sitlbench1/rehearse.py`: the service's own code, the real ArduPlane SITL and a private gateway from this tree, on side ports), with the stand-in paused twice for 20 s and released. Logs the heartbeat at three hops, in wall time |
| `fake_xplane.py` | SITLBENCH1's stand-in X-Plane with `--pause-file`: while that file exists, DATA keeps coming and the mission time stops, as X-Plane does in the hold (inferred from the bench's `sitl.log`, above) |
| `analyze.py` | One run's summary: the offer after it first came, the heartbeat gaps at each hop, SITL's clock rate through each pause |
| `hbtap.py`, `orchestrate.sh`, `profile.yaml` | The X-Plane session: SITLBENCH1's session and driver, with `hbtap.py` logging SITL's heartbeat (SERIAL2) and the gateway's inner-loop keys with their flags at 10 Hz |

Each run directory holds `keys.csv` (`APCAPS`, `ILCAPS`, `ILENG`, `ILMSG`,
`APMSG` and the old flags, 5 Hz), `gateway.jsonl` (each fixed-wing heartbeat
`InnerLoop.heartbeat` received, and each `request_ids` run with its length),
`sitl.jsonl` (each heartbeat SITL sent on SERIAL2, and `ATTITUDE.time_boot_ms`,
SITL's clock), `bridge.jsonl` (each heartbeat on SERIAL0 as the bridge received
it, with its backlog), `events.json` and `analysis.txt`.

## The stand-in runs (agent container, 2026-12-25)

ArduPlane 4.7.2 SITL, the AFC8b binary (md5 `d57c81e3...`), instance 41:

```sh
PYTHONPATH=<deps> python3 doc/evidence/aer-8907-ilcaps2/probe.py <tree> <run> \
  --binary <AER-8093 kit>/arduplane --kit <AER-8093 kit>
python3 doc/evidence/aer-8907-ilcaps2/analyze.py <run>
```

| Run | Code | SITL's clock through the pauses | SITL heartbeat, longest gap | Inner loop heartbeat: longest gap, gaps over 1.5 s | `APCAPS` from the first offer |
|---|---|---|---|---|---|
| `base1/` | dev | 0.22x, 0.22x | 5.63 s | 5.64 s, 14 | `DISC` in 99 of 665 samples: 95 in the pauses, and 0.5 s just after the second release |
| `fix1/` | the relay's clock and the bridge | 1.00x, 1.00x | 1.07 s | 2.01 s, 6 | offered throughout* |
| `tap2/` | as fix1, bridge and `request_ids` taps | 1.00x (5 s pause) | 1.09 s | 1.99 s, 1: that heartbeat reached the bridge in full and was lost inside a `request_ids` run | offered throughout* |
| `fix2/` | all three | 1.00x, 1.00x | 1.22 s | 1.14 s, 0 | offered throughout* |

\* Counting to the run's end. The 10 to 13 samples after it are the probe's own shutdown.

In `base1/`, in the pauses, the gaps the inner loop saw match the gaps SITL
sent on SERIAL2: the bridge passed what SITL gave it. Its other four gaps, of
2.0 s, are the `request_ids` loss. After the second release the
offer stayed off for 0.5 s (`ILENG` old), until the first heartbeat on SITL's
running clock. That is the pause's stale heartbeat outlasting the release. On
X-Plane the drop came 2 to 4 s after the release, and lasted 0.4 to 1 s. The
stand-in did not reproduce that timing, so the X-Plane session decides whether
the release does anything more.

## `xp1/`: on X-Plane (Beelink, 2026-12-26, session `f3aabc846f54`)

```sh
KEY=<beelink key> sh doc/evidence/aer-8907-ilcaps2/orchestrate.sh xp1
```

SITLBENCH1's session and driver, on the standing service with this branch's
`tools/sitl_bench` installed (`sitlbench.py install` from `~/bench-scratch/AER-8907/fgw`,
then `systemctl restart sitlbench`). The bench gateway ran dev, not this branch:
the `request_ids` fix was not flown here, only on the stand-in. Another run's pyEfis
branch was staged on the bench, and the session ran beside it. The hold lasted
23 s (`timeline.jsonl`), release 08:25:22Z.

| | xp2 to xp4 (dev, 2026-12-25) | xp1 (this branch's relay and bridge) |
|---|---|---|
| AP offered in the hold | never | from 0.8 s before the release (the driver's READY at t 8.4 s) |
| `APCAPS` after the release | `DISC` for 0.4 to 1 s, 2 to 4 s after it | AP offered in every 5 Hz `keys.csv` sample from the first offer (t 8.43 s) to the run's end (t 262 s): 0 without it |
| the inner loop's keys at 10 Hz (`gwkeys.jsonl`) | not logged | from the first offer, 2,511 rows over 255 s: `ILENG` and `ILCAPS` never old, AP always offered |
| SITL's heartbeat (`sitl.jsonl`, SERIAL2) | not logged | 268, longest gap 1.03 s, the hold included |
| SITL's clock in the hold | about a third of wall time (`sitl.log`) | 9.6 s in 9.6 s of wall |

The driver flew SITLBENCH1's whole sequence, and every step passed (`summary.json`):
- AP engaged at t 14.2 s, then HDG and ALT;
- NAV captured, 0.01 nm 45 s later;
- the turn at B, worst 0.32 nm;
- the edit in flight, the turn at C to X, worst 0.15 nm;
- the disconnect, the clutch out.

The bridge dropped 0 bytes (`status`). The frames are not committed: this item is not
judged by its look.

The tap started 9.8 s before the release, after the session's own fixgw restart for the
rail cut. So the gateway side shows the last 2.5 s of the hold with the inner loop up, and
SITL's side the last 9.8 s.

After the run, the Beelink's `~/sitlbench/bin` is left on this branch's code. The copy from
before is in `~/bench-scratch/AER-8907/sitlbench-bin.before`. After the merge, `install`
from dev.
