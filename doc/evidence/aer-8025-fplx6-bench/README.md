# FPLX6 on X-Plane: the way back, three cases (AER-8025)

Sim bench, 2026-12-14, X-Plane 12.4.4 (build 12441), SR22 G1000, in-sim plugin
`xplane-fpl-bridge` 0.1.1. The driver flew KSBA RZS GVO V27 AVOLS KSMX, starting
6 nm before RZS at 7,000 ft (`kit/profile_*.yaml`).

## How the sessions were set up

- **The X-Plane-side edit** is the driver's own plan load, about 55 s into each
  session. To the in-sim plugin it is a `XPLMLoadFMSFlightPlan` call from another
  plugin, the same thing as an edit made on the G1000's pages.
- **The gateway** is a private one on the Beelink (`kit/session.sh`, netfix 3492),
  built from fix-gateway #542 (`ce7f50f`, merged as `e3031f7`). It runs only netfix,
  the flight-plan engine and the xplane plugin's crossfill, with `XFILL` 2. The
  bench's own gateway and pyEfis were not touched.
- **The importer** is the pyEfis FPL page from pyEfis #864 (`ffdc393`, merged as
  `b703770`), running offscreen with `xplane_import` on, on a real pyavtools FIX
  client (`kit/xf6_glass.py`). It grabbed the page at every change of the crossfill
  or route keys and logged those keys to `<case>/steps.jsonl`.

X-Plane's raw plugin log is not committed: it carries the sim's licensed navdata
(XPB-021). Every ident and value in the files here is a FIX key read from our own
gateway.

## Results

| Case | Session | Result |
|---|---|---|
| take: our engine empty | `5a253d91f26f`, complete | The edit was offered (`XFSEQ` 1) and the importer committed it 3.5 s after the link came up. The engine loaded it (`FPLSEQ` = `FPLLDSEQ` = 1), and `XFMSG` read `XP TAKEN 14`. Nothing was sent back to X-Plane. |
| missing: the importer's navaids pack without RZS | `1de0bff104bf`, complete | Refused by name: `XFACK` -1, then -2 for X-Plane's re-save, and `XFAMSG`/`XFMSG` `XP FIX RZS NOT IN 2612`. `FPLSEQ` stayed 0, so our plan was unchanged. |
| collide, night 1 | `4e50e58f9fb5`, **error** | The private gateway read IAS over RREF. While X-Plane placed the aircraft, that IAS read near 0, so the FPLX5a hold took it for the ground. The gateway pushed the glass plan (`sending gen 1`), and the push raced the driver's own load (`XP EXTRA RZS`, rolled back). The driver then found an empty plan and stopped. |
| collide, re-flown | `f6a695a9a753`, complete | IAS was written as 110 kt, the speed the profile flies (`xf6_glass.py --ias`), and RREF was not used. The glass plan KSBA GVO KSMX was held in the air (`XP HELD IN FLIGHT`). The driver's load was lost (`XP EDIT LOST, HELD IN FLIGHT`). Our plan was unchanged, and nothing was sent to X-Plane. |

![The FPL page after taking X-Plane's plan](take.png)
![The FPL page refusing X-Plane's plan by name](missing.png)
![The FPL page after a collision in the air](collide.png)

Left to right: take, missing, collide re-flown. Each is a 600x900 offscreen grab
of the FPL page at the change named above, 1:1.

## What these sessions do not show

- **"The glass plan on both" after a collision.** In the air, FPLX5a holds every
  push until the ground, and these sessions end airborne. X-Plane gets the glass
  plan once `IAS` falls below `IAS.Vgnd`. The fixture test
  `test_a_collision_in_flight_is_lost_and_the_glass_plan_held` covers that push.
- **Night 1's collide failure is a trap at the start of an air start.** A gateway
  that connects while X-Plane is still placing the aircraft sees about 0 kt and
  takes it for the ground. A real aircraft at boot is on the ground, so the hold
  is right there. In the sim, though, the push then races the driver's own load.
  That race is a sim-bench behaviour to register beside XPB-021, not a defect in
  FPLX6.

## To repeat

Copy `kit/` to the Beelink with `fgw/` and `pyefis/` beside it, holding the two
branches' `src` (`git archive HEAD src`). Submit `kit/profile_<case>.yaml` inline
(`makerplane/processes/sim_bench.md`). Then arm the bench follower:

```sh
setsid nohup python3 sim_follow.py --sid <id> --dir . \
    --on-start 'sh session.sh start <case>' --on-end 'sh session.sh stop' &
```

To rehearse without X-Plane, run `python3 fake_xp.py 25`, then
`XP=127.0.0.1 sh session.sh start <case>`.
