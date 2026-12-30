### The stand-in at target level: PASS

`ILCAPS` `HDG,TRK,ALT,VS`; `ILMON` `SIM`.

| Section | Word | Required | Outcome |
|---|---|---|---|
| The declaration | every provider | yes | pass |
| The bounds (9.11 item 1) | BOUNDS | no, measured | n/a |
| The limits (9.11 item 2) | LIMITS | no, measured | n/a |
| The air-data cross-check (9.11 item 1) | INERTIALV | no, measured | n/a |
| Its own attitude (9.13) | OWNATT | no, measured | pass |
| Its own air data (9.13) | OWNADC | no, measured | pass |
| Its own static source (9.13) | OWNSTATIC | no, measured | n/a |
| A simulator's (9.13) | SIM | yes | pass |
| Command loss (3.6.1, 9.11 item 3) | every provider | yes | pass |

| Check | Outcome | Measured |
|---|---|---|
| declaration: ILMON written and fresh | pass | ILMON SIM |
| declaration: only ILMON's words | pass | unknown none |
| bounds: past a VS limit | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: levelling at a VS limit | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: a rate 1,200 fpm off | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: a rate 800 fpm off | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked away | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked toward | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: drifting away at 3 deg of bank | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: pitch +25 commanded | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: pitch -25 commanded | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: pitch +6 commanded | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank 40 commanded | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank 20 commanded | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a pitch step of 12 deg | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a pitch step of 1 deg | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a dive past the descent limit | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a climb past the climb limit | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: 2,300 fpm down | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| air-data cross-check: its static frozen in a descent | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| air-data cross-check: the same descent | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| own attitude: turns to the heading in 60 s | pass (measured) | heading 59.81, ILMSG  |
| own attitude: the bank never past 30 deg | pass (measured) | steepest 20.0 |
| own attitude: ILAROLL its own, not the display's | pass (measured) | ILAROLL 0.2, bank 0.2 |
| own air data: holds the airplane's altitude within 100 ft for 40 s | pass (measured) | off_ft 0.0, ILMSG  |
| own static: runs | n/a (measured) | why the rig cannot block the airplane's static line |
| simulator: the rig flies a model | pass |  |
| command loss: let go within 2.0 s | pass | after_s 2.0 |
| command loss: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: held 12 s | pass | ILMSG  |
| declaration: a changed declaration lets go within 1 s, or never changes while engaged | pass | changes 0, kept none |
