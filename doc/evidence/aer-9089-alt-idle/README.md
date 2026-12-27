# ALT at idle on ArduPlane SITL: the two outcomes

The speed sequence's `ALT at idle` segment cuts the lever to 0 in `ALT`, and
the speed protection asks for a descent to hold the 35.3 kt minimum. On
SITL's plane the run ends one of two ways, by chance:

| | `disconnected/` | `coupled/` |
|---|---|---|
| CI run | 51974903140 (job 160697936345), green | 51991202136 (job 160765739310), red |
| Base | `dev` at `ac3ace74` plus #770 | `dev` at `4c4b5111` (#770 and #771) |
| Pitch, engaged | -20 to -20.9 deg, past 20 deg for 2 s | -19.6 to -21.8 deg, never past 20 for 2 s |
| What happened | `AP LIMIT: bank 0 deg, pitch -21 deg` at 456.3 s; `ILENG` False, ArduPlane `MANUAL`; nose to -39 deg | still engaged at the end |
| IAS at the end | 36.4 kt (autopilot off) | 28.0 kt |
| Given up in 45 s | 1,385 ft | 684 ft |
| `ALT mistrack` | none | `target not echoed` at 491 s |

Both strips are the same airplane: nose on ArduPlane's -20 deg pitch limit
it glides at 28 kt and 970 fpm, and its 36 kt glide takes about -37 deg. The
guidance computer's envelope monitor trips at 20 deg held for 2 s
(`monitor.ENVELOPE_PITCH_DEG`, `ENVELOPE_S`). The pitch sits on that
boundary, so whether the autopilot disconnects is chance. Before this change
the sequence did not check that the autopilot stayed engaged, and the FMA
stays `ALT` after a disconnect. So the disconnected runs passed every check
but the dip.

In the coupled run, the VS ramp the inner loop sends moves down at the
1,580 fpm asked. The plane sinks at 970. After about 40 s ArduPlane's own
altitude target (`NAV_CONTROLLER_OUTPUT.alt_error`) is more than 20 ft from
the ramp, so `ILVERT` reads `ALT <ft>` and the guidance computer raises the
mistrack. That mistrack is the same limit, seen from the inner loop.

**Not caused by #770 or #771.** CI history over 45 PR and dispatch runs of
this job, 2026-12-25 22:19Z to 2026-12-26 19:10Z: the coupled outcome
appears twice. The first is aer-8974/box3-host-health-b at 01:25Z on
2026-12-26, before either PR. The second is this run. PRs on `dev` with both
#770 and #771 (aer-8979, aer-8982 at 18:28-18:30Z, and aer-9084 at 19:10Z)
were disconnected, and green.

## Files

- `*/speed_alt.csv`: the sequence's strip (`<out>/speed/sitl/speed_alt.csv`).
- `*/keys_alt.csv`: the run's `keys.csv` from the cut to the end, cut by
  `trim_keys.py`, with `ILCMD`, `ILVERT`, `PITCH`, `APENG`, `APMSG` and
  ArduPlane's mode.
- `*/gateway.log`: the run's gateway log, whole.

## Regenerate

```sh
gh api repos/billmallard/fix-gateway/actions/runs/51974903140/artifacts   # sitl-speed
gh api repos/billmallard/fix-gateway/actions/artifacts/<id>/zip > speed.zip
python3 -m zipfile -e speed.zip speed
python3 doc/evidence/aer-9089-alt-idle/trim_keys.py speed/speed/sitl/keys.csv 449 497 > keys_alt.csv
```

(`51991202136` for the coupled run, with the span 450 to 497.)
