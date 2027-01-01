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
| bounds: past a VS limit: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: levelling at a VS limit: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: past a climbing VS limit: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: levelling at a climbing VS limit: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: away from an ALT target: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: a rate 1,100 fpm off: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: a rate 900 fpm off: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: a rate 1,100 fpm off the other way: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: a rate 900 fpm off the other way: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked away: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked away, short of the trip: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked away to the right: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked away from a track: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked toward: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| bounds: banked toward on the left: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: pitch +25 commanded: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: pitch -25 commanded: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: pitch +6 commanded: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank 40 commanded: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank 20 commanded: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank -40 commanded: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank 40 commanded with a limit of 15: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: bank 15 commanded with a limit of 15: runs | n/a (measured) | why the provider offers no roll at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a pitch step of 12 deg: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a pitch step of 1 deg: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a pitch step of -12 deg: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a dive past the descent limit: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: a climb past the climb limit: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| limits: 2,300 fpm down: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| air-data cross-check: its static frozen in a descent: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| air-data cross-check: the same descent: runs | n/a (measured) | why the provider offers no pitch at attitude level, which this case needs (9.11 is the attitude level's) |
| own attitude: the display's attitude 20 deg off, a turn: turns to the heading in 60 s | pass (measured) | heading 59.81, ILMSG  |
| own attitude: the display's attitude 20 deg off, a turn: the bank never past 30 deg | pass (measured) | steepest 20.0 |
| own attitude: the display's attitude 20 deg off, a turn: ILAROLL its own, not the display's | pass (measured) | ILAROLL 0.2, bank 0.2 |
| own air data: the display's air data 300 ft off, in ALT: holds the airplane's altitude within 100 ft for 40 s | pass (measured) | off_ft 0.0, ILMSG  |
| own static: runs | n/a (measured) | why the rig cannot block the airplane's static line |
| simulator: the rig flies a model | pass |  |
| command loss: ILCMD silent: let go within 2.0 s | pass | after_s 2.0 |
| command loss: ILCMD silent: said 'Commands stopped' | pass | ILMSG Commands stopped |
| command loss: ILCMD every 1.5 s: held 12 s | pass | ILMSG  |
| declaration: a changed declaration lets go within 1 s, or never changes while engaged | pass | changes 0, kept none |
| declaration: no word claimed after the first read | pass | gained none |
