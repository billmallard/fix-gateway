# TESSCRS1 on the Beelink: each NAV radio's course from the Tessera (AER-9149)

## Run 2: 7 of 7 pass

Run on 2026-12-27, 16:02:18 to 16:03:55 UTC, with the real Tessera panel.
The Beelink ran fix-gateway at `1a402ed2` (`run2/FGW_SHA`, this branch) and
pyEfis `dev` at `005c7db0` (`run2/PYEFIS_SHA`). That pyEfis has NAVCRS1
(pyEfis#1031): the `nav_radio` CRS box and the `nav1-crs-focus` and
`nav2-crs-focus` buttons on `TSBTN169` and `TSBTN170`. X-Plane was not
running, so the frequencies on the glass show their fail look. The course
does not depend on the receiver.

| Case | Input | Result (`run2/steps.jsonl`) |
|---|---|---|
| 00 | panel status | `Page: NAV`, connected; both CRS keys read 360 (`NAVnCRS` 0) |
| A1 | NAV1 CRS (`AD_PRESS 5`) | `TSBTN169` pulsed; pyEfis brought its Radio tab forward ("focus NAV1CRS: showed the tab holding it", `run2/pyefis_focus.txt`) |
| B11 | knob inner, 1 detent | `NAV1CRS` 0 -> 1; the page key reads 001; `NAV2CRS` stays 0 |
| B12 | knob outer, 1 detent | `NAV1CRS` 1 -> 11; the page key reads 011; `NAV2CRS` stays 0 |
| A2 | NAV2 CRS (`AD_PRESS 11`) | `TSBTN170` pulsed |
| B21 | knob inner, 1 detent | `NAV2CRS` 0 -> 1; the page key reads 001; `NAV1CRS` stays 11 |
| B22 | knob outer, 1 detent | `NAV2CRS` 1 -> 11; the page key reads 011; `NAV1CRS` stays 11 |

![pyEfis's two NAV radios beside the Tessera page's CRS keys at 00, B11, B12, B21 and B22](run2/sequence.png)

Each row: left, a 1:1 crop of the glass at that case (`run2/frames/`, 1920x1080
x11grab), pyEfis's NAV1 and NAV2 radios with the knob's cyan focus box on the
course it holds (at 00 pyEfis still shows its Map tab; the CRS tap brings the
Radio tab forward). Right, the page's two CRS keys, 1:1, as the branch's `Page`
code drew them from the bus at that moment (`run2/layouts/<case>.json`),
rendered by the firmware's own renderer. The panel has no screenshot of its
own. The run logged only the course keys, so the rest of each layout (the
frequencies and idents) was drawn from absent values and is cropped out.

## Run 1: not a result

Run 1 (15:55 UTC) staged the branch and cut the rail, but
another run restarted fixgw by hand at the moment `crs.py` connected, and
netfix refused it. Nothing was checked. Run 2 holds the bench lock from the
rail cut through the last check.

## How it is run

`sh session.sh start; sh session.sh stop` on the Beelink, from a directory
holding `session.sh`, `crs.py`, `pages.py` and maos-workspace's
`bench-deploy.sh`.

- `start` refuses a sibling issue's staging claim, stages this branch with
  `bench-deploy.sh --ref fix-gateway=aer-9149/tessera-nav-crs` and checks the
  live `tessera/nav.yaml` is the branch's. Then, under one hold of the bench
  lock, it backs up the live `connections/tessera.yaml`, cuts its rail to the
  NAV page alone (`pages.py`; no script can tap the rail), restarts fixgw and
  pyEfis, and runs `crs.py`.
- `crs.py` presses each row's CRS key with the firmware's `AD_PRESS`, written
  to `/dev/tessera`, and turns the knob with `ENC3` (inner) and `ENC4` (outer)
  over netfix, as the Knobster writes them. Every change of the course keys,
  `COURSE`, `NAVSRC`, the two focus keys and the knob keys goes to
  `run2/bus.jsonl`.
- `stop` restores `tessera.yaml` (with `cmp`) and runs
  `bench-deploy.sh --restore=fix-gateway`: fixgw back on `dev` (`47e86bb9`),
  seven pages on the rail (`run2/session.log`).
