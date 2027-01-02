| Step | Yardstick | ArduPlane SITL (`ours`) | our core (the box) |
|---|---|---|---|
| `HDG` turn_right_60 | 0.7 deg, no overshoot, 50 ft | command 21.2 deg: bank within n/a deg of it; 0.0 deg past the bug; altitude spread 8 ft; IAS 118-128 | command 18.6 deg: bank within 0.97 deg of it; 0.0 deg past the bug; altitude spread 2 ft; IAS 108-109 |
| `HDG` turn_left_90 | 0.7 deg, no overshoot, 50 ft | command 19.8 deg: bank within 0.06 deg of it; 0.0 deg past the bug; altitude spread 5 ft; IAS 112-118 | command 18.5 deg: bank within 0.29 deg of it; 0.0 deg past the bug; altitude spread 1 ft; IAS 107-108 |
| `HDG` turn_right_90 | 0.7 deg, no overshoot, 50 ft | command 19.0 deg: bank within 0.12 deg of it; 0.0 deg past the bug; altitude spread 7 ft; IAS 109-112 | command 18.4 deg: bank within 0.59 deg of it; 0.0 deg past the bug; altitude spread 1 ft; IAS 107-108 |
| roll rate, turn_right_60 | 6.01 deg/s at most | bank rate at most 5.2 deg/s; roll-in 4.5 s to 20.9 deg (4.0 at 5 deg/s) | bank rate at most 5.1 deg/s; roll-in 3.6 s to 18.1 deg (3.4 at 5 deg/s) |
| roll rate, turn_left_90 | 6.01 deg/s at most | bank rate at most 5.0 deg/s; roll-in 4.2 s to 19.4 deg (3.7 at 5 deg/s) | bank rate at most 5.2 deg/s; roll-in 3.6 s to 18.0 deg (3.4 at 5 deg/s) |
| roll rate, turn_right_90 | 6.01 deg/s at most | bank rate at most 5.1 deg/s; roll-in 3.9 s to 18.6 deg (3.5 at 5 deg/s) | bank rate at most 5.2 deg/s; roll-in 3.5 s to 17.9 deg (3.4 at 5 deg/s) |
| reversal, bug 60 deg the other way | 6.01 deg/s at most, through level | from +18.4 deg: bank rate at most 5.8 deg/s; through level, then 18.6 deg the other way | from +18.8 deg: bank rate at most 5.2 deg/s; through level, then 18.8 deg the other way |
| LVL from a turn | faster than 10 deg/s | from +18.3 deg: level in 1.0 s, at up to 17.3 deg/s | from +18.9 deg: level in 2.0 s, at up to 12.2 deg/s |
| NAV, 60 deg right fly-by | never lost, roll rate as above | leg in within 0.003 nm; through the fly-by within 0.034 nm, bank at most 18.4 deg, rate at most 5.0 deg/s; sequenced 144.1 s after NAV; NAV never lost; IAS 108-109 | leg in within 0.009 nm; through the fly-by within 0.041 nm, bank at most 19.0 deg, rate at most 5.1 deg/s; sequenced 142.3 s after NAV; NAV never lost; IAS 107-109 |
| `APMSG` seen | | AP TRIM: trim nose up, the autopilot holds 9% nose up, NAV lost: past the last waypoint, VS mistrack: -687 fpm diverging from -1800, check pitch | AP TRIM: trim nose up, the autopilot holds 13% nose up |
| `ILMSG` seen | | none | none |
