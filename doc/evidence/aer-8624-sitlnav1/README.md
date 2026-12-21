# SITLNAV1 evidence (AER-8624, fix-gateway#595)

The guidance computer in NAV (`doc/plugins/guidance.md`, "NAV") flies the flight
plan engine's route with ArduPlane SITL as its inner loop. The engine, the
compute selects and the guidance computer are this tree's, in one private gateway.
ArduPlane never holds a mission or a waypoint: it is sent a course over ground
(`TRK <deg> <bank>` on `ILCMD`) at 2 Hz, and nothing else.

## The kit

| File | What it is |
|---|---|
| `session.py` | SITLAP1's session (`doc/evidence/aer-8434-sitlap1/session.py`) with the navigator added to the private gateway: the flightplan plugin and compute's three `GPSSRC` selects, as the shipped configs have them; the EFIS's `LAT`, `LONG` and `GS` beside its attitude. The pilot's side writes only what the glass and the panel write over netfix: `APCMD` and the targets as the Tessera AUTOPILOT page does; the plan as the pyEfis editor commits it (every slot and segment key, then `FPLSEQ` last); the direct-to as an `FPLCMD` "<seq> DTO <slot>" line. With `--tessera DEV`, NAV is pressed on the panel itself (below) |
| `strips.py` | The map (every committed plan, the ground track by FMA lateral mode, X-Plane's own track when there is a `truth.jsonl`) and the strips (cross-track with each turn's peak; track against the desired track and the course sent; bank against the FD bars) |
| `orchestrate.sh`, `profile.yaml` | The X-Plane session from the container, SITLAP1's: external controller, AFC8b's air start; the bench gateway stopped for the session so the panel talks to the private gateway, and started again at the end |
| `fake_xplane.py` | SITLAP1's stand-in X-Plane, for a dry run on the Beelink |

The sequence: AP, ALT. A plan laid out from where the airplane is: A behind and B
ahead on a line `--offset-nm` right of its track, then 90 deg right to C, 60 deg
left to D, 90 deg right to E. HDG 30 deg toward the leg; NAV arms, then captures.
The turn at B. On B to C, a waypoint X is committed between C and D, 60 deg right
of the course into C, so the turn at C becomes 60 deg right instead of 60 deg left.
After the turn at C, a direct-to E. Past E, NAV has no guidance left and drops to
ROL. DISC.

## `sitl-reh2/`: SITL's own plane model, HDG's bank rule (2026-12-21)

ArduPlane 4.7.2 official SITL (`arduplane`, sha256 `6867c162...`, FGCCI's pin), its
own `plane` model, stock `plane.parm` plus SITLAP1's `sitlap1.parm` (pitch-only),
the pilot's lever at 75%, 2 nm legs, 0.5 nm offset. About 56 kt, so NAV's bank
limit is standard rate, 8.4 deg.

```sh
PYTHONPATH=<pymavlink 2.4.42> python3 doc/evidence/aer-8624-sitlnav1/session.py . reh2 \
  --binary arduplane --params plane.parm,doc/evidence/aer-8434-sitlap1/sitlap1.parm \
  --model plane --throttle 75 --leg-nm 2 --offset-nm 0.5 --go-file reh2/GO   # GO touched first
python3 doc/evidence/aer-8624-sitlnav1/strips.py reh2 reh2/sitlnav1 "<title>"
```

Every step passed (`summary.json`):

| Step | Result |
|---|---|
| APCAPS | `AP,LVL,HDG,NAV,VS,ALT,DISC` |
| NAV pressed in HDG, 0.50 nm left of the leg | armed: `APLAT` HDG, `APLATARM` GPS |
| capture | at 0.33 nm (the reach at 60 kt, the gain's floor), closing; then -0.34 to -0.009 nm in 65 s, no overshoot |
| turn at B, 90 deg right | peak cross-track 0.263 nm, `GPS` throughout |
| X committed between C and D on B to C | the active leg kept (`FPLACTLEG` 3), `GPS` throughout |
| turn at C, now 60 deg right to X | flown to X: peak 0.251 nm |
| direct-to E, from C to X | flown at once, `GPS` throughout; peak 0.49 nm in the 92 deg turn onto the new line, which starts at the airplane |
| past E | "NAV lost: past the last waypoint", ROL, wings level (0.1 deg) on the track |
| DISC | `PILOT` |

**The turns are wide at this speed, and that is a finding, not noise.** The engine
sizes every fly-by arc at its own 15 deg bank (`turn_bank_deg`); NAV, on HDG's rule,
may bank only to standard rate, 8.4 deg at 56 kt. Below about 98 KTAS the autopilot
is not allowed the bank the engine's arc needs, so it swings wide of the arc the
needle reads from. The X-Plane SR22 at 130 KTAS is allowed 19.7 deg and is not
affected. `nav_bank_floor_deg` (off by default) lets NAV bank to the arc's 15 deg
there; `sitl-reh3/` is the same run with it on.

## `sitl-reh3/`: the same run, `nav_bank_floor_deg: 15` (2026-12-21)

As `sitl-reh2/`, with `--nav-bank-floor 15 --instance 24`: NAV may bank to 15 deg,
the engine's arc bank. Every step passed.

| | `sitl-reh2/` (8.4 deg, HDG's rule) | `sitl-reh3/` (floor 15 deg) |
|---|---|---|
| capture, 60 s after | -0.009 nm | -0.012 nm |
| turn at B, 90 deg right | 0.263 nm | 0.072 nm |
| turn at C, 60 deg right after the edit | 0.251 nm | 0.041 nm |
| direct-to E, the 92 deg turn onto the new line | 0.49 nm | 0.23 nm |

## The X-Plane session

Not flown yet: the sim window is 05:00 to 12:00 UTC. `orchestrate.sh` is the run, with
NAV pressed on the Tessera (`--tessera /dev/tessera`): the private gateway runs its own
tessera plugin on the AUTOPILOT page, and `session.py` writes the firmware's
`AD_PRESS 13` (the NAV tile) to the panel, the queue a finger's tap goes into, so the
APCMD line comes from the panel through the plugin. The bench gateway holds the panel,
so `orchestrate.sh` stops it for the session and starts it again on exit.

## `beelink-dry2/`: the X-Plane kit dry-run on the Beelink, with the panel (2026-12-21)

`dry.sh`, under the bench lock: the bench gateway stopped, the stand-in X-Plane
(`fake_xplane.py`, which does not respond to the controls), AFC8b's patched SITL
and this tree's private gateway with the panel on its tessera plugin. It proves the
hand-shake, the plan and the panel press, not flight:

- the plan laid out 1.0 nm right of the airplane, `XTRACK` -1.00 nm after `ACT 2`;
- `AD_PRESS 13` on `/dev/tessera` came back as `APCMD` "4 NAV" from the tessera
  plugin (`session.out`, "PANEL"), and NAV armed (`APLAT` HDG, `APLATARM` GPS);
- the bench gateway started again on exit (`dry.txt`, "fixgw: active").

The first dry run is not kept: another agent's stand-in X-Plane still held UDP
49000, so the private gateway read that process's values (`LAT` 90). `dry.sh` now
refuses to start while 49000 is taken, and `orchestrate.sh` cancels before release
while another SITL holds 49005.
