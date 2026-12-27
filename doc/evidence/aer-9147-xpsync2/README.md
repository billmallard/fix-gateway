# XPSYNC2 bench evidence (fix-gateway#776)

The bench's `attitude` position (the guidance computer flying X-Plane's own
servos through the flight director override, ATTX1) kept the xplane autopilot
adapter off. So the panel's courses, heading bug, altitude, VS and speed
selections and altimeter setting never reached X-Plane's dials. This was
Bill's 2026-12-25 report (NAV1 at 241 in X-Plane, 088 on the glass), which
XPSYNC1 fixed for `ours`. This branch has `attitude` write
`enabled: true`, `commands: false`, as `ours` does.

`ours` keeps X-Plane's servos off. `attitude` has them on. So, before the
change could be trusted, one question had to be answered: with X-Plane's dials
now following the panel, can X-Plane's own autopilot modes fly the airplane
toward those dials while the override is set? XPB-034 had shown the pitch
override holding in ALT, VS and pitch sync, but not the heading mode with its
dial moved.

## The flight (s3, session `8acb21eb8d42`, 2026-12-27 15:58-16:01Z)

X-Plane 12, SR22, ATTX1's air start (6 nm before RZS at 8,000 ft). The
gateway is this tree as a private gateway on the Beelink. It runs in
`attitude` as this branch writes it: xplane, guidance and xplane_inner on, and
the adapter on targets only. Truth is the script's own RREF socket at 20 Hz.

| Step | What was done | Result |
|---|---|---|
| Hold (paused) | NAV1CRS 088, NAV2CRS 094, HEADBUG 114 (Bill's table), ALTSEL 9000, VSSEL 500, IASSEL 130, BARO 29.92 written on the bus | PASS: all seven on X-Plane's dials in 1.6 s, and held on the bus |
| In flight | HEADBUG checked again (the knob may not step while paused) | PASS: 114 / 114.0 |
| LVL, then ALT | the guidance computer's autopilot engaged through xplane_inner | servos on, override on, ALT at 7,780 ft |
| `level` | X-Plane's own HDG and VS pressed by CMND (`heading_mode` 0 to 1, `altitude_mode` 3 to 4). Then the panel's HEADBUG 90 deg right of the nose, VSSEL +1500 and ALTSEL +1,500 ft. The guidance computer stays in LVL and ALT, which use none of them | PASS: the dials took all three in 0.2 s. Over 40 s: most bank 0.2 deg, heading within 0.2 deg, altitude +0.7 / -0.0 ft, VS 0 to -21 fpm |
| `turn` | The guidance computer's HDG to 60 deg right. Once the bank passed 10 deg, ALTSEL went 1,500 ft down and VSSEL to -1500, with X-Plane still in VS mode | PASS: on the bug, most bank 17.2 deg, altitude within -1.5 / +0.9 ft through the turn and 10 s after |
| DISC | | override cleared and X-Plane's servos off in 0.3 s |
| End | the seven settings compared | PASS: every dial equal to the panel's value |

So X-Plane's dials match the panel's in `attitude`, and moving them does not
change the airplane's path. A heading-bug or altitude-dial move changes the path
only through the guidance computer's own modes, as on the panel.

## The two earlier sessions

- **s1** (`ed4284a067a4`): the X-Plane machine's hardware throttle was at idle
  (0.07). The SR22 slowed in ALT and the session's low-airspeed guard (78 KIAS)
  stopped it before the `level` step. The kit now holds the throttle at
  ATTX1's 0.586 under `override_throttles`, as AER-8909's kit does, and hands
  it back at the end. The hold table passed here too.
- **s2** (`71371905efa0`): another run restarted
  the bench's own fixgw at 15:54:32. Its standing xplane_inner writes the
  override to 0 at start, and that cleared this gateway's override. The
  in-sim watchdog then turned X-Plane's servos off, and the guidance computer
  disengaged ("Inner loop engaged without the guidance computer"). The script
  went on to the `level` step with nobody flying, and the airplane rolled off
  to the bench's 60 deg guard. Nothing in s2 bears on the question. The kit
  now judges a step only while the autopilot is engaged with servos and
  override on. s3 ran with the bench lock held for the flight.

The hazard s2 found (a bench gateway restart drops a private gateway's
coupled flight) is the bench's, not the change's. With the change, the bench
gateway is itself the one flying in `attitude`.

## What was not tested

X-Plane's NAV, APR and FLCH modes under the override; IASSEL in flight (the
SR22 has no autothrottle, and the speed dial is panel-only by Bill's ruling);
a BARO change in flight (it moves the indicated altitude ALT holds, as on a
real airplane); the Beelink's own gateway in `attitude` with the Tessera and
pyEfis writing the settings. That comes once this merges and
`sitlbench.py install` runs on the Beelink.

## Files

- `xpsync2_flight.py`, `gateway.sh`, `orchestrate.sh`, `push.sh`: the kit.
  The truth reader and the bus steps are `../attx1/`.
- `s1/`, `s2/`, `s3/`: `steps.jsonl` (each judged step), `flight.log`,
  `gateway.log`, `orch.log`, `truth.jsonl.gz` (20 Hz), `fix.jsonl.gz` (the bus,
  5 Hz), the session record and timeline.

## Regenerate

```sh
# from the agent container, with the bench free (hold /tmp/pyefis-bench.lock
# on the Beelink for the flight)
KEY=<beelink key> sh push.sh
KEY=<beelink key> sh orchestrate.sh s4
```
