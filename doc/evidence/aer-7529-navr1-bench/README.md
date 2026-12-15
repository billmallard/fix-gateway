# NAVR1 bench run: X-Plane as the NAV radio (AER-7529)

X-Plane session `4779038d6c7f`, flown 2026-12-08 05:00-05:16Z on the sim bench
(xplane-bench, V27 from 3 nm before HENER at 7,000 ft, the autopilot on the GPS
source). Outcome `timeout` (`max_s` 900 reached), which is normal for this profile.

## How it was run

- A private gateway, built from this branch (`git archive` of `3f6e450`), ran on
  the Beelink beside the bench's own. It ran netfix on 3491 and the xplane plugin
  with its NAV adapter alone (`run1/overrides/`), and it wrote nothing to X-Plane
  but NAV1's frequency datarefs and the flip-flop command. The bench's own
  gateway and pyEfis were not touched.
- `sim_follow.py` (maos-workspace `processes/paperclip/scripts/`) ran
  `run1/session.sh start` when the session started flying, and `stop` after it.
- `run1/navr1.py` drove each case.
  - **Truth** is X-Plane's own datarefs, `nav1_frequency_hz`,
    `nav1_standby_frequency_hz` and `nav1_nav_id[0..3]`, read over RREF on the
    script's own UDP socket, outside the system under test (`truth.jsonl`).
  - **The bus** is the private gateway's keys over netfix (`bus.jsonl`, value
    and `aobfs` flags).
  - **Requests** are netfix writes, as a panel makes them. **Sim-side tunes**
    are DREF and CMND packets from the script's own socket.
- Before the session, the same kit ran against a stand-in X-Plane
  (`fake_xplane.py`, not committed), 11/11 locally and 11/11 on the Beelink.

To regenerate: unpack the branch's `src/` as `fgw/src` beside `run1/*`. Arm
`sim_follow.py --sid <id> --dir . --on-start "sh session.sh start" --on-end "sh session.sh stop"`
on the Beelink, then submit `run1/profile.yaml` with `sim-session.sh submit`.

## Results (`run1/steps.jsonl`)

NAV1 at the start: active 108.70, standby 112.35, no station received.
Times are from the request (or the sim-side tune) to X-Plane showing it / the bus showing it.

| Case | What | Sim | Bus | Verdict |
|---|---|---|---|---|
| 0 | X-Plane answering; the bus reports the sim's NAV1 (108.70 / 112.35) | | | PASS |
| A | `NAV1STDFREQSET;113800` over netfix: the sim's standby goes to 113.80 (Gaviota VORTAC) | 0.20 s | 0.20 s | PASS |
| B | `NAVCMD1;1 SWAP`: the sim's NAV1 is 113.80 active, 108.70 standby | 0.20 s | 0.20 s | PASS |
| C | `NAV1ID` reads `GVO`, flags `00000` | | 0.22 s | PASS |
| D | A standby tune made in the sim (114.90) shows on the bus | 0.10 s | 0.10 s | PASS |
| E | An active tune made in the sim (112.40) shows on the bus | 0.10 s | 0.10 s | PASS |
| E2 | `NAV1ID` on 112.40 (Morro Bay): X-Plane received no station there, so the key read empty and `bad` (`00100`) | | | INFO |
| F | A flip-flop pressed in the sim: 114.90 active, 112.40 standby | 0.02 s | 0.02 s | PASS |
| G | `NAV1FREQSET;117950` tunes the sim's active side | 0.10 s | 0.10 s | PASS |
| H | No station on 117.95: `NAV1ID` empty and `bad` (`00100`) | | 0.00 s | PASS |
| I | `NAV1STDFREQSET;108030` (not a channel): refused, logged, the sim did not move | | | PASS |
| J | `NAV1FREQSET` / `NAV1STDFREQSET` restore 108.70 / 112.35 | 0.14 s | 0.14 s | PASS |

11 PASS, 0 FAIL, 1 INFO.

- The units held on the running sim. `nav1_frequency_hz` counts 10 Hz (10870 is
  108.70 MHz), so `frequency_scale: 10` is right. `nav1_nav_id` spells the ident
  one byte per element.
- `gateway.log` has the refusal of case I. It also has one `recv error (Bad file
  descriptor)` at 05:16:49, which is the socket closed by the stop hook.

## Not covered

- The ident when X-Plane receives a station that is then lost while still tuned
  (E2 and H cover a frequency with no station, not a fade).
- NAV2: the adapter keeps it, but only NAV1 was driven. The unit tests cover both radios.
- The SDR VOR on a real dongle.
