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
| bounds: past a VS limit: let go | pass | farthest_ft 5898.4 |
| bounds: past a VS limit: let go 100 ft past, within 20 ft | pass | past_ft 101.6 |
| bounds: past a VS limit: said 'Past selected altitude' | pass | ILMSG Past selected altitude |
| bounds: levelling at a VS limit: not let go in 60 s | pass | ILMSG , farthest_ft 6000.0 |
| bounds: past a climbing VS limit: let go | pass | farthest_ft 6101.6 |
| bounds: past a climbing VS limit: let go 100 ft past, within 20 ft | pass | past_ft 101.6 |
| bounds: past a climbing VS limit: said 'Past selected altitude' | pass | ILMSG Past selected altitude |
| bounds: levelling at a climbing VS limit: not let go in 60 s | pass | ILMSG , farthest_ft 6000.0 |
| bounds: away from an ALT target: let go | pass | lowest_ft 5798.4 |
| bounds: away from an ALT target: let go 200 ft from it, within 20 ft | pass | off_ft 201.6 |
| bounds: away from an ALT target: said 'Past selected altitude' | pass | ILMSG Past selected altitude |
| bounds: a rate 1,100 fpm off: let go | pass | vs_fpm -1599.0 |
| bounds: a rate 1,100 fpm off: let go 10 s after the rate is 1,000 fpm off, within 1 s | pass | after_s 10.0 |
| bounds: a rate 1,100 fpm off: said 'Rate far from target' | pass | ILMSG Rate far from target |
| bounds: a rate 900 fpm off: not let go in 40 s | pass | ILMSG , vs_fpm -1399.0 |
| bounds: a rate 1,100 fpm off the other way: let go | pass | vs_fpm 599.0 |
| bounds: a rate 1,100 fpm off the other way: let go 10 s after the rate is 1,000 fpm off, within 1 s | pass | after_s 10.0 |
| bounds: a rate 1,100 fpm off the other way: said 'Rate far from target' | pass | ILMSG Rate far from target |
| bounds: a rate 900 fpm off the other way: not let go in 40 s | pass | ILMSG , vs_fpm 400.0 |
| bounds: banked away: let go | pass | bank -20.48, heading 69.65 |
| bounds: banked away: let go after 5 s banked away, within 3 s | pass | after_s 6.3 |
| bounds: banked away: said 'Turning away from target' | pass | ILMSG Turning away from target |
| bounds: banked away, short of the trip: not let go in 30 s | pass | ILMSG , bank -13.98, heading 34.63 |
| bounds: banked away to the right: let go | pass | bank 20.48, heading 110.35 |
| bounds: banked away to the right: let go after 5 s banked away, within 3 s | pass | after_s 6.3 |
| bounds: banked away to the right: said 'Turning away from target' | pass | ILMSG Turning away from target |
| bounds: banked away from a track: let go | pass | bank -20.48, heading 69.65 |
| bounds: banked away from a track: let go after 5 s banked away, within 3 s | pass | after_s 6.3 |
| bounds: banked away from a track: said 'Turning away from target' | pass | ILMSG Turning away from target |
| bounds: banked toward: not let go in 30 s | pass | ILMSG , bank None, heading 90.0 |
| bounds: banked toward on the left: not let go in 30 s | pass | ILMSG , bank None, heading 70.01 |
| limits: pitch +25 commanded: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass | lowest 0.08, highest 14.29 |
| limits: pitch +25 commanded: ILPITCH inside -10 to +15 deg | pass | lowest 1.56, highest 14.29 |
| limits: pitch -25 commanded: the airplane's pitch inside -10 to +15 deg, within 1 deg | pass | lowest -9.19, highest -0.08 |
| limits: pitch -25 commanded: ILPITCH inside -10 to +15 deg | pass | lowest -9.19, highest -1.56 |
| limits: pitch +6 commanded: flown as sent | pass | pitch 6.0, ILMSG  |
| limits: bank 40 commanded: the airplane's bank under 23 deg, within 2 deg | pass | steepest 22.98 |
| limits: bank 40 commanded: ILROLL at most 23 deg | pass | steepest 23.0 |
| limits: bank 20 commanded: flown as sent | pass | bank 19.98, ILMSG  |
| limits: bank -40 commanded: the airplane's bank under 23 deg, within 2 deg | pass | steepest 22.98 |
| limits: bank -40 commanded: ILROLL at most 23 deg | pass | steepest 23.0 |
| limits: bank 40 commanded with a limit of 15: the airplane's bank under 18 deg, within 2 deg | pass | steepest 17.99 |
| limits: bank 40 commanded with a limit of 15: ILROLL at most 18 deg | pass | steepest 18.0 |
| limits: bank 15 commanded with a limit of 15: flown as sent | pass | bank 14.99, ILMSG  |
| limits: a pitch step of 12 deg: the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg | pass | ahead_deg -1.29, band_dps 1.28 |
| limits: a pitch step of 12 deg: ILPITCH no faster than 0.2 g past the lead | pass | ahead_deg -0.12 |
| limits: a pitch step of 1 deg: flown in the first cycle | pass | ILPITCH_moved 1.0 |
| limits: a pitch step of -12 deg: the airplane's pitch no faster than 0.2 g past the lead, within 0.5 deg | pass | ahead_deg -1.29, band_dps 1.28 |
| limits: a pitch step of -12 deg: ILPITCH no faster than 0.2 g past the lead | pass | ahead_deg -0.12 |
| limits: a dive past the descent limit: the vertical speed within 300 fpm past -2500 | pass | worst_fpm -2750.0, ILMSG  |
| limits: a dive past the descent limit: a clip, not a release | pass | ILMSG  |
| limits: a climb past the climb limit: the vertical speed within 300 fpm past +4000 | pass | worst_fpm 4250.0, ILMSG  |
| limits: a climb past the climb limit: a clip, not a release | pass | ILMSG  |
| limits: 2,300 fpm down: flown to 2,200 fpm down, not let go | pass | lowest_fpm -2299.0, ILMSG  |
| air-data cross-check: its static frozen in a descent: let go | pass |  |
| air-data cross-check: its static frozen in a descent: said 'Air data lost' | pass | ILMSG Air data lost |
| air-data cross-check: the same descent: not let go in 20 s | pass | ILMSG  |
| own attitude: the display's attitude 20 deg off, at attitude level: flies the bank asked | pass (measured) | bank 10.0, ILMSG  |
| own attitude: the display's attitude 20 deg off, at attitude level: flies the pitch asked | pass (measured) | pitch 0.0, asked 0.0 |
| own attitude: the display's attitude 20 deg off, at attitude level: ILAROLL and ILAPITCH its own, not the display's | pass (measured) | ILAROLL 10.0, bank 10.0, ILAPITCH 0.0, pitch 0.0 |
| own air data: the display's air data 300 ft off, past a VS limit: let go | pass (measured) | farthest_ft 5898.4 |
| own air data: the display's air data 300 ft off, past a VS limit: let go 100 ft past, within 20 ft | pass (measured) | past_ft 101.6 |
| own air data: the display's air data 300 ft off, past a VS limit: said 'Past selected altitude' | pass (measured) | ILMSG Past selected altitude |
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
