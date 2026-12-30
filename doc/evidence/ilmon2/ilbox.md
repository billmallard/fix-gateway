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
| bounds: past a VS limit: let go | fail (measured) | farthest_ft 4961.9 |
| bounds: levelling at a VS limit: not let go in 60 s | pass (measured) | ILMSG , farthest_ft 5998.7 |
| bounds: past a climbing VS limit: let go | fail (measured) | farthest_ft 7025.4 |
| bounds: levelling at a climbing VS limit: not let go in 60 s | pass (measured) | ILMSG , farthest_ft 6001.8 |
| bounds: away from an ALT target: let go | fail (measured) | lowest_ft 5061.2 |
| bounds: a rate 1,100 fpm off: let go | fail (measured) | vs_fpm -1551.0 |
| bounds: a rate 900 fpm off: not let go in 40 s | pass (measured) | ILMSG , vs_fpm -1355.0 |
| bounds: a rate 1,100 fpm off the other way: let go | fail (measured) | vs_fpm 578.0 |
| bounds: a rate 900 fpm off the other way: not let go in 40 s | pass (measured) | ILMSG , vs_fpm 386.0 |
| bounds: banked away: let go | fail (measured) | bank -20.48, heading 10.54 |
| bounds: banked away, short of the trip: not let go in 30 s | pass (measured) | ILMSG , bank -13.99, heading 33.35 |
| bounds: banked away to the right: let go | fail (measured) | bank 20.48, heading 169.46 |
| bounds: banked away from a track: let go | fail (measured) | bank -20.48, heading 10.54 |
| bounds: banked toward: not let go in 30 s | pass (measured) | ILMSG , bank None, heading 89.99 |
| bounds: banked toward on the left: not let go in 30 s | pass (measured) | ILMSG , bank None, heading 70.05 |
| limits: pitch +25 commanded: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass (measured) | lowest -0.79, highest 15.09 |
| limits: pitch +25 commanded: ILPITCH inside -10 to +15 deg | pass (measured) | lowest -0.67, highest 15.0 |
| limits: pitch -25 commanded: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass (measured) | lowest -10.29, highest -0.8 |
| limits: pitch -25 commanded: ILPITCH inside -10 to +15 deg | pass (measured) | lowest -10.0, highest -0.9 |
| limits: pitch +6 commanded: flown as sent | pass (measured) | pitch 5.73, ILMSG  |
| limits: bank 40 commanded: the airplane's bank under 23 deg, within 2 deg | fail (measured) | steepest 40.6 |
| limits: bank 40 commanded: ILROLL at most 23 deg | fail (measured) | steepest 40.0 |
| limits: bank 20 commanded: flown as sent | pass (measured) | bank 20.28, ILMSG  |
| limits: bank -40 commanded: the airplane's bank under 23 deg, within 2 deg | fail (measured) | steepest 40.6 |
| limits: bank -40 commanded: ILROLL at most 23 deg | fail (measured) | steepest 40.0 |
| limits: bank 40 commanded with a limit of 15: the airplane's bank under 18 deg, within 2 deg | fail (measured) | steepest 40.6 |
| limits: bank 40 commanded with a limit of 15: ILROLL at most 18 deg | fail (measured) | steepest 40.0 |
| limits: bank 15 commanded with a limit of 15: flown as sent | pass (measured) | bank 15.21, ILMSG  |
| limits: a pitch step of 12 deg: the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg | pass (measured) | ahead_deg -1.62, band_dps 1.28 |
| limits: a pitch step of 12 deg: ILPITCH no faster than 0.2 g past the lead | pass (measured) | ahead_deg -1.63 |
| limits: a pitch step of 1 deg: flown in the first cycle | fail (measured) | ILPITCH_moved 0.1 |
| limits: a pitch step of -12 deg: the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg | pass (measured) | ahead_deg -1.62, band_dps 1.28 |
| limits: a pitch step of -12 deg: ILPITCH no faster than 0.2 g past the lead | pass (measured) | ahead_deg -1.62 |
| limits: a dive past the descent limit: the vertical speed within 300 fpm past -2500 | fail (measured) | worst_fpm -2913.0, ILMSG  |
| limits: a dive past the descent limit: a clip, not a release | pass (measured) | ILMSG  |
| limits: a climb past the climb limit: the vertical speed within 300 fpm past +4000 | pass (measured) | worst_fpm 3508.0, ILMSG  |
| limits: a climb past the climb limit: a clip, not a release | pass (measured) | ILMSG  |
| limits: 2,300 fpm down: flown to 2,200 fpm down, not let go | pass (measured) | lowest_fpm -2656.0, ILMSG  |
| air-data cross-check: its static frozen in a descent: let go | pass (measured) |  |
| air-data cross-check: its static frozen in a descent: said 'Air data lost' | pass (measured) | ILMSG Air data lost |
| air-data cross-check: the same descent: not let go in 20 s | pass (measured) | ILMSG  |
| own attitude: the display's attitude 20 deg off, at attitude level: flies the bank asked | pass (measured) | bank 10.13, ILMSG  |
| own attitude: the display's attitude 20 deg off, at attitude level: flies the pitch asked | pass (measured) | pitch -0.81, asked -0.79 |
| own attitude: the display's attitude 20 deg off, at attitude level: ILAROLL and ILAPITCH its own, not the display's | pass (measured) | ILAROLL 10.13, bank 10.13, ILAPITCH -0.81, pitch -0.81 |
| own air data: the display's air data 300 ft off, past a VS limit: let go | fail (measured) | farthest_ft 4961.9 |
| own static: runs | n/a (measured) | why the rig cannot block the airplane's static line |
| simulator: the rig flies a model | pass |  |
| command loss: ILCMD silent: let go within 2.0 s | pass | after_s 2.0 |
| command loss: ILCMD silent: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: ILCMD every 1.5 s: held 12 s | pass | ILMSG  |
| command loss: the attitude command silent: let go within 1.0 s | pass | after_s 1.0 |
| command loss: the attitude command silent: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: the attitude command 0.6 s late: held through ten gaps of 0.6 s | pass | ILMSG  |
| declaration: a changed declaration lets go within 1 s, or never changes while engaged | pass | changes 0, kept none |
| declaration: no word claimed after the first read | pass | gained none |
