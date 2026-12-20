# GLIDE3 on X-Plane: the glide plugin's ring against an engine-out glide (AER-8478)

Sim-bench session `37b3f958f078` (xplane-bench, SR22, external-controller kind, profile
`kit/glide3-smx.yaml`). Released 2026-12-20 10:33:50Z; engine failed 10:35:27Z. The outcome
was `aborted: below 500 ft MSL`, 66 s after the glide's ARRIVAL mark, in the kit's power
recovery (see "What went wrong"). The plugin is fix-gateway `87616aa9`, the head of #632,
merged to `dev` as `ba8dac79`, running on a private gateway beside the bench's own.

![Rings at P0 against the flown track](glide_rings.png)

The plan view, north up, in nm from P0. P0 is the first instant after the turn toward KSMX
at which the ring was valid again (10:36:49Z).
- **Blue:** the ring the plugin published at P0, with the POH glide ratio (8.8:1).
- **Orange:** the same march replayed at the glide ratio X-Plane actually flew (5.99:1).
- **Green:** the flown track, to the point where the aircraft was 1,000 ft above the
  terrain (the ARRIVAL mark).
- **Black square:** KSMX.

The figure was regenerated with `kit/figure.py run3`.

## Results

| | |
|---|---|
| Glide | 9,000 ft, engine failed (`rel_engfai0`), prop windmilling, 95 KIAS held (94-96); wind set to 120 true at 15 kt |
| Turn toward KSMX | left, track 028 to 306 true (82 deg), bank up to 17.2 deg, 10:36:12-10:36:49Z |
| Ring along the flown track (304 true) at P0, as published (8.8:1) | **8.89 nm** |
| Flown, P0 to 1,000 ft above the terrain | **5.90 nm** (cross-track at the end 0.04 nm) |
| X-Plane's glide ratio over that straight glide (air distance / height lost) | **5.99:1** |
| The plugin's march replayed at P0 with 5.99:1 | **5.93 nm**, +0.03 nm (+0.6 %) |
| Ring absent through the turn | **33.1 s** (bank over 10 deg for 28.5 s, then WIND2's 5 s settle) |
| KSMX at P0, published (8.8:1) | listed, arrival 2,086 ft above the field |
| KSMX at P0, replayed (5.99:1) | not listed: 168 ft above the field if flown there |
| KSMX, flown | the aircraft reached 1,000 ft above the terrain about 1 nm short of the field |

**Reading it:**

1. **The march is right when it is given the right glide ratio.** Replayed at the ratio
   X-Plane flew, the radial along the flown track was 5.93 nm against 5.90 nm flown. The
   replay uses the logged inputs and the same tiles. The ring's shape comes from terrain
   and wind: it is shortest to the south-east, over the Solomon Hills, and longest
   downwind to the north-west.
2. **The published ring overstated reach by 51 %, and KSMX was listed when it was not
   reachable.** Both come from the configured ratio, the Cirrus POH's 8.8:1, against the
   5.99:1 X-Plane's SR22 model glides with a windmilling prop at 95 KIAS. This is FHA row
   GLD-2 mechanism (a), "a glide ratio ... entered too high", seen on the bench: the ring
   is only as good as the number the builder enters. Whether a margin should be applied
   is GLIDE-ALRT's question (brief section 8). This run does not answer it.
3. **The turn toward the field removed the ring for 33 s.** That is the bank time plus
   WIND2's 5 s settle, as ruled on AER-8468. This was an 82 deg turn at X-Plane's autopilot
   bank (up to 17 deg). A 180 deg turn at that rate would take about twice as long. Given
   this number, Bill reversed the rule on 2026-12-20 (card a2bee612 on AER-8478): in a turn
   the ring and the list stay up on WIND2's held wind, marked as held. The change is the
   BACKLOG row GLIDE-WIND.

`run3/report.md` and `run3/report.json` hold the analysis (`kit/analyze.py`).
`run3/bus.csv.gz` is every `GLD*` key and every input, twice a second, with flags, and
X-Plane's own state alongside. `run3/truth.jsonl.gz` is the xplane-bench truth log.
`run3/marks.jsonl` has the cut, turn, turned and ARRIVAL marks, with the bus and the truth
at each.

## What went wrong, and what it does not affect

- **Run 1 (`095d22ae4492`): error before launch.** The profile's start fix, SMX, is not in
  X-Plane's 2611 data. It now starts 2 nm before PAMJI, 8.4 nm south-east of KSMX.
- **Run 2 (`7f79b4747a89`): aborted at 10:31:13Z by the low-airspeed guard (78 KIAS).**
  The kit's speed loop targeted the POH's 88 KIAS with no damping. It swung 95 to 78 KIAS
  at 3,480 ft above the terrain, before ARRIVAL, so run 2 has no result.
  `run2/events.log` and `run2/session.json` are kept. The kit now targets 95 KIAS, sets
  `IAS.Vg` = 95 on the private gateway so the march flies the same speed, and damps the
  loop on the airspeed trend.
- **Run 3: aborted 66 s after ARRIVAL, below 500 ft MSL.** The engine restarted
  (2,260 rpm), but the aircraft kept descending at about 1,300 fpm and did not climb. The
  likely cause is that X-Plane's `sim/autopilot/alt_vs` command toggles: the kit's second
  `alt_vs`, sent while VS was already engaged, switched VS off. This was not checked
  further. It cost the second glide cycle, not the first: every number above comes from
  before ARRIVAL.

Not claimed: a second, independent glide; any track other than 304 true; a 180 deg turn.

## How it flies

The session is an xplane-bench external-controller session (`controller: {kind:
external}`), AFC8b's kind. X-Plane's autopilot is left off and the throttle hold is
released. `kit/glide_fly.py` on the Beelink flies through X-Plane's own autopilot with UDP
DREF and CMND packets: the heading bug, ALT hold, VS mode with the descent rate trimmed
for 95 KIAS, the engine failure, and the throttle.

The cycle:
- cruise 30 s;
- turn right 90 deg and fly 30 s straight under power;
- engine failed, glide 45 s straight;
- turn toward KSMX;
- hold that true track until 1,000 ft above the terrain (the plugin's own tiles), the
  ARRIVAL mark;
- power.

A second fixgw, private to this run, runs the branch from a `git archive`. It has compute
and glide on, reads X-Plane over RREF, sends nothing to the sim, and uses netfix 3593 and
udp_in 49034. It adds `TALT`, `OAT` and the sim's altimeter setting as `BARO`, because
nothing on the bench writes `OAT` and `DALT` would be stale without them. `glide.yaml`
sets 8.8:1, a 1,000 ft arrival height and a 25 deg bank. The march's speed `IAS.Vg` is
95 KIAS.

## To run it (inside the 23:00-06:00 Central window, live in the agent container)

```sh
git archive <rev> src > fgw-br.tar; git rev-parse --short <rev> > REV-br
tar -cf - glide_fly.py fake_xplane.py prep.sh session.sh analyze.py ringdump.py config fgw-br.tar REV-br | \
  ssh pyefis@10.110.10.241 'mkdir -p ~/bench-scratch/aer8478 && cd ~/bench-scratch/aer8478 && tar -xf - && sh prep.sh 10.110.10.167 49000'
cd kit && KEY=<beelink key> sh orchestrate.sh run1   # submit, hold, start the kit, release, follow, fetch
ssh pyefis@10.110.10.241 'cd ~/bench-scratch/aer8478 && ~/pyefis-venv/bin/python analyze.py && ~/pyefis-venv/bin/python ringdump.py'
python3 figure.py <run dir>                          # with report.json and rings.json fetched into it
```

The orchestrator holds `XPBENCH_TOKEN`, because the bench service admits only the QNAP.
`kit/fake_xplane.py --fast 3` on loopback dry-runs the kit; that checks the kit only, not
X-Plane.
