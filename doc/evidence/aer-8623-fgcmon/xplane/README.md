# FGCMON on the X-Plane bench (AER-8623, fix-gateway#621)

The guidance computer's monitors in the X-Plane SR22, with ArduPlane 4.7.2 SITL
as the inner loop (the AFC8b kit), and their CAS lines on the bench's own glass.
Two things are judged:

1. **No nuisance trips** (Bill's note on the D5 card, 2026-12-22): at least
   30 minutes of coupled flight in wind and turbulence over HDG, VS, ALT and
   NAV, with every monitor verdict and every AP line on CAS logged. A healthy
   run has none. A trip comes back to Bill on a card, never as a quiet retune.
2. **The CAS lines from planted faults** (the definition of done): AP
   MISCOMPARE, AP MISTRACK and AP LIMIT, each from a bias added to an EFIS key
   as X-Plane's value is written. ArduPlane reads X-Plane on its own port and
   never sees the plant.

## The kit

| File | What it is |
|---|---|
| `session.py` | SITLNAV1's session (`doc/evidence/aer-8624-sitlnav1/session.py`) plus: the CAS plugin with the shipped catalogue; netfix on 127.0.0.1:3490, the bench pyEfis's `FixPort`, so the glass draws this gateway while the bench gateway is stopped; the plant hook (`BIAS`, on `database.plugin_write`); the weather writes and their RREF read-back; the trip watcher; taps on the glass's CAS tab (`xdotool`) and frames (`ffmpeg x11grab`) |
| `orchestrate.sh`, `profile.yaml` | The session from the container (it holds `XPBENCH_TOKEN`): submit, wait for the hold, stop the bench gateway, start SITL and the private gateway on the Beelink, release, GO, follow, collect, start the bench gateway again |
| `fake_xplane.py`, `dry.sh` | The rehearsal on the Beelink against a stand-in X-Plane that does not fly (`--no-manoeuvres`: the soak only waits). It proves the plumbing, the plants and the glass, not the monitors in turbulence |
| `analyse.py` | The results table from a run directory |

The sequence and every limit are in `session.py`'s docstring. The air start is
6 nm before RZS at 10,000 ft. The lowest the sequence flies is 9,000 ft, above
every peak within reach (Mt Pinos is 8,831 ft). Wind is 270/15 and X-Plane's
region turbulence is 0.3 on all 13 layers, re-written every 60 s.

**The tree it flies.** NAV is SITLNAV1's (fix-gateway#651, a draft), not on
`dev`. To soak NAV, the session flies a tree made for it alone: this branch
merged with `aer-8624/sitlnav1` at `9b06e8ae`. The merge conflicted in
`guidance/computer.py`, in four places where both sides added fields beside
each other. The resolution keeps both, and puts `lat_arm` before the verdicts
in the published state tuple, because SITLNAV1 reads it at index 10. On that
tree, `tests/plugins/guidance` and `tests/plugins/cas` passed (191), and so did
the monitor sequence on the stand-in.

## Running it

```sh
# the session tree, on the Beelink
git archive <tree> | ssh pyefis@10.110.10.241 'mkdir -p ~/bench-scratch/AER-8623/fgw && tar -x -C ~/bench-scratch/AER-8623/fgw'
# the rehearsal, under the bench lock
ssh pyefis@10.110.10.241 'cd ~/bench-scratch/AER-8623 && RUN=dry2 flock -w 300 /tmp/pyefis-bench.lock sh fgw/doc/evidence/aer-8623-fgcmon/xplane/dry.sh'
# the session, from the container
OUTD=$PWD/xp1 KEY=<beelink key> sh orchestrate.sh xp1
python3 analyse.py xp1 > xp1/results.md
```

## The rehearsal (`dry2`, 2026-12-22 03:30Z)

Every step passed: the weather written and read back (region turbulence 0.30,
wind 7.72 m/s from 270), no trip in a 30 s wait, AP MISCOMPARE in 2.21 s,
AP MISTRACK in 5.23 s ("VS mistrack: climbing the wrong way"), AP LIMIT in
2.21 s with an AUTO disengage, the inner loop released and the heartbeat held
for 2 s, cleared by DISC, with the heartbeat running again. Each line was on
the glass's CAS tab. The first rehearsal found that VS refuses 0 fpm ("VS
refused: no vertical speed set"), so the mistrack plant now runs in a
-300 fpm descent and reads as climbing the wrong way.
