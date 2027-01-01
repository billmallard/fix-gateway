# NOLEG1 (AER-8255, fix-gateway#578): the HSI with GPS selected and no active leg

Beelink bench, 2026-12-16 15:59 UTC. Two private gateways side by side, this
branch (51fb6e8b) and dev (e71d43ac), each with its own pyEfis (dev fcab95d4,
the bench's own panel config) on its own Xvfb. The live fixgw, pyefis.service,
display :0 and the bench lock were not touched.

Each gateway runs compute, flightplan, netfix and CAS only. The flight plan is
the bench's KHKY-KMYR (9 waypoints), restored from its `flightplan_state.json`
with no leg active: the state a gateway restart leaves when the plan was never
activated. `drive.py` writes position (near KHKY), heading 150 and GS 110 over
netfix twice a second. **There is no X-Plane on this run**: X-Plane runs only
in the 05:00-12:00 UTC sim window. The external navigator rows stand in for
what X-Plane's FMS sends with no leg (course 0, deviation 0, TO/FROM 0) and
with one.

`hsi-dev-vs-branch.png`: HSI crops at 1:1, dev on the left, branch on the
right. One row per state:

1. NAVSRC 2 (GPS), GPSSRC 0 (internal plan), plan loaded, no leg active.
   Dev: needle at 000, CRS 000. Branch: NAV flag, no needle, CRS `---`.
2. After `FPLCMD 1 ACT 2` (KHKY -> PEDEE): both show the live 140 needle.
3. GPSSRC 1 (external), EXTCRS 0, EXTCDI 0, EXTTF 0. Dev: needle at 000.
   Branch: NAV flag.
4. External with a leg (EXTCRS 123, EXTCDI 0.2, EXTTF 1): both show the live needle.

`drive.log` holds each gateway's key reads for every state (flags field is
`aobfs`: `00010` is failed). `1-noleg-dev.png` / `1-noleg-br.png` are the
full frames of state 1.

To regenerate, from a fix-gateway checkout with the branch and dev fetched,
and pyEfis dev in `$PE`:

```sh
git archive <branch> src > fgw-br.tar;  git rev-parse --short <branch> > REV-br
git archive origin/dev src > fgw-dev.tar; git rev-parse --short origin/dev > REV-dev
git -C $PE archive origin/dev src pyEfis.py > pr.tar; git -C $PE rev-parse --short origin/dev > REV-pr
tar -cf - drive.py prep.sh session.sh preferences.yaml.custom *.tar REV-* | \
  ssh pyefis@10.110.10.241 'mkdir -p ~/bench-scratch/aer8255 && cd ~/bench-scratch/aer8255 && tar -xf - && sh prep.sh'
ssh pyefis@10.110.10.241 'cd ~/bench-scratch/aer8255 && sh session.sh start && ~/pyefis-venv/bin/python drive.py $PWD; sh session.sh stop'
```

The crop is `(460, 640, 800, 1040)` of each 1920x1080 frame.
