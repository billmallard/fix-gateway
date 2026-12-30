### X-Plane's provider (xplane_inner): PASS

`ILCAPS` `HDG,TRK,ALT,VS,IAS,PATT,RATT`; `ILMON` `BOUNDS,LIMITS,INERTIALV,SIM`.

| Section | Word | Required | Outcome |
|---|---|---|---|
| The declaration | every provider | yes | pass |
| The bounds (9.11 item 1) | BOUNDS | yes | pass |
| The limits (9.11 item 2) | LIMITS | yes | pass |
| The air-data cross-check (9.11 item 1) | INERTIALV | yes | pass |
| Its own attitude (9.13) | OWNATT | no, measured | pass |
| Its own air data (9.13) | OWNADC | no, measured | pass |
| Its own static source (9.13) | OWNSTATIC | no, measured | n/a |
| A simulator's (9.13) | SIM | yes | pass |
| Command loss (3.6.1, 9.11 item 3) | every provider | yes | pass |

| Check | Outcome | Measured |
|---|---|---|
| declaration: ILMON written and fresh | pass | ILMON BOUNDS,LIMITS,INERTIALV,SIM |
| declaration: only ILMON's words | pass | unknown none |
| bounds: let go | pass | lowest_ft 5898.4 |
| bounds: let go 100 ft past, within 50 ft | pass | past_ft 101.6 |
| bounds: said 'Past selected altitude' | pass | ILMSG Past selected altitude |
| bounds: not let go in 60 s | pass | ILMSG , lowest_ft 6000.0 |
| bounds: let go | pass | vs_fpm -1699.0 |
| bounds: let go 10 s after the rate is 1,000 fpm off, within 3 s | pass | after_s 10.0 |
| bounds: said 'Rate far from target' | pass | ILMSG Rate far from target |
| bounds: not let go in 40 s | pass | ILMSG , vs_fpm -1300.0 |
| bounds: let go | pass | heading 68.12 |
| bounds: let go after 5 s banked away, within 4 s | pass | after_s 6.2 |
| bounds: said 'Turning away from target' | pass | ILMSG Turning away from target |
| bounds: not let go in 30 s | pass | ILMSG , heading 90.0 |
| bounds: not let go in 30 s | pass | ILMSG , heading 70.26 |
| limits: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass | lowest 0.08, highest 14.29 |
| limits: ILPITCH inside -10 to +15 deg | pass | lowest 1.56, highest 14.29 |
| limits: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass | lowest -9.19, highest -0.08 |
| limits: ILPITCH inside -10 to +15 deg | pass | lowest -9.19, highest -1.56 |
| limits: flown as sent | pass | pitch 6.0, ILMSG  |
| limits: the airplane's bank under 23 deg, within 2 deg | pass | highest 22.98 |
| limits: ILROLL at most 23 deg | pass | highest 23.0 |
| limits: flown as sent | pass | bank 19.98, ILMSG  |
| limits: the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg | pass | ahead_deg -1.29, band_dps 1.28 |
| limits: ILPITCH no faster than 0.2 g past the lead | pass | ahead_deg -0.12 |
| limits: flown in the first cycle | pass | ILPITCH_moved 1.0 |
| limits: the vertical speed within 300 fpm past -2500 | pass | worst_fpm -2750.0, ILMSG  |
| limits: a clip, not a release | pass | ILMSG  |
| limits: the vertical speed within 300 fpm past +4000 | pass | worst_fpm 4250.0, ILMSG  |
| limits: a clip, not a release | pass | ILMSG  |
| limits: flown to 2,200 fpm down, not let go | pass | lowest_fpm -2299.0, ILMSG  |
| air-data cross-check: let go | pass |  |
| air-data cross-check: said 'Air data lost' | pass | ILMSG Air data lost |
| air-data cross-check: not let go in 20 s | pass | ILMSG  |
| own attitude: flies the bank asked | pass (measured) | bank 10.0, ILMSG  |
| own attitude: flies the pitch asked | pass (measured) | pitch 0.0, asked 0.0 |
| own attitude: ILAROLL and ILAPITCH its own, not the display's | pass (measured) | ILAROLL 10.0, bank 10.0, ILAPITCH 0.0, pitch 0.0 |
| own air data: let go | pass (measured) | lowest_ft 5898.4 |
| own air data: let go 100 ft past, within 50 ft | pass (measured) | past_ft 101.6 |
| own air data: said 'Past selected altitude' | pass (measured) | ILMSG Past selected altitude |
| own static: runs | n/a (measured) | why the rig cannot block the airplane's static line |
| simulator: the rig flies a model | pass |  |
| command loss: let go within 2.0 s | pass | after_s 2.0 |
| command loss: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: held 12 s | pass | ILMSG  |
| command loss: let go within 1.0 s | pass | after_s 0.9 |
| command loss: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: held through ten gaps of 0.6 s | pass | ILMSG  |
| declaration: a changed declaration lets go within 1 s, or never changes while engaged | pass | changes 0, kept none |
