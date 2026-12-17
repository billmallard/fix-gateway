# AUD0e on the bench Tessera: the AUX input, pressed on the real panel (AER-8182)

Gateway only: X-Plane has no AUX input (`doc/audio_panel_keys.md` 2.8), so
the audio plugin ran with `mixer: none` (`AUDPATH` 0 NONE) and nothing went to
the sim. The DoD's "lamps and readouts on the bench Tessera" is judged as AUD2
judged it (`aer-7458-aud2-bench`): each press is the firmware's own
`AD_PRESS`, and each lamp is the shipped page drawn by the branch's own `Page`
code from the bench bus at that moment.

## Run 2: 20 of 20 cases pass

2026-12-15 16:17:45 to 16:18:07 UTC, the Beelink. Its own fixgw ran this
branch at `77fb5a29` (`run2/FGW_SHA`), staged with `bench-deploy.sh --ref
fix-gateway=aer-8182/aud0e-aux-input`; the installed `tessera/audio.yaml` and
`database/audio_panel.yaml` were byte-identical to the branch's (`cmp`). The
panel was the bench's GUITION board on Tessera 1.2.12. The bench's aircraft
profile sets `h: 2` (pilot and copilot). Result in `run2/steps.jsonl` and
`run2/aud0e.out`.

| Seat, view | Key | `AUDCMD` the press wrote | Bus after | The key then shows |
|---|---|---|---|---|
| start | | | `AUDAUXDUCK` 12, `AUD1AUX` and `AUD2AUX` false, both `AUXV` -12 | AUX OFF on key 11, MENU on key 18 |
| 1, LISTEN | AUX, three times | `AUX 1 ON`, `AUX 1 OFF`, `AUX 1 ON` | `AUD1AUX` true, false, true | AUX ON, OFF, ON |
| 1 | MODE (showing ALL) | `MODE ISO` | `AUDMODE` 1, `AUD2COM1` false (the preset), `AUD1AUX` still true | MODE ISO; AUX still ON |
| 2 | SEAT, then AUX | `AUX 2 ON` | `AUD2AUX` true, `AUD1AUX` true | COPILOT; AUX OFF, then ON |
| 1, LEVELS | SHOW | nothing | | AUX LEVEL -12 dB on key 16 |
| 1 | AUX LEVEL -, +, + (keys 17, 18, 18) | `AUXSTEP 1 -2`, `+2`, `+2` | `AUD1AUXV` -14, -12, -10; `AUD2AUXV` unmoved | AUX LEVEL -14, -12, -10 dB; key 18 reads + |
| 1, LISTEN | SHOW, then AUX | `AUX 1 OFF` | `AUD1AUX` false | MENU back on key 18; AUX OFF |

Every press that should write wrote exactly one `AUDCMD` line, 1 to 3 ms after
its `AD_PRESS`, and every case checked that `SYSMENU` did not pulse: key 18 on
the levels view wrote `AUXSTEP`, never the menu.

![After C (AUX on at seat 1), G (AUX on at seat 2, after MODE ISO), K (AUX LEVEL -), M (AUX LEVEL + twice)](run2/bench_steps.png)

Left to right, top to bottom: after cases C, G, K and M, drawn by the
firmware's own renderer from `run2/layouts/` with the seven-page rail (the
steps in `doc/plugins/images/tessera/README.md`, "The audio page").

## Run 1: a driver error, kept as the record

Run 1 (2026-12-15 16:15 UTC, same SHA) passed 18 of 23. The driver assumed
the shipped `h` = 4; the bench profile sets 2. So the panel's SEAT key went
1, 2, 1, as it should, while the driver believed it was at seat 3: its "seat
3 AUX ON" press, against the pilot's lit AUX, correctly wrote `AUX 1 OFF`, and
the seat 3 and 4 keys were never on the bus. Run 2's driver reads `h` from the
bench's preferences. Run 1's files are in `run1/` unchanged.

## How it was run

- `session.sh start`, under the bench lock: back up the live
  `connections/tessera.yaml`, `connections/audio.yaml` and `audio_state.json`;
  `edit_config.py` cuts the rail to the AUDIO page alone (no script can tap
  the rail) and sets `mixer: none`; remove `audio_state.json`, so the plugin
  starts from first boot. Restart fixgw and start `aud0e.py` detached.
- `aud0e.py <dir>` presses keys with `AD_PRESS <id>` written to `/dev/tessera`
  from a second writer, logs the bus over netfix (port 3490) to `bus.jsonl`,
  and each case to `steps.jsonl` with its layout in `layouts/`.
- `session.sh stop`: restore each file from the backup (`cmp` clean for both
  connection files; `audio_state.json` differs only in `seq`, 160 to 161,
  because the restarted plugin moves it on), restart fixgw. The bench's fixgw
  was then returned to `dev` with `bench-deploy.sh --restore=fix-gateway`.

## Not covered

- **The glass itself.** The panel has no screenshot; the lamps are the page
  drawn from the logged bus by the code the plugin runs.
- **Seats 3 to 8.** The bench profile has two seats. The passenger cases are in
  `tests/plugins/tessera/test_tessera_audio.py` on the shipped `h` = 4.
- **The duck and any audio.** No mixer applies `aux_level` yet (ICOM2b), and
  X-Plane has no AUX input. The duck rule is covered by the unit tests in
  `tests/plugins/audio/test_panel.py`.
