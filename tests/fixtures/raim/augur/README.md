# AUGUR golden fixtures (RAIM2, AER-6756)

Outage windows derived from EUROCONTROL AUGUR RAIM outage predictions
(https://augur.eurocontrol.int), used by `tests/raim/test_raim_golden_augur.py`. Only the
derived windows are kept: location, outage start and end, and the settings. The raw API
responses are not in this repository. Each JSON file carries the attribution in its header.

| File | What it is |
|---|---|
| `augur_2026-11-28.json` | 2026-11-28 00:00Z to 12-01 00:00Z, no NANU in force, masks 10 and 12.5 deg |
| `augur_2026-11-22.json` | 2026-11-22 10:00Z to 11-25 00:00Z, NANU 2026103 (PRN 21 unusable UFN) in force, masks 10 and 12.5 deg |
| `2026_almanac.yuma.week0399.061440.txt` | CelesTrak YUMA almanac for the 2026-11-28 run. It parses identically to the almanac AUGUR reported for that run |
| `2026_almanac.yuma.week0398.061440.txt` | CelesTrak YUMA almanac for the 2026-11-22 run. AUGUR no longer serves the almanac it used; the results agree to within three outages on each of the four CelesTrak almanacs of GPS week 398 that span the run |

Both runs: the same 60 AUGUR locations (every 80th entry of its location list, including those
with no outage), receiver TSO-C129 fault detection with SA on, no baro aiding, RNP 0.3 (HAL
555.6 m), altitude 0. At a 5 deg mask neither AUGUR nor RAIM2 predicts any outage on these
dates, so 10 and 12.5 deg are used. Almanacs: `https://celestrak.org/GPS/almanac/Yuma/2026/`.

## Regenerating

The raw responses and scripts are in the AVIONICS agent workspace (`raim2-notes/`). With an
AUGUR REST account in `AUGUR_USER`/`AUGUR_PASS`:

```
python3 augur_compare.py       # status, almanac, locations
python3 augur_stress.py        # 2026-11-28 run, masks 10 and 12.5
python3 augur_nanu2026.py      # 2026-11-22 run, masks 10 and 12.5
python3 golden_fixtures.py <fix-gateway>/tests/fixtures/raim/augur
python3 golden_margin.py       # the caps' measured values and the mask-margin trial
```

AUGUR answers a past date from its cached run for that date, so a rerun returns the same
outages only while AUGUR keeps that run.
