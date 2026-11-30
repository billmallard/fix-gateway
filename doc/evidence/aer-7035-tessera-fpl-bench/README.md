# TESS7 (AER-7035): the flight plan page on the real panel, against X-Plane

The issue's second done-when: a sim-bench leg flown with a direct-to and an
approach activation commanded from the panel. The panel is the Tessera board
on the Beelink (GUITION JC1060P470C, Tessera firmware 1.2.12, `/dev/tessera`).

## How it runs

- `profile.yaml`: what X-Plane flies (xplane-bench, inline). KSMX RNAV 30 via
  GVO from 8 nm before GVO at 6,000 ft (the start AER-5658 flew), ending after
  CIMSO.
- `gateway.py`: one process on the Beelink, from this branch's tree. The
  database, the xplane plugin reading X-Plane read-only over RREF (LAT, LONG,
  GS, TRACK, MAGVAR, ALT; no `send:`, no dataref writes, no autopilot), the
  flight plan engine, and the Tessera plugin on the panel with the flight
  plan page as its only page. The bench's own fixgw is stopped for the session
  (`session.sh`), because the panel's port takes one host, and started again
  after.
- Stand-ins, stated: the gateway writes `GPS_FIX_TYPE` 3 and
  `GPS_ACCURACY_HORIZ` 30 ft once a second while X-Plane's position is live,
  as the synthetic tier does, since X-Plane gives no fix type. The engine's
  route (`engine_route.yaml`: KSBA, then the RNAV 30 via GVO, CIFP 2611) is
  committed the way the pyEfis editor commits it (`sim/fplroute.py`).
- The presses are the firmware's own `AD_PRESS <id>`, written to the panel's
  port from a second fd. That queues the same `record_event` as a touch
  (AER-6622). The knob is two `ENC3` writes, as the Knobster makes them.
- Steps: APR (key 15) before GVO; once the engine sequences GVO, the knob to
  ELZUS and DIRECT (key 13); once it sequences ELZUS, SUSP then RESUME (key 16).
- `session.sh`: the `sim_follow.py` hooks. `start` waits for the session before
  this one to finish its teardown, takes the bench lock, stops the bench fixgw
  and checks it stayed stopped. `stop` starts it and pyEfis again.

## Rehearsal, 2026-11-30 23:03 UTC (no X-Plane)

`sh session.sh rehearse` runs the same gateway with a fixed position 4.4 nm
south-east of GVO and no waits for sequencing. `rehearsal-2026-11-30.log`:
APR sent `1 DTO 2` (ack 1, FPLSTATE 2, TO GVO); the knob moved the highlight
to ELZUS and DIRECT sent `2 DTO 4` (ack 2, TO ELZUS); SUSP `3 SUSP` (state 3,
the key relabelled RESUME) and RESUME `4 RESUME` (state 2). Each line also
shows what the panel accepted on the status key: `DONE` with the command
under it. Panel: 8 pushes, 8 accepted, no resends, no alerts. The bench came
back with fixgw and pyEfis active (`rehearsal-2026-11-30-session.log`).

## The flight

Session `4f889f414e95`, queued 2026-11-30 for the 23:00-06:00 Central window.
Results follow here.
