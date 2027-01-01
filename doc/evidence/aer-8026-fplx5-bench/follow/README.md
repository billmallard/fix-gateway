# FPLX5: the follower on X-Plane (AER-8026, fix-gateway#555)

The definition of done for fix-gateway#280 asks for an X-Plane bench run per
`GPSSRC` value. It must cover a sequence, an Activate Leg, a Direct-To,
approach activation and the missed, each showing the follower's leg matching
within the window. These sessions are that run, under the scope Bill accepted
on AER-8026 (2026-12-14):

- With `GPSSRC` 1 our engine follows X-Plane.
- With `GPSSRC` 0 a lasting difference is said, and nothing is written. X-Plane's
  leg cannot be set; see `../README.md`.

**Result: every item is shown for both values, and X-Plane's truth log agrees
with all 51 judged steps.**

| `GPSSRC` | Item | Session | What happened |
|---|---|---|---|
| 1 | sequence | all `GPSSRC` 1 sessions | our engine sequenced itself 0.3 to 7.0 s behind X-Plane; no `FPLCMD` written (XPB-001) |
| 1 | Activate Leg, two entries on | `0e5638ddcee9` en1 | `ACT 5` 2.8 s after X-Plane moved to KWANG |
| 1 | Activate Leg, one entry on | `5a8602431bd2` en1 | reads as a sequence: `ACT 4` at 20.6 s, the window, by design |
| 1 | Direct-To | `5a8602431bd2` en1 | `DTO 3` 2.3 s after X-Plane went direct to GVO |
| 1 | approach activation | `1b08c24f0912` app1 | `ACT 3`, the approach's own GVO, 2.5 s after the driver's direct-to |
| 1 | the missed | `1b08c24f0912` app1 | `RESUME` as X-Plane went on to HANNU; our engine on HANNU with it |
| 0 | sequence | `c95602fee7cf` en0, `36da92c04098` app0 | our engine sequenced itself 0.3 to 7.3 s behind; no message, nothing written |
| 0 | Activate Leg | `c95602fee7cf` en0 | `XP LEG DIFFERS`, partial, at 20.5 s, nothing written; cleared 0.5 s after X-Plane came back |
| 0 | Direct-To | `c95602fee7cf` en0 | `XP LEG DIFFERS` at 20.8 s, nothing written; cleared 0.5 s after X-Plane's direct-to back |
| 0 | approach activation | `36da92c04098` app0 | our engine sequenced into the approach itself: no message, nothing written |
| 0 | the missed | `36da92c04098` app0 | our engine suspended at the MAP, X-Plane on to HANNU: `XP LEG DIFFERS` at 19.3 s, nothing written; the pilot's `RESUME` cleared it in 0.5 s |

## Sessions (SR22 G1000, X-Plane 12, xplane-fpl-bridge 0.1.1)

| Dir | Session | Gateway | Profile | Steps |
|---|---|---|---|---|
| `2026-12-15-en1-5a8602431bd2/` | `5a8602431bd2` | `eba5185` | `f-en1.yaml`, then ending after GOLET | 6 PASS, 2 FAIL (below) |
| `2026-12-16-en1-0e5638ddcee9/` | `0e5638ddcee9` | `eba5185` | `f-en1.yaml`, then ending after GOLET | 4 PASS, 1 FAIL (below) |
| `2026-12-16-app1-53e8f51340f3-before-fix/` | `53e8f51340f3` | `eba5185` | `f-app1.yaml` | 12 PASS; kept for the bug it showed |
| `2026-12-17-app1-1b08c24f0912/` | `1b08c24f0912` | `beb6446` | `f-app1.yaml` | 13 PASS |
| `2026-12-17-en0-c95602fee7cf/` | `c95602fee7cf` | `beb6446` | `f-en0.yaml` | 7 PASS |
| `2026-12-17-app0-36da92c04098/` | `36da92c04098` | `beb6446` | `f-app0.yaml` | 13 PASS |

The en1 sessions ran on `eba5185`, before `beb6446` changed how the follower
numbers slots. That change matters only past a leg with no fix or a joined
hold. The en route route here has neither, so their slots are the same under
both commits.

The en1 FAILs:
- **A Direct-To to RZS, already passed (`5a8602431bd2`).** X-Plane undid it
  itself: the plugin reported entry 1, then entry 2 again 0.1 s later. There
  was nothing to follow, and nothing was written.
- **The Activate Leg one entry on (`5a8602431bd2`).** It was followed after the
  window, as a sequence is. The step had expected the pilot-action path.
- **A Direct-To with no link (`0e5638ddcee9`).** The Activate Leg to KWANG took
  X-Plane past the profile's last fix (GOLET), so the driver ended the session.
  The profiles now end after DEANO.

Sessions not kept: `a9a4dcc304cd` and `57695851907c` (2026-12-15) and
`a2e6ed9b0976` (2026-12-16) failed in the kit before any step. A shared port
was still held from the previous session, and our engine was activated before
X-Plane's GPS ident had arrived. `kit/` has the fixed kit.

The 2026-12-16 app1 run (`53e8f51340f3`) passed every step it judged.
`plugin.jsonl` and `bus.csv` there show `XP LEG OFF PLAN` after the missed. The
follower took a point's index for our engine's slot, and the missed approach's
climb (a leg with no fix) moved one by one. `beb6446` fixed it, and the 2026-12-17
app1 shows the missed without it.

## How it ran

Each session ran a private gateway from the branch on the Beelink, beside the
bench's own gateway, which was not touched (`kit/session.sh`). It ran netfix,
the flight plan engine, and the xplane plugin's crossfill and RREF rows. Each
mode had its own ports, because the driver starts the next session before the
previous one's stop hook has run.

`kit/xf5f.py` relays the crossfill to xplane-fpl-bridge. Through the relay it
puts a pilot's Activate Leg (`set_dest`) or Direct-To (`direct_to`) on X-Plane's
side. It reads X-Plane's GPS ident and course over RREF, commits our plan with
pyEfis's FixBridge and procedure loader, and judges each step live.
`kit/check_truth.py` then checks each step's X-Plane fix against the driver's
truth log, with the clocks aligned on aircraft position (median 0.00004 deg).
X-Plane shows that fix within 2 s of the step every time (`truth_check.txt`).

Per session:
- `steps.jsonl` and `events.log`: the steps and the injections.
- `bus.csv`: the private bus at 2 Hz (`GPSSRC`, `FPLACTLEG`, `FPLSTATE`, `FPLSUSPMAP`, `FPLCMD`, `FPLCMDACK`, `XFSTAT`, `XFMSG`, our and X-Plane's fix).
- `xp.jsonl`: X-Plane's ident, course and position at 2 Hz.
- `plugin.jsonl`: the in-sim plugin's messages, with entries as idents only.
- `truth.jsonl`, `timeline.jsonl` and `session.json`: the driver's.
- `truth_check.txt`: the truth check's output.

The relay's and the gateway's raw logs are not committed, because X-Plane's
read-backs carry its licensed nav data (XPB-021).

```sh
sh ../sim-session.sh submit kit/f-app1.yaml AER-8026          # f-en1, f-en0, f-app0 likewise
# on the Beelink, one follower per session, in the mode's own directory:
XF5F_ARGS='--mode app1 --deadline <epoch>' python3 sim_follow.py --sid <sid> --dir . \
    --on-start 'sh session.sh start' --on-end 'sh session.sh stop' --deadline <UTC>
sh ../sim-session.sh fetch <sid> <dir>
python3 kit/check_truth.py <dir> > <dir>/truth_check.txt
# by day, against the stand-in (X-Plane, the plugin and the driver):
python3 kit/fake_xp5.py --mode app --port 49821 --xp-port 49100 --speed 4
XP=127.0.0.1 XPPORT=49100 XF5F_ARGS="--mode app1 --plugin-port 49821 --xp-port 49100 --rref-port 49180" \
    sh kit/session.sh start
```
