# ATTKEYS1: the attitude command on ILPCMD and ILRCMD, flown on X-Plane

Backlog item ATTKEYS1. The guidance computer's pitch and bank go to the inner loop on two float keys,
`ILPCMD` and `ILRCMD` (Bill's ruling D10), not on ATTX1's `ATT` line on `ILCMD`. X-Plane's inner loop
(`xplane_inner`) takes the pair on the `ILRCMD` write, and the age and the release are computed once in
`fixgw.inner_loop.InnerLoop`. This flight repeats ATTX1's script, unchanged, through those keys.

## Setup

ATTLAW1's kit (`../attlaw1/`), with three changes: the bus log adds `ILPCMD` and `ILRCMD`; the bench lock
is held on the Beelink for the flight, so no bench deploy restarts the bench's fixgw mid-flight
(XPSYNC2's s2); and a throttle hold is available with `--hold-throttle` (XPSYNC2's s1), off by default.

X-Plane 12, Cirrus SR22, ATTX1's `profile.yaml` (the air start 6 nm before RZS at 8,000 ft). Each flight
was one xplane-bench external-controller session with the autopilot epic's any-time pass, on
2026-12-27 in daytime. `gateway.sh` runs this tree as a private gateway on the Beelink beside the
bench's own fixgw (`xplane`, `guidance`, `xplane_inner`, `compute`; netfix on 127.0.0.1:3491, the
`xplane` plugin on UDP 49032 at 30 Hz). `attkeys1_flight.py` flies `attx1_flight.Flight`'s steps with
`attprobe.Sim` as truth (20 Hz); the bus is logged at 5 Hz.

| Run | Session | Tree | Throttle | Result |
|---|---|---|---|---|
| `k1/` | `aa6ce9df67dd`, 16:17Z | `c0026c8c` | held at 0.586 by the kit, mixture full rich | `FINISHED`, no `APMSG`, no `ILMSG`. About 30 kt slower than ATTX1 throughout (IAS 121-131 in the -500 step against 151-161), so its rates are not compared |
| `k2/` | `d107d628db25`, 16:28Z | `d129075d` | the hardware axis, as ATTX1 and ATTLAW1 flew | `FINISHED`, no `APMSG`, no `ILMSG`. IAS 4 to 10 kt above ATTX1's at each step's end (most within 5; 10 after `LVL`) |

The same code flew both: k2's tree differs from k1's only in this kit.

## Results: k2 against ATTX1, and against the law on `dev`

`table_k2_vs_attx1.md` and `table_k2_vs_attlaw1.md` (from `compare.py`). ATTLAW1's f3 is the law now on
`dev`, flown through the `ATT` line on 2026-12-26.

| Step | ATTX1 | ATTLAW1 f3 (`dev`'s law, `ATT` line) | ATTKEYS1 k2 (this branch, the keys) |
|---|---|---|---|
| `LVL` from about -2,000 fpm (truth) | peak +1,114 fpm, then -546; 146 ft lost | from -2,042: peak +14, then -20; 188 ft lost | from -1,886: peak +61, then +14; 167 ft lost |
| `VS` -500, 15 s on | bus -488, 2.4%; truth -514 | bus -496, 0.8%; truth -523 | bus -497 (-499 to -494), 0.6%; truth -524 |
| `VS` +500, 15 s on | bus +487, -2.6%; truth +442 | bus +491, -1.8%; truth +444 | bus +492 (+490 to +494), -1.6%; truth +442 |
| `VS` -1,000, 15 s on | bus -991, 0.9%; truth -1,045 | bus -1,000, 0.0%; truth -1,056 | bus -1,000 (-1,005 to -996), 0.0%; truth -1,060 |
| capture, -500 and +500 | began 95 ft out; `ALT` 10.4 and 10.6 s later; 0 ft over | began 49 ft out; 7.1 and 7.4 s; 5 ft over | began 48 and 49 ft out; 7.2 s both; 5 ft over |
| `HDG` +60 and -90, limit 25 | 26.7 and 26.8 deg most; on the bug in 33.4 and 50.6 s | 24.5 deg both; 34.2 and 53.2 s | 24.5 deg both; 34.9 and 55.0 s |
| `ALT` pressed level | 18 ft low | 3 ft low | 1 ft low, 1 ft high |
| `ALT` pressed at -1,000 fpm | 38 ft low | 38 ft low | 40 ft low, 1 ft high |

**Against ATTX1**, every rate, capture, bank-limit and level-`ALT` row is as good or better. Three rows
are worse: `LVL` loses 21 ft more, the two turns reach the bug 1.5 and 4.4 s later, and `ALT` pressed at
-1,000 fpm sinks 2 ft more. ATTLAW1's f3 shows the first two the same way, from ATTLAW1's law (the arrest
at 0.25 g, and the bank commanded at 25 / 1.1 so the bank flown stays inside the limit); its README says
so. They are the law on `dev`, not the keys.

**Against f3**, the same law on the `ATT` line, k2 is within 0.2% on a rate, 0.3 s on a capture, 2 ft on
an altitude and 3.4% on a time to the bug on every row but the `LVL` recovery: peak +61 fpm against +14, and
21 ft less height lost, from a start 156 fpm shallower. One flight each cannot separate that from the
start. The keys added no lag that the logs can see: `ILPITCH`, the command as X-Plane's inner loop flew
it, was within 0.72 deg of `ILPCMD` at every 5 Hz sample (a cycle's change), neither key was ever flagged
old on the bus while engaged, and the gateway logged no withheld command ("no attitude command") and no
"Commands old".

## What was not tested

A command loss in flight on X-Plane (the stand-in and `xplane_inner` tests stop one key, both keys, and
age an input past 0.2 s), a level change in flight, the per-key simulator waiver against a second
attitude source, NAV, the speed protection's bounds, a hardware yoke, another aircraft, the Beelink's
own gateway with the Tessera. ArduPlane stays at the target level until ATTAP1.

## Files

- `orchestrate.sh`, `push.sh`, `gateway.sh`, `attkeys1_flight.py`: the kit (see their headers).
- `compare.py`: the tables (ATTLAW1's, with the column names as arguments).
- `k1/`, `k2/`: `truth.jsonl.gz` (20 Hz, tagged with the step), `fix.jsonl.gz` (the bus, with `ILPCMD` and
  `ILRCMD`), `steps.jsonl`, `flight.log`, `gateway.log`, `orch.log`, the session record and timeline.

## Regenerate

```sh
cd doc/evidence/attkeys1
python3 compare.py ../attx1/flight k2 "ATTX1" "ATTKEYS1, k2 (this branch)" > table_k2_vs_attx1.md
python3 compare.py ../attlaw1/f3 k2 "ATTLAW1 f3 (dev's law, on ATT)" "ATTKEYS1, k2 (this branch)" > table_k2_vs_attlaw1.md
# a flight, from the agent container, with the bench free:
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh k3
```
