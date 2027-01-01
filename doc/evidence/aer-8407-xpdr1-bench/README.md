# XPDR1 bench run: X-Plane 12 as the transponder (AER-8407)

The evidence is xplane-bench session `576e06e7e514`, flown 2026-12-19 10:30:44-10:33:13Z (148.5 s) in the SR22 on
V27, starting 3 nm before HENER at 7,000 ft. It ran the external-controller kind, so X-Plane's
autopilot was left off (see "Why an external-controller session" below). The session ended
`aborted`, "below 500 ft MSL (436)", about 72 s after the hold was released (phase `flying` at
10:32:00Z): with no autopilot the aircraft descended. Every case had finished by 10:32:52Z, 20 s
before that. It ran fix-gateway `d4862578`.

## Results (`run4-576e06e7e514/steps.jsonl`)

19 PASS, 0 FAIL. Each case writes `XPDRCMD` over netfix, as a panel would. It is judged first on
X-Plane's own datarefs, which the kit reads over RREF on its own socket outside the system under
test, and then on the private gateway's bus. Times run from the write to X-Plane showing the value,
and to the bus showing it with no old, bad or fail flag.

| Case | What | Sim | Bus |
|---|---|---|---|
| 0 | X-Plane answering; the bus reports its code (1200) and mode (ALT) | | |
| A | `CODE 4521`: the sim's code is 4521; `XPDRSPECIAL` 0 | 0.08 s | 0.08 s |
| B | `MODE STBY` | 0.08 s | 0.08 s |
| B2 | Reply lamp in STBY: X-Plane's `transponder_light` lit in 26 of 80 samples; `XPDRREPLY` stayed false in all 80 (XPB-031) | | |
| C | `MODE ON` | 0.12 s | 0.12 s |
| D | `MODE GND`: airborne, X-Plane stayed in ALT (3), never 5. The gateway logged "mode request 4 not taken, the sim holds 3" at 2 s and the bus shows ALT, the mode the box holds (XPB-032) | | |
| E | `MODE OFF` | 0.06 s | 0.12 s |
| F | `MODE ALT` | 0.10 s | 0.10 s |
| G | Reply lamp in ALT: X-Plane's light lit in 82 of 300 samples (15 s); `XPDRREPLY` in 81, never flagged | | |
| H | `IDENT`: X-Plane's `transponder_id` went on, so the command `sim/transponder/transponder_ident` is confirmed; `XPDRIDENT` followed | 0.08 s | 0.12 s |
| H2 | The IDENT period ended in the sim after 17.9 s, and on the bus | | |
| I | `VFR`: the sim's code is 1202, the kit's `vfr_code` (not 1200, so the configured code shows) | 0.16 s | 0.22 s |
| J | `CODE 7700`: the sim's code is 7700; `XPDRSPECIAL` 3 | 0.10 s | 0.10 s |
| K | `CODE 1280`: refused and logged; the sim's code stayed 7700 | | |
| L | `FLTID MPX1`: the sim's `flight_id` bytes read MPX1; `XPDRFLTID` MPX1 | 0.10 s | 0.10 s |
| M | `rel_xpndr` set to 6 in the sim: all five reported keys `fail` | 0.04 s | 0.10 s |
| M2 | `rel_xpndr` back to 0: all five good | 0.06 s | 0.10 s |
| R | The transponder put back as the session found it (1200, ALT, N550CR) | | |

The DoD asks for code (A, I, J), each mode (B-F), IDENT (H, H2) and the reply lamp (B2, G).

## How it was run

- A private gateway, built from a `git archive` of the branch, ran on the Beelink beside the
  bench's own: netfix on 3597, `udp_in` 49041 (`kit/`). It ran only netfix, compute
  (`xpdr_special` alone) and the `xplane` plugin with its `xpdr` adapter alone, `vfr_code: 1202`.
  - Its database has no flight plan keys. So the plugin's GPS steering adapter, which runs in
    every xplane plugin, stays off ("GPS steering off: the database has no GPSSRC, ..." in
    `gateway.log`) and never writes `override_gps` under the bench's own gateway.
  - It wrote nothing to X-Plane but the transponder's code, mode and `flight_id` datarefs and the
    IDENT command. The kit's own socket wrote `rel_xpndr` and put the transponder back.
  - The bench's own fixgw and pyEfis were not touched.
- `sim_follow.py` (maos-workspace `processes/paperclip/scripts/`) ran `kit/session.sh start`
  when the session started flying, and `stop` at its end. `kit/env-ext.sh`, copied in as
  `env.sh`, made `xpdr1.py` wait for the driver's phase `flying` on `/health`, then 5 s.
  The hold was released by hand (`POST /sessions/576e06e7e514/release`) once the gateway answered.
- Before the first session, the kit ran 18 of 18 against `kit/fake_xplane.py`, both locally and on
  the Beelink.

To regenerate: build the session directory with `kit/prep.sh` (its header says how), copy
`env-ext.sh` to `env.sh`, and arm `sim_follow.py --sid <id> --dir . --on-start "sh session.sh start"
--on-end "sh session.sh stop"`. Submit `kit/xpdr1-v27-ext.yaml` inline with
`"controller": {"kind": "external", "data_out": "10.110.10.241:49005", "hold_s": 300}`, and
release the hold once `xpdr1.py` reports X-Plane answering.

## Why an external-controller session

Three earlier sessions, on the normal profile `kit/xpdr1-v27.yaml`, ended `error` before any case
ran, with "autopilot did not couple: servos=1.0 hmode=1.0" in the driver's setup:

- `f1f502922de4` (05:01Z, `run1-f1f502922de4/`);
- `77f8e57940a1` (10:22Z, `run2-77f8e57940a1/`);
- AER-8333's `dacef36a9a72` at 05:00Z, which ran without this kit.

So the fault is in the driver, not the kit. In run 1 the kit was still in its 120 s settle when the
session ended, and it then ran its cases after the end hook, against an X-Plane that was shutting
down. Those 15 FAILs judge nothing. The kit now returns once `STOP` is set, and run 2 shows it
doing so ("the session ended before the cases; nothing was sent").

The transponder cases need no autopilot, so the external kind, with X-Plane's autopilot off,
answers the DoD. The cost is a short flight: the aircraft descends, unattended, to the driver's
500 ft floor.

## Session `e860bd54fc9b` (`run3-e860bd54fc9b/`): 17 PASS, 2 FAIL, and what changed

This was the first external session, on branch `12e87736`.

- **B2 failed.** In STBY, X-Plane's `transponder_light` kept blinking, 13 of 80 samples, and
  `XPDRREPLY` followed it (15 of 80). A transponder in OFF or STBY does not reply (IFH 2-3; AIM
  4-1-20). `XPDRREPLY` means it is replying. So `d4862578` gates the light on a replying mode, and
  run 4 shows the bus dark in STBY while the sim's light blinked (XPB-031).
- **D failed** on the kit's verdict, not the adapter. Airborne, X-Plane never took GND. The adapter
  held ALT for 2 s, logged "not taken" and showed ALT, which is the contract (spec 4.3: the bus
  reports the mode the box chose). The kit now judges that (XPB-032).

## Not covered

- **GND taken.** Profiles start airborne, so GND held on the ground is not shown. The unit tests
  cover the mapping (5 to 4).
- **TEST and the TA modes.** These are mapped in the unit tests only.
- **A stale feed** (X-Plane going silent mid-case). This is unit-tested.
- **`XPDRALT` and `XPDRADSB`.** X-Plane has neither; they have no writer.
- **The glass and the Tessera page** are XPDR2 and XPDR3.

## Files

- `kit/` holds what ran: `prep.sh`, `session.sh`, `xpdr1.py`, the profiles, `env-ext.sh`, the
  config overrides and `fake_xplane.py`.
- `run4-576e06e7e514/` is the evidence run:
  - `steps.jsonl` has every verdict, with the sim and bus state at that moment;
  - `truth.jsonl` has every change in X-Plane's transponder datarefs;
  - `bus.jsonl.gz` has the gateway's keys (value and `aobfs` flags);
  - `gateway.log` and `events.log` are the gateway's and the follower's logs.
- `run1-*` to `run3-*` are the earlier sessions, as above.
