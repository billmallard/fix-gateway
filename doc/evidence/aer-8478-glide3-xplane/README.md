# GLIDE3 on X-Plane: the glide plugin's ring against an engine-out glide (AER-8478)

**Status: the kit is built and dry-run; the X-Plane session is not flown yet.**
This README is completed with the results when it is.

What the session shows, for the definition of done of fix-gateway#614:

1. **The radial along the flown track.** An engine-out glide in X-Plane's SR22, with a
   turn toward KSMX. The prediction is the plugin's ring right after the turn,
   interpolated at the flown true track. The flown value is where the aircraft actually
   reached the arrival height above the terrain.
2. **The same radial replayed at X-Plane's own glide ratio.** This tells the plugin's
   arithmetic apart from the POH ratio it was given.
3. **How long the ring is absent through the turn toward the field.** Bill, AER-8468:
   no ring on a bad wind, and the number comes to him before any change to the rule.
4. **KSMX on the list:** its predicted arrival height against the height X-Plane flew
   over the field.

## How it flies

The session is an xplane-bench external-controller session (`controller: {kind:
external}`), AFC8b's kind. X-Plane's autopilot is left off and the throttle hold is
released. `kit/glide_fly.py` on the Beelink flies through X-Plane's own autopilot with
UDP DREF and CMND packets: the heading bug, ALT hold, VS mode with the descent rate
trimmed for 88 KIAS, the engine failure `rel_engfai0`, and the throttle. The profile
gives only the air start: 8 nm before SMX on the KSBA-SMX course, at 9,000 ft. The wind
is set to 120 true at 15 kt.

One cycle runs like this:
- cruise 30 s;
- turn right 90 deg and fly 30 s straight, under power;
- engine failed, glide 45 s straight at 88 KIAS;
- turn toward KSMX;
- hold that true track until the height above the terrain (the plugin's own tiles) is
  1,000 ft, the ARRIVAL mark;
- power back, and climb in a spiral round the field to 9,000 ft.

The cycle repeats while 14 minutes or more of the session remain.

A second fixgw, private to this run, runs the GLIDE3 branch from a `git archive`. It
has compute and glide on, reads X-Plane over RREF, sends nothing to the sim, and uses
netfix 3593 and udp_in 49034. It does not touch the bench's own gateway, pyEfis or the
display.

Its config differs from stock in two ways:
- The xplane connection adds `TALT`, `OAT` and the sim's altimeter setting as `BARO`.
  Nothing on the bench writes `OAT`, so without them `DALT` would be stale.
- `glide.yaml` holds the Cirrus SR22 POH numbers: 88 KIAS (`IAS.Vg`), 8.8:1, a 1,000 ft
  arrival height and a 25 deg bank. They are not X-Plane's measured numbers; the
  analysis measures X-Plane's ratio and replays the march with it.

## Dry run (fake X-Plane on loopback, 3x sink): checks the kit only

On 2026-12-19, `kit/fake_xplane.py --fast 3` (a toy flight model, not X-Plane) ran
through a full cycle: cut, turn, turned, glide, ARRIVAL, power, climb. The private
gateway published the ring and the list from the bench's own packs throughout, with
`GLDSTAT` 0 on the straight legs and NO WIND (8) in the turns. `analyze.py` on that
log gave:
- a measured glide ratio of 3.14, the fake's;
- a replay at 3.14 of 1.707 nm against 1.707 nm flown;
- the ring absent for 47.5 s through a turn banked for 42.8 s.

None of this is evidence about X-Plane.

## To run it (inside the 23:00-06:00 Central window)

```sh
# kit staged on the Beelink: ~/bench-scratch/aer8478 (prep.sh 10.110.10.167 49000 done)
cd doc/evidence/aer-8478-glide3-xplane/kit
KEY=<beelink key> sh orchestrate.sh run1      # submit, hold, start the kit, release, follow, fetch
ssh pyefis@10.110.10.241 'cd ~/bench-scratch/aer8478 && ~/pyefis-venv/bin/python analyze.py'
```

The orchestrator holds `XPBENCH_TOKEN` and runs in the agent container, because the
bench service admits only the QNAP. To re-stage after a branch change:

```sh
git archive <rev> src > fgw-br.tar; git rev-parse --short <rev> > REV-br
tar -cf - glide_fly.py fake_xplane.py prep.sh session.sh analyze.py config fgw-br.tar REV-br | \
  ssh pyefis@10.110.10.241 'cd ~/bench-scratch/aer8478 && tar -xf - && sh prep.sh 10.110.10.167 49000'
```
