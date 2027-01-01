| Step | Yardstick | ArduPlane SITL (`ours`) | our core (the box) |
|---|---|---|---|
| `HDG` turn_right_60 | 0.7 deg, no overshoot, 50 ft | not flown | command 23.8 deg: bank within n/a deg of it; 0.0 deg past the bug; altitude spread 21 ft; IAS 137-148 |
| `HDG` turn_left_90 | 0.7 deg, no overshoot, 50 ft | not flown | command 24.8 deg: bank within 0.29 deg of it; 0.0 deg past the bug; altitude spread 3 ft; IAS 148-151 |
| `HDG` turn_right_90 | 0.7 deg, no overshoot, 50 ft | not flown | command 25.0 deg: bank within 0.31 deg of it; 0.0 deg past the bug; altitude spread 3 ft; IAS 150-151 |
| roll rate, turn_right_60 | 6.01 deg/s at most | not flown | bank rate at most 5.5 deg/s; roll-in 4.3 s to 22.5 deg (4.3 at 5 deg/s) |
| roll rate, turn_left_90 | 6.01 deg/s at most | not flown | bank rate at most 5.6 deg/s; roll-in 4.6 s to 24.0 deg (4.6 at 5 deg/s) |
| roll rate, turn_right_90 | 6.01 deg/s at most | not flown | bank rate at most 5.4 deg/s; roll-in 5.7 s to 24.5 deg (4.7 at 5 deg/s) |
| reversal, bug 60 deg the other way | 6.01 deg/s at most, through level | not flown | from +25.2 deg: bank rate at most 5.4 deg/s; through level, then 25.6 deg the other way |
| LVL from a turn | faster than 10 deg/s | not flown | from +25.3 deg: level in 2.3 s, at up to 14.9 deg/s |
| NAV, 60 deg right fly-by | never lost, roll rate as above | not flown | leg in within 0.001 nm; through the fly-by within 0.155 nm, bank at most 25.6 deg, rate at most 5.4 deg/s; sequenced 101.1 s after NAV; NAV never lost; IAS 151-152 |
| `APMSG` seen | | none | AP TRIM: trim nose down, the autopilot holds 6% nose down |
| `ILMSG` seen | | none | none |
