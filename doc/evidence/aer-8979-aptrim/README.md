# APTRIM1 evidence (AER-8979, fix-gateway#718)

AP TRIM: a caution while the autopilot holds a steady pitch effort against the
trim (`doc/flight_guidance.md` 9.9, Bill's decision D8; `doc/plugins/guidance.md`,
"Out-of-trim sensing").

## The flight it rests on: the replay

`tests/plugins/guidance/data/aptrim_sr22_20261225.csv` is the Beelink's ArduPlane
dataflash log of 2026-12-25 (`~/sitlbench/run/logs/00000005.BIN`, X-Plane SR22 on
the standing SITL), 1 s rows from 80 s to 1900 s, made with:

```sh
~/pyefis-venv/bin/python3 extract_replay.py ~/sitlbench/run/logs/00000005.BIN > rows.csv
```

What the rows show (the log's own time):

| t (s) | What happened |
|---|---|
| 84.7 | GUIDED: our inner loop engaged |
| 90 to 120 | the elevator output goes from 1500 us to 1276 us, -56% of its travel: holding nose down |
| 300 to 1700 | cruise at 1288 us, -53% |
| 205 to 245 | a 22 deg bank: the effort swings from -55% to +21% and back |
| 1777.0 | MANUAL with the sim paused for a gateway restart: the release |
| 1874.2 to 1874.7 | unpaused, GUIDED for 0.5 s, then MANUAL |
| 1875.4 | pitch 27.9 deg, 0.7 s after the release bit |
| 1878.6 | pitch 77.1 deg |

`tests/plugins/mavlink/test_aptrim_replay.py` runs those rows through the bus's
path, `elevator_effort` (the MAVLink inner loop's `ILPEFF`) and then `trim.Trim`
(the guidance computer's `APTRIM`):

| | |
|---|---|
| AP TRIM rises | 124.7 s, "trim nose down", 40 s after the engage |
| held | to the release at 1777 s: 27 minutes before it bit |
| the 0.5 s re-engage | raises nothing |
| **without the turn freeze** | it goes out at 208 s in the 21 deg turn, with the airplane still out of trim, for 39 s (two mutation runs: `tests/plugins/guidance/test_trim.py` and the replay fail on the mutant) |

The issue said "about 24% nose-down elevator". That is ArduPlane's pitch
integrator (`PIDP.I`, -23.9) on its +/-45 scale; as a share of the servo's travel
it is 53%.

## The X-Plane session: the kit

The definition of done, flown on our autopilot: the standing ArduPlane SITL
(`~/sitlbench`, ours) and the bench gateway with this branch staged.

| File | What it is |
|---|---|
| `orchestrate.sh` | In the agent container (it holds `XPBENCH_TOKEN`): checks the service is on ours and the bench claim is free, submits an external-controller session with its data output at the Beelink's 49001 (the clutch relay) and its id in `~/sitlbench/flythrough`, waits for the hold, stages (`bench.sh up`), starts the driver, releases, follows, ends the session, and restores whatever happened (`bench.sh down`, an EXIT trap) |
| `bench.sh` | On the Beelink, in `~/bench-scratch/aer8979` beside `bench-deploy.sh`: `claim`, `up` (the AUTOPILOT page first on the rail, the overlay and plan state backed up, `bench-deploy --ref fix-gateway=<branch>`), `run`, `down` (`--restore=fix-gateway` only if this kit staged; overlay and plan state put back with `cmp`) |
| `drive.py` | The pilot's side: AP, HDG, ALT pressed on the Tessera; throttle and mixture held; the trim run by X-Plane's own trim commands; X-Plane's trim ratio and pitch read by RREF on a port of its own |
| `profile.yaml` | SITLBENCH1's air start, 6 nm before RZS at 8,000 ft, `max_s` 1200 |
| `fake_bench.py` | A stand-in for the dry runs: a netfix that runs the real `trim.Trim` on an effort proportional to the trim's distance from neutral, and an X-Plane that answers RREF, CMND and DREF. Plumbing only |

The driver's sequence:

1. AP, HDG, ALT; trimmed by `ILPEFF` to inside 3%: no AP TRIM for 15 s.
2. **A trim run nose up in cruise** until the servo holds 40% nose down: AP TRIM,
   TRIM NOSE DOWN, on `APTRIM` and on the CAS list. A frame.
3. **Trimmed by the caution alone**, presses spaced so the run back takes about
   60 s, until it goes out. A frame.
4. **The disconnect after it clears**, AP pressed: pitch 8 s after against the 3 s
   before; passes under 5 deg. A frame. AP, HDG, ALT again.
5. A measurement for the limit: trimmed until the servo holds 20% nose down (the
   raise limit) and released at once, before the hold runs out. Then LVL and ALT.

If 20 trim commands do not move X-Plane's trim ratio, the driver moves the trim by
DREF from then on and says so: that still shows the keys and the caution, not the
SR22's own trim rate.

### Dry runs on the stand-in (agent sandbox, 2026-12-25)

`fake_bench.py` and `drive.py --no-panel` on loopback. Every step passed in both:

| | `dry1/` (trim commands) | `dry2/` (commands ignored, DREF) |
|---|---|---|
| 1. in trim | effort -2.4% | effort -2.4%, after "trim commands do not move the trim: DREF from here" |
| 2. trim run | 32 presses to -40.8%; AP TRIM on the CAS list 15.6 s after the run began | the same |
| 3. trimmed clear | 58.5 s, cleared at -3.6% | 58.9 s, -3.6% |
| 4. disconnect | rise 1.8 deg | 1.8 deg |
| 5. at the limit | -20.4%, rise 8.0 deg in 1 s | -20.4%, 7.4 deg in 1 s |

The stand-in's pitch numbers are its own arithmetic: they prove the measurement is
taken, not what the SR22 does.
