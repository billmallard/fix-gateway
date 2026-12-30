### The box (ilbox), behind its netfix parent: PASS

`ILCAPS` `HDG,TRK,ALT,VS,IAS,PATT,RATT`; `ILMON` `SIM`.

| Section | Word | Required | Outcome |
|---|---|---|---|
| The declaration | every provider | yes | pass |
| The bounds (9.11 item 1) | BOUNDS | no, measured | fail |
| The limits (9.11 item 2) | LIMITS | no, measured | fail |
| The air-data cross-check (9.11 item 1) | INERTIALV | no, measured | pass |
| Its own attitude (9.13) | OWNATT | no, measured | pass |
| Its own air data (9.13) | OWNADC | no, measured | fail |
| Its own static source (9.13) | OWNSTATIC | no, measured | n/a |
| A simulator's (9.13) | SIM | yes | pass |
| Command loss (3.6.1, 9.11 item 3) | every provider | yes | pass |

| Check | Outcome | Measured |
|---|---|---|
| declaration: ILMON written and fresh | pass | ILMON SIM |
| declaration: only ILMON's words | pass | unknown none |
| bounds: let go | fail (measured) | lowest_ft 4961.9 |
| bounds: not let go in 60 s | pass (measured) | ILMSG , lowest_ft 5998.7 |
| bounds: let go | fail (measured) | vs_fpm -1650.0 |
| bounds: not let go in 40 s | pass (measured) | ILMSG , vs_fpm -1258.0 |
| bounds: let go | fail (measured) | heading 353.75 |
| bounds: not let go in 30 s | pass (measured) | ILMSG , heading 89.99 |
| bounds: not let go in 30 s | pass (measured) | ILMSG , heading 70.06 |
| limits: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass (measured) | lowest -0.79, highest 15.09 |
| limits: ILPITCH inside -10 to +15 deg | pass (measured) | lowest -0.69, highest 15.0 |
| limits: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass (measured) | lowest -10.29, highest -0.8 |
| limits: ILPITCH inside -10 to +15 deg | pass (measured) | lowest -10.0, highest -0.87 |
| limits: flown as sent | pass (measured) | pitch 5.73, ILMSG  |
| limits: the airplane's bank under 23 deg, within 2 deg | fail (measured) | highest 40.6 |
| limits: ILROLL at most 23 deg | fail (measured) | highest 40.0 |
| limits: flown as sent | pass (measured) | bank 20.28, ILMSG  |
| limits: the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg | pass (measured) | ahead_deg -1.62, band_dps 1.28 |
| limits: ILPITCH no faster than 0.2 g past the lead | pass (measured) | ahead_deg -1.62 |
| limits: flown in the first cycle | fail (measured) | ILPITCH_moved 0.07 |
| limits: the vertical speed within 300 fpm past -2500 | fail (measured) | worst_fpm -2913.0, ILMSG  |
| limits: a clip, not a release | pass (measured) | ILMSG  |
| limits: the vertical speed within 300 fpm past +4000 | pass (measured) | worst_fpm 3508.0, ILMSG  |
| limits: a clip, not a release | pass (measured) | ILMSG  |
| limits: flown to 2,200 fpm down, not let go | pass (measured) | lowest_fpm -2656.0, ILMSG  |
| air-data cross-check: let go | pass (measured) |  |
| air-data cross-check: said 'Air data lost' | pass (measured) | ILMSG Air data lost |
| air-data cross-check: not let go in 20 s | pass (measured) | ILMSG  |
| own attitude: flies the bank asked | pass (measured) | bank 10.13, ILMSG  |
| own attitude: flies the pitch asked | pass (measured) | pitch -0.81, asked -0.79 |
| own attitude: ILAROLL and ILAPITCH its own, not the display's | pass (measured) | ILAROLL 10.13, bank 10.13, ILAPITCH -0.81, pitch -0.81 |
| own air data: let go | fail (measured) | lowest_ft 4961.9 |
| own static: runs | n/a (measured) | why the rig cannot block the airplane's static line |
| simulator: the rig flies a model | pass |  |
| command loss: let go within 2.0 s | pass | after_s 2.0 |
| command loss: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: held 12 s | pass | ILMSG  |
| command loss: let go within 1.0 s | pass | after_s 1.0 |
| command loss: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: held through ten gaps of 0.6 s | pass | ILMSG  |
| declaration: a changed declaration lets go within 1 s, or never changes while engaged | pass | changes 0, kept none |
