# XPDR2 bench run: the Tessera XPDR view driving X-Plane 12 (AER-8475)

xplane-bench session `97fcb5931592`, flown 2026-12-20 01:09-01:15Z (2026-12-19 in daylight
Central, on Bill's approval), SR22, V27 3 nm before HENER at 7,000 ft, the external-controller
kind. The cases ran 01:10:37-01:11:16Z in the paused hold after placement (driver phase
`holding`). Nobody released the hold, so the driver recorded the session `aborted` after 300 s,
as the profile says it will. It ran fix-gateway `e3f6b7fe`. Its `src/` tree, `df74338e`, is the
same as that of `f05a33ff` on this branch, the commit that holds the kit.

**Layout at the time.** The run had the 18 keys as the second view of the NAV page,
opened by NAV key 13 (case V), so its frames read NAV in the header. Bill then moved them to
the rail's first slot as `config/tessera/xpdr.yaml` (2026-12-20, AER-8519). The keys, their
ids and `page.py` are unchanged by the move, so every case below holds on the new page. Case V
has no counterpart there: the page is the first one, so the panel opens on it.

## Results (`run1-97fcb5931592/steps.jsonl`): 16 PASS, 1 not testable in the hold

Each case is a key press on the Tessera panel. It is judged first on X-Plane's own datarefs,
which the kit reads over RREF on its own socket (`truth.jsonl`), then on the private gateway's
bus (`bus.jsonl.gz`), then on the layout the plugin pushed to the panel (`layouts.jsonl.gz`,
every accepted layout).

| Case | On the panel | X-Plane | Page | |
|---|---|---|---|---|
| 0, 0b | | answering, 1200 ALT | NAV key 13 shows 1200 | PASS |
| V | NAV key 13 | | the XPDR view | PASS |
| A | 4, 5, 2, then 1 | 1200 to 4521, nothing sent before the fourth digit, then one `1 CODE 4521` | `452-` ENTER CODE in cyan, then 4521 CODE SENT, then 4521 | PASS |
| B | 7, 7, 0, 0 | 4521 to 7700 directly, one `2 CODE 7700` | 7700 red, EMERG | PASS |
| C | 1, 2, CLR, long press on CLR | stays 7700, nothing sent | `1---`, then 7700 EMERG again | PASS |
| D | 1, 2, 0, 0 | 7700 to 1200 directly, one `3 CODE 1200` | 1200 | PASS |
| E | 5, then nothing | nothing sent | `5---`, then 1200 after 9.77 s (10 s from the press) | PASS |
| F, G, H | STBY, ON, ALT | the mode follows each press | that key lit ACTIVE, the others MODE; key 17 names the mode | PASS |
| I | (none) | `transponder_light` 0.0 for the whole case | key 17 ALT, ring dark | not testable in the hold, see below |
| J | IDENT | `transponder_id` on | IDENT lit, ON | PASS |
| K | 3, then VFR | 1202, the kit's `vfr_code` | the digit dropped; 1202 | PASS |
| L | (`rel_xpndr` 6, then 0, from the kit's socket) | failed, then working | dashes and NO DATA, then the report again | PASS |
| R | | the transponder put back (1200, ALT) | | PASS |

X-Plane's code moved exactly once per entry (`truth.jsonl`: 1200, 4521, 7700, 1200), never
through another code: the whole-code send works on the sim.

**Case I is not a fault of the view.** X-Plane's reply light blinked twice at 01:10:38Z, before the
cases, while the sim was still settling. From 01:10:39.5Z to the end of the session it read 0.0:
the sim was paused, so no interrogation, so no reply. `XPDRREPLY` was False with clean flags
throughout. All 32 layouts with key 17 drew the ring dark, matching the sim's light every time.
The case expected a lit ring, which a paused sim cannot produce. What carries the lit ring
instead:
- X-Plane's light lighting `XPDRREPLY` on a flying sim: XPDR1's case G (session `576e06e7e514`,
  81 of 300 samples lit, `doc/evidence/aer-8407-xpdr1-bench/`);
- `XPDRREPLY` lighting the ring: `test_the_reply_ring_follows_xpdrreply`, and both dry runs
  against `kit/fake_xplane.py`;
- the lit ring as drawn: `doc/plugins/images/tessera/xpdr_states.png`.

The step from X-Plane's light to the ring on one live, unpaused sim is the one link not shown here.

## Frames

Six layouts the plugin pushed during the run, drawn by the panel firmware's own renderer
(`run1-97fcb5931592/frames/run.txt`, the JSON beside it, and the commands in `doc/plugins/images/tessera/README.md`).
Left to right, top to bottom:
1. `452-`, three digits entered;
2. 4521 sent, before X-Plane reported it;
3. 7700 EMERG;
4. STBY active;
5. IDENT active;
6. X-Plane's transponder failed.

![Six layouts from the run](run1-97fcb5931592/frames/run1_frames.png)

## How it was run

`kit/` (built on XPDR1's kit) ran a private gateway on the Beelink beside the bench's own: netfix
on 3597, `udp_in` 49041, `compute` (`xpdr_special` alone), the `xplane` plugin's `xpdr` adapter
alone with `vfr_code: 1202`, and the branch's Tessera plugin on the shipped `nav.yaml`. The Tessera
plugin's port was a pty held by `xpdr2.py`'s scripted panel (`tests/plugins/tessera/panel.py`,
the firmware's protocol). The bench's own fixgw, pyEfis and real panel were not touched.
`sim_follow.py` ran `session.sh start` when the session flew and `stop` at its end. Before
submitting, the kit ran 16 of 16 against `kit/fake_xplane.py`, locally and on the Beelink.

## Not covered

- **The real panel.** The presses came from the scripted panel; the pixels are the firmware
  renderer's, from the layouts this run pushed.
- **A long press by a finger on the bench panel.** It rests on tessera-deck `ui.cpp`
  `build_keys`, which reports a hold only on a key whose layout says `hold`, as CLR's does.
- **The lit reply ring on an unpaused sim** (case I, above).
