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
| AP TRIM rises | 117.6 s, "trim nose down", 33 s after the engage (5% limit; 120.7 s at 8%, 123.7 s at 20%) |
| held | to the release at 1777 s: 27 minutes before it bit |
| the 0.5 s re-engage | raises nothing |
| **without the turn freeze** | it goes out at 206 s in the 19 deg turn, with the airplane still out of trim, and at the 8% limit shows TRIM NOSE UP, the wrong way, from 221 to 229 s (two mutation runs: `tests/plugins/guidance/test_trim.py` and the replay fail on the mutant) |

The issue said "about 24% nose-down elevator". That is ArduPlane's pitch
integrator (`PIDP.I`, -23.9) on its +/-45 scale; as a share of the servo's travel
it is 53%.

## The X-Plane session: the result

**xp2, session `d4303e4f84f0`, 2026-12-26 10:29Z.** The X-Plane SR22 on the standing ArduPlane SITL,
with this branch staged on the bench gateway (97d1d378), AP, HDG and ALT pressed on the Tessera, and the
trim run by X-Plane's own `pitch_trim_up`/`_down` commands (448 presses in the run, so the DREF fallback
never came in). The X-Plane machine's hardware throttle axis held the throttle at about 0.586 throughout.

| Step | Result |
|---|---|
| 1. In trim | trimmed by `ILPEFF` to -0.5% (trim ratio 0.011); no AP TRIM for 15 s. Pass |
| 2. Trim run nose up | the effort passed 20% at about 96 s; **AP TRIM, TRIM NOSE DOWN at 108.2 s**, effort -25.2% at trim 0.34; on the CAS list (`APTRIMDN`); the autopilot stayed on. The run went on to trim 0.60, -37.8%. Pass |
| 3. Trimmed by the caution alone | nose down, one press every 0.2 s, until it went out: **cleared at -3.5%**, trim -0.006, 93 s. Pass |
| 4. Disconnect after it clears | AP pressed at -3.2%: pitch **+1.05 deg in 1 s, +4.2 deg in 8 s**, a slow drift (about 0.4 deg/s) on the released airplane. The 2026-12-25 release at -53% gave +27.9 deg in 0.7 s and 77 deg in 4 s. The kit's own threshold was 5 deg in 8 s, met; it scored the step FAILED because it read `APDISCSRC` 8 s after the press, when the pilot alert had already cleared (`pilot_disc_s` 5). Fixed in `drive.py` |
| 5. A release at the 20% limit | **not flown.** The re-engage after step 4 came up in the flight director's HDG and ALT (AP engages into the FD's modes), and the kit's presses toggled them off, so it stopped. Fixed in `drive.py`; the next window's queue was full |

![AP TRIM TRIM NOSE DOWN on the glass in flight: the master CAUTION lit (the right pane was on the map)](https://raw.githubusercontent.com/billmallard/fix-gateway/138edbb070f7f66d50b857dbfef8efe663f21136/doc/evidence/aer-8979-aptrim/xp2/run/2_ap_trim_nose_down.png)

`xp2/run/2_ap_trim_nose_down.png`: the glass at step 2, AP / HDG / ALT 7910 on the FMA, the master CAUTION
lit. The right pane was on the map, so the CAS line itself is in the render below and on the bus
(`keys.csv`, `CASMSG1` = `2|0|APTRIMDN|AP TRIM|TRIM NOSE DOWN`). `3_cleared.png` is the same view after step 3.

**xp1** (session `13b6d3760f0b`) stopped before flying: the driver checked the standing service about 45 s
after the launch, while it was still bringing SITL up. It now waits up to 240 s for the bridge.

**The bench was put back after each run:** fix-gateway to dev (f82b6a8b), the Tessera overlay and the plan
state restored (`cmp`), and AER-8978's staging claim on pyEfis restored byte for byte (`KEEP_CLAIM`;
pyEfis was never touched).

## The CAS page: render

![The CAS page with AP TRIM TRIM NOSE DOWN, amber](https://raw.githubusercontent.com/billmallard/fix-gateway/138edbb070f7f66d50b857dbfef8efe663f21136/doc/evidence/aer-8979-aptrim/cas_render/cas_aptrim_2.png)

`cas_render/render.sh` on the Beelink: a private fixgw at this branch (CAS and netfix only, netfix 3597) and
a private pyEfis (dev `ca53c528`, the bench's own panel config) on Xvfb :25, the CAS tab clicked, `APTRIM`
written at 2 Hz over netfix as the guidance computer writes it. Frames at 1:1: `cas_aptrim_2.png` (AP TRIM
TRIM NOSE DOWN), `cas_aptrim_1.png` (TRIM NOSE UP), `cas_aptrim_0.png` (gone). No sensor feeds this gateway,
so the PFD shows its failure flags; the CAS window is the subject. The live fixgw, pyEfis and display :0
were not touched.

## The runs on the revised verdict (xp3, xp4, 2026-12-27)

Both on the standing ArduPlane SITL with this branch staged, the service switched from its `attitude`
position to `ours` for the session and back after (`MODE_BEFORE`), the trim by X-Plane's own commands
(held switch, `--press-s` 0.05) and, in step 3b, by DREF at 0.1 trim ratio per second.

| Step | xp3 (limits 20% / 5%) | xp4 (limits 8% / 3%) |
|---|---|---|
| 1. In trim | -3.2%, no AP TRIM 15 s | -3.0%, no AP TRIM 15 s |
| 2. Trim run nose up | AP TRIM, TRIM NOSE DOWN (APMSG "holds 35%") | AP TRIM, TRIM NOSE DOWN (APMSG "holds 24%") |
| 3. Trimmed by it, switch held | cleared at -4.0%, nothing for 30 s | cleared at -2.0%, nothing for 30 s |
| 4. Disconnect after the clear | -4.2%: +1.37 deg 1 s, +2.34 deg 2 s, +6.28 deg 8 s (failed the kit's then 8 s line) | -2.0%: **+0.64 deg 1 s, +1.12 deg 2 s**, +2.48 deg 8 s. Pass |
| 3b. Brisk trim run back | cleared at -1.5%, no hunting | cleared at +1.2%, no hunting |
| 5. Release at the raise limit, hands off | **-20.0%: +7.24 deg 1 s, +13.5 deg 2 s, +34.7 deg 8 s.** Failed the 5 deg in 2 s line | **-8.2%: +2.35 deg 1 s, +4.17 deg 2 s**, +11.6 deg 8 s. Pass |

xp3's step 5 is why the limits moved: about 0.7 deg of pitch in 2 s per point of released effort, so 8%
keeps an unannounced release near the 5 deg in 2 s line this design takes as minor (set before the
flight; AC 25.1329-1C defines a minor transient in words only). The clear limit went to 3%, inside the
steady-trim noise (standard deviation 1.6 to 2.3% in xp3), so a caution at 8% does not flicker off.
Step 4's line moved from 8 s to the same 2 s before xp4: the 8 s window took in the released airplane's
slow phugoid. The 8 s numbers stay in the table.

## At 5% / 2.5%, Bill's choice (xp5, xp6, xp7, 2026-12-27)

Bill chose about 5% on the card of 2026-12-27 (`1b93767f`), after xp4's release at 8% gave 7.5 deg at 4 s
against Safety and Compliance's pre-flight line: **4 s hands off, at most 5 deg of pitch rise and 0.25 g
of extra normal acceleration** (fix-gateway#740, 2026-12-26 10:54Z). The verdict also gained a 1 s clear
dwell (Safety F5) and a 10 s settle after an engage (xp4's logged engage pull-out). Daytime sessions under
`any_time` (the autopilot epic), the service switched from `attitude` to `ours` and back each time.

| Step | xp5 | xp6 | xp7 (cruise only) |
|---|---|---|---|
| 1. In trim | pass | failed on the kit (below) | trimmed to -1.2% after the speed settled at 162 kt |
| 1b. In-trim cruise | 1 raise: the SR22 was still accelerating 137 to 160 kt after the release, the effort drifted to -6.5% with it (a real out-of-trim); X-Plane's trim then moved nose down by a hand that was not the driver's, and it cleared | rose while the speed settled; kit fault below | **600 s, no raise**, peak raw effort 2.8% |
| 2. Trim run nose up | AP TRIM, TRIM NOSE DOWN | the same | |
| 3. Trimmed by it, switch held | cleared at 0.0% | cleared at +0.5% | |
| 4. Disconnect after the clear | -0.03 deg in 4 s, 0.02 g | -0.04 deg in 4 s, 0.04 g | |
| 3b. Brisk trim run back | turned round twice, cleared at +1.8% | turned round once, cleared at -3.0% | |
| 5. Release at the raise limit, hands off | overshot to -7.0%: 6.4 deg, 0.37 g in 4 s (did not test 5%) | **-4.8%: +1.35 deg in 1 s, +2.5 in 2 s, +4.25 deg and 0.226 g in 4 s (+6.3 in 8 s). Pass** | |

Kit faults found and fixed on the way:
- a daytime session needs `any_time: true` in the request;
- step 5's 0.3 s presses overshot the release effort; it now steps once each 1.5 s near it;
- the cruise trimmed while the speed was still changing; it now waits for the speed;
- trim-to-zero aimed at 3%, between the 2.5% clear and the 5% raise, so a caution already up rightly
  stayed up; it now aims inside 1%.

The X-Plane trim movement in xp5 (74.6 to 78.0 s, nose down in steps, 6 s after the caution showed, stopping
near the clear) came from neither the driver nor fix-gateway (no trim writer); who made it is not known.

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
