# ILALT1 strip (AER-8984), flown in STALLPROF1's session (AER-8909)

Session sp4, 2026-12-26 06:20Z, on the Beelink: X-Plane 12's SR22, the
standing ArduPlane SITL booted with this branch's `tools/sitl_bench/sr22.parm`
(AIRSPEED_MIN 40, AIRSPEED_STALL 33.4, TECS_SINK_MAX 10, confirmed from the
boot's dataflash PARM records). The gateway ran fix-gateway
`aer-8909/aoa-cal-owner` (`f9ac61ed`, PR #749). The kit, and its README, are
`doc/evidence/aer-8909-stallprof1/` on that branch.

The idle cut in ALT starts at drive.log `t` 218 (`EVENT idle cut in ALT`, 107.8
KIAS, 6,136 ft). The guidance computer's minimum (1.3 x 65 = 84.5 KIAS) acted at
94 KIAS: APMSG "Min speed: holding 85 kt", `APSPD` 1, ALT still the mode shown.
It held 84.5 KIAS, worst 83.2, giving up 2,508 ft at about 1,180 fpm over the
120 s watched (`STEP the idle hold`). The bench guard (78 KIAS) never tripped.

| File | What it is |
|---|---|
| `sp4/keys.csv` | the gateway's keys at 5 Hz, the whole session (the VS climb case first) |
| `sp4/truth.jsonl` | X-Plane's own record |
| `sp4/drive.log`, `sp4/summary.json` | the driver's steps |
| `sp4/idle_alt_min_speed*.png` | the kiosk during the idle hold: Map tab, then the autopilot panel with APMSG |

The dataflash for the TECS underspeed check (`TECS.f` bit 0) is on the Beelink,
too large to commit: `~/bench-scratch/AER-8984/sp4/00000014.BIN` (md5
3b73702c27f13deef3d28339d688dc9e), and sp3's (the same two cases flown
earlier) is `~/bench-scratch/AER-8984/sp3/00000012.BIN`.

**TECS check (2026-12-26, sp4's `00000014.BIN`, md5 as above):** the boot's
PARM records read AIRSPEED_MIN 40, AIRSPEED_STALL 33.4, TECS_SINK_MAX 10 and
TECS_SPDWEIGHT 0. Of 3,402 TECS records in GUIDED (16 to 361 s, which covers the
whole coupled flight, ILENG true 25 to 367 s in `keys.csv`), none has
`TECS.f` bit 0 (underspeed). So ArduPlane's own floor never acted. Only the
guidance computer's minimum flew the descent. Bit 1 (badDescent) is set in
2,099 of them. That flag only changes TECS's speed demand, which
TECS_SPDWEIGHT 0 ignores.
