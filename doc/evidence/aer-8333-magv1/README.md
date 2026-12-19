# MAGV1 bench evidence (AER-8333, fix-gateway#591, #601)

This folder holds the live X-Plane check of #601. When the magnetic model stands aside for a simulator, it now clears the quality flags it last wrote on MAGVAR. Bench: the Beelink, which takes X-Plane over RREF through its standing config. Both sessions were queued with maos-workspace `sim-session.sh submit fp8-ksmx-rnav30-missed AER-8333`. Each was run on the Beelink by `sim_follow.py --sid <id> --on-start "sh session.sh start" --on-end "sh session.sh stop"`.

## Run 2: the handover itself (session dacef36a9a72, 2026-12-19 05:00 UTC)

`run2_session.sh` makes no restarts.
- fixgw pid 1288015 ran on dev `27bb5b87`, which contains `8994647`, from 2026-12-18 23:13:11 UTC.
- In that process, compute handed MAGVAR to X-Plane at 23:15:42: "FIX key MAGVAR has a second writer: xplane now writes it, compute already did". This is the same handover that left MAGVAR Old on 2026-12-17.
- The process's journal has no netfix MAGVAR writer, so nobody cleared the flag by hand.

Readings (`run2_start.txt`):

| time (UTC) | MAGVAR | TRACKM | LAT | what it is |
|---|---|---|---|---|
| 05:00:36 (+30 s) | Old | Old | Old | X-Plane not feeding yet: every key expired since the previous X-Plane run |
| 05:03:07 (+3 min) | `00000` | `00000` | `00000` | X-Plane feeding. Fresh with no hand clear |
| 05:08:08 (+8 min) | Old | Old | Old | the session had ended (driver error: autopilot did not couple), so every key expired |

![run 2, the whole glass at 05:03 UTC](run2_h3min.png)
![run 2, the HSI at 2x nearest-neighbour: magenta track diamond at 073, under TRK 073 MAG](run2_hsi_h3min_x2.png)

## Run 1: restarts (session 2c3ef19d1d7c, 2026-12-18 05:00 UTC)

`run1_session.sh` restarted fixgw on dev `638ac769`, which contains the fix, and then again on `aer-8333/bench`. Every read in both phases was `00000`. But X-Plane was already feeding when fixgw started, so compute stood aside before it ever wrote MAGVAR. These restarts never exercised the handover, and the run is not proof of the fix. It does show the glass reads fresh on dev.

![run 1, phase B: the HSI at 2x, diamond at about 267](run1_hsi_B_fix_2min_x2.png)

## Before (dev without the fix, 2026-12-17)

These are from the Beelink journal, quoted on AER-8333. fixgw started at 14:25 UTC. At 14:39:28 it logged "xplane now writes it, compute already did". MAGVAR read Old until netfix wrote it at 15:43:17, the hand `fixgwc flag MAGVAR o false`. The 00:57 UTC start that the issue reports went the same way.

## Not shown

I could not read MAGVAR's flag at 23:15:42 itself, so I cannot show that compute's last write there was old. The bug needs that condition. On 2026-12-17 it held in both handovers.
