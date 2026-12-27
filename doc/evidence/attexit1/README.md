# ATTEXIT1: Bill's 2026-12-25 flight flown again on the attitude path

Backlog item ATTEXIT1 (fix-gateway#784). Bill ruled that a replay of his 2026-12-25 bench flight is the exit
test for the attitude seam. This directory holds the agent flights. Bill's own flight from the Tessera is
still to come.

![e4: the ground track against the plan, and altitude, vertical speed, cross-track and bank against time](https://raw.githubusercontent.com/billmallard/fix-gateway/ce3acee7f3a62f32fb3b709810c8490c441eaa6c/doc/evidence/attexit1/e4/plot.png)

*e4, 2026-12-27: the ground track against the plan (left). Altitude, vertical speed, cross-track and bank
over time (right). Dashed lines are the panel's selections.*

## Result

e4 passes every check in the done-when but one. The journal has one `HDG mistrack: no bank toward the target`,
on the 10 deg heading change before the NAV intercept. That alert is a false one: the airplane was banked
9.5 deg toward the bug, which is the HDG law's own bank for a 10 deg error. The turn row of the mistrack table
(`doc/flight_guidance.md` 7.2) asks for half the bank limit, and the law never commands that much for a
change this small. Bill's 2026-12-25 journal has the same message twice, at 20:18:18 and 20:26:43. The fix is
drafted as its own item, HDGMON1 (`needs-Bill`: it changes a safety cue's threshold). This item stays open
until one flight passes every check.

| Check (done-when) | e4 | Numbers |
|---|---|---|
| NAV captures and holds every leg, the fly-by turn included; no `NAV lost` before the plan ends | PASS | Captured 130 s after the press, 0.73 nm out. From a minute after the capture, worst cross-track per leg: JOBOT-ALDOH 0.017 nm, ALDOH-UVAXE 0.005 nm, UVAXE-TEMKY 0.021 nm (through the fly-by, at 19.7 deg of bank), TEMKY-RW10 0.006 nm. NAV never left |
| VS -1,000 held within 10 percent once settled | PASS | Bus -998 fpm (-1,000 to -993). X-Plane's indicated altitude fell at 998 fpm |
| VS -500 held within 10 percent once settled | PASS | Bus -498 fpm (-500 to -493). X-Plane's indicated altitude fell at 499 fpm |
| Each ALT capture overshoots by 50 ft or less | PASS | 10.3 ft from -1,000, 5.4 ft from -500 |
| The descent after at least 60 s level starts and holds | PASS | 70 s at 4,799 to 4,800 ft, then the VS -500 above |
| The panel's NAV course, heading bug, selected altitude and baro match X-Plane's throughout | PASS | Once a second for 18 min (1,091 samples each): `NAV1CRS`, `BARO`, `ALTSEL` and the engine's course `FPLCRS` (on X-Plane's GPS course) never out. `HEADBUG` was out 3 times, each within 3 s of a new bug |
| No mistrack, miscompare or disconnect the script did not ask for | **FAIL** | `HDG mistrack: no bank toward the target`, 22:23:55Z. HDGMON1 above |
| LVL once, and both disconnects | PASS | LVL from -1,673 fpm, level in 8.2 s. The AP key let go in 0.2 s, DISC in 0.3 s |

`e4/checks.md` and `e4/summary.json` hold the same results, written by `analyze.py`.

## Against 2026-12-25 and ATTX1

| | 2026-12-25, Bill (the bench's `ours` position: ArduPlane SITL, targets at the seam) | ATTX1, 2026-12-26 (a private gateway, the `ATT` line, no NAV) | ATTEXIT1 e4 (the Beelink's gateway in `attitude`, `ILPCMD`/`ILRCMD`) |
|---|---|---|---|
| NAV | Captured and flew the fly-by. Later `NAV lost: no active leg: ROL` (20:42:54) and `NAV lost: SUSP: ROL` (21:15:19) | not flown | Captured, held every leg within 0.021 nm, no `NAV lost` |
| VS -1,000 | `VS mistrack: -15 fpm, not -1000` and `-1 fpm, not -1000`; -120 to -900 fpm in waves | -1,040 to -1,054 fpm (X-Plane), -991 on the bus, ALT far below | -998 on the bus (-1,000 to -993), while NAV flew; captured 10 ft over |
| VS -500 | `VS mistrack: +68 fpm, not -500` | -507 to -527 fpm (X-Plane), -488 on the bus; captured 0 ft over | -498 on the bus (-500 to -493), while NAV flew; captured 5 ft over |
| Heading | `HDG mistrack: no bank toward the target` (twice), `HDG mistrack: 13 deg off` | +60 and -90 turns, on the bug in 33 and 51 s | 10 deg turn on the bug in 12 s; the same false `no bank toward the target` |
| LVL | `LVL mistrack: pitch command 15 deg from the FD law's` | from -1,900 fpm: +1,100 overshoot, 146 ft lost | from -1,673 fpm: level in 8.2 s |
| Disconnects | Two `Inner loop lost`, one `Commands stopped` (a gateway restart under the flight) | AP key and DISC | AP key and DISC; none unasked |
| Panel settings in X-Plane | NAV1 course 241 in X-Plane against 088 on the panel (XPSYNC1) | not checked | all five matched for the whole flight |

The 2026-12-25 column is the gateway's journal for that flight (`journal_2026-12-25.txt`) and the workspace
log. ATTX1's numbers are from `../attx1/README.md` and ATTKEYS1's table (`../attkeys1/README.md`).

## The plan

The 2026-12-25 route is not recoverable. The bench gateway's journal names no plan, and its flight recorder
holds nothing after 2026-10-29. So, as the brief allows, this is a plan of more than three legs that ends with
the approach Bill flew: **JOBOT - ALDOH** (en route, 19.5 nm), then the **KSVH RNAV (GPS) RWY 10** from the
ALDOH transition, **ALDOH - UVAXE - TEMKY - RW10**, with its missed approach. UVAXE is the fly-by turn (050 to
097 true). The approach slots are the bench engine's own, from its KSVH state file of 2026-12-19
(`ksvh_r10_aldoh_2612.json`). The bench's 2613 procedures pack codes the same legs at the same fixes.
`plan.py` writes the state file and can walk it through the engine offline (`--check`).

The flight ends 2 nm before RW10, the missed approach point, where the engine suspends. The glidepath is out
of scope (CAP-503). The airplane stays at the last selected altitude, above the approach's altitudes.

## Setup

- **The Beelink's own gateway flies**, not a private one. The branch is staged with bench-deploy
  (`aer-9185/attexit1`: `dev` at 0f49308c plus this kit; the bench was at 513101af before). So the XPSYNC2 panel
  sync, pyEfis and the Tessera are all as Bill flies them.
- `bench_hold.sh` takes the bench lock for the whole flight. It puts the plan into the bench engine (stop
  fixgw, swap `flightplan_state.json`, start fixgw), and after the flight it puts the bench's own plan back
  the same way (`fpl.before.json`).
- The session is an xplane-bench external-controller session under the autopilot epic's any-time pass:
  X-Plane 12, SR22, an air start 6 nm before JOBOT at 6,000 ft on the GLAXI-JOBOT course (`profile.yaml`),
  about 4.4 nm left of the first leg. X-Plane's data goes to the bench gateway's `udp_in` (49001). The session
  is listed in `~/sitlbench/flythrough`, so the standing service stays in `attitude`.
- `attexit1_flight.py` commands the flight only as the panel does: `APCMD`, `ALTSEL`, `VSSEL` and `HEADBUG`
  over netfix. Its own RREF socket at 20 Hz is the truth (`truth.jsonl.gz`), with X-Plane's dials, GPS course
  and position added. The bus is logged at 5 Hz (`fix.jsonl.gz`). A thread compares the panel's settings with
  X-Plane's dials once a second (`sync.jsonl.gz`).
- **The throttle.** The X-Plane machine's hardware axis sat at full (1.0) all day. In e3, at full power, the
  -1,000 descent ran into the speed protection ("Max speed: holding 195 kt"), which traded rate for speed as it
  should (bus -1,003 to -681). A lever at a stop is no pilot's setting, so from e4 the script holds ATTX1's
  0.586 under `override_throttles` when the axis reads under 0.3 or over 0.8. The mixture is left alone, and
  the throttle is handed back at the end. IAS was 140 kt.

## The runs

| Run | Session | Result |
|---|---|---|
| `e1/` | `84faeb0907f4`, 21:55Z | Stopped by hand after NAV captured. The script waited for `APLAT` `NAV`, and the guidance computer annunciates NAV on the GPS source as `GPS`. It also showed the false `HDG mistrack` |
| `e2/` | `413cae0eb280`, 22:01Z | Flew nothing of the guidance computer's. e1's teardown took the session out of `flythrough` while it was still ending, so the standing service switched to `xplane` (X-Plane's own autopilot) and was still in its return delay when e2 started. LVL engaged X-Plane's own ROL/PIT. The orchestrator now waits for `attitude`, and the script refuses to start without an attitude-level inner loop (`ILCAPS` `PATT`) |
| `e3/` | `77309911ef75`, 22:05Z | The whole flight. Failed the VS -1,000 rate (the full throttle, above) and the false `HDG mistrack`. The VS -500 window opened while the bus was still settling (it lags the truth by about a second); the window now opens on the bus's own 90 percent |
| `e4/` | `b9bfd2f26808`, 22:22Z | The whole flight, all checks but the false `HDG mistrack` |

## Other things seen

- **`HEADBUG` second writer.** At each session start the `xplane` plugin copied X-Plane's air-start heading dial
  (155) into `HEADBUG`, and the journal logged "HEADBUG has a second writer: netfix now writes it, xplane
  already did" when the script set its bug. That is XPSYNC1's two-way sync (heading bug, altitude, course and
  baro follow either side; VS and speed are panel-only). Bill would see X-Plane's dial value on the glass after
  a sim restart.
- **The VS truth.** X-Plane's `local_vy` read 80 to 160 fpm steeper than the indicated altitude's rate (e4:
  -613 against -499 at VS -500). The indicated altitude fell at the bus rate. The difference is a geometric
  rate in a non-standard atmosphere, not the law.
- `Speed protection: AOA cross-check off: no AOA.0g and Stall of this airplane's` at each engage: the bench's
  profile has no AOA calibration. It is not a mistrack or a miscompare.

## What was not tested

Bill's flight from the Tessera (the done-when's last line, `FIELD.md` ATTEXIT1F). The glidepath, wind,
turbulence and IAS (out of scope). A NAV capture from a large intercept angle (e4 intercepted at 45 deg). The
throttle at Bill's own setting: the hardware axis was at a stop, so a cruise setting was held.

## Files

- `plan.py`, `ksvh_r10_aldoh_2612.json`: the plan. `profile.yaml`: the air start.
- `attexit1_flight.py`, `orchestrate.sh`, `bench_hold.sh`, `push.sh`: the kit (see their headers). The
  truth reader and the bus steps are `../attx1/`.
- `analyze.py`: the checks, `checks.md`, `summary.json` and `plot.png` for a run.
- `e1/` to `e4/`: `steps.jsonl` (each judged step), `flight.log`, `orch.log`, `bench_hold.log`,
  `journal.txt.gz` (the bench gateway's journal for the run), `truth.jsonl.gz`, `fix.jsonl.gz`,
  `sync.jsonl.gz`, the session record and timeline.
- `journal_2026-12-25.txt`: the alerts from Bill's 2026-12-25 flight.

## Regenerate

```sh
cd doc/evidence/attexit1
python3 analyze.py e4                          # checks.md, summary.json, plot.png
python3 plan.py --check ../../../src           # the plan through the engine, offline
# a flight, from the agent container, with this branch staged on the Beelink:
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh e5
```
