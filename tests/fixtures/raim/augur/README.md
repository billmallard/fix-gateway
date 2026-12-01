# AUGUR golden fixtures (RAIM2, AER-6756)

Outage predictions from EUROCONTROL AUGUR (`https://augur.eurocontrol.int/api/v1/outage/`),
used by `tests/raim/test_raim_golden_augur.py`. AUGUR outputs are EUROCONTROL's; they are
kept here only as test references.

| File | What it is |
|---|---|
| `augur_2026-11-28.json` | AUGUR run 2026-11-28 00:00Z to 12-01 00:00Z, no NANU in force, masks 10 and 12.5 deg |
| `augur_2026-11-22.json` | AUGUR run 2026-11-22 10:00Z to 11-25 00:00Z, NANU 2026103 (PRN 21 unusable UFN) in force, masks 10 and 12.5 deg |
| `augur_almanac_331_week0399_061440.yuma.txt` | The almanac AUGUR used for the 2026-11-28 run (its `/almanac/` `raw_content`, almanac_file 331) |
| `2026_almanac.yuma.week0398.061440.txt` | CelesTrak YUMA almanac for the 2026-11-22 run. AUGUR used almanac_file 326, which it no longer serves; the same result holds on each of the four CelesTrak almanacs of GPS week 398 that span the run |

Both runs: 60 AUGUR locations (every 80th entry of `/locations/`), FD, RNP APCH 0.3 (HAL 555.6 m),
SA on (`unaware_ON`), no baro aiding. Only locations where AUGUR predicts an outage are kept.
At a 5 deg mask neither AUGUR nor RAIM2 predicts any outage on these dates, so 10 and 12.5 deg are used.

## Regenerating

The raw responses and scripts live in the AVIONICS agent workspace (`raim2-notes/`). With
`AUGUR_USER`/`AUGUR_PASS` set to an AUGUR REST account:

```
python3 augur_compare.py       # status, almanac, locations (augur/*.json)
python3 augur_stress.py        # 2026-11-28 run, masks 10 and 12.5 (augur/stress_mask*.json)
python3 augur_nanu2026.py      # 2026-11-22 run, masks 10 and 12.5 (augur/nanu2026_mask*.json)
python3 golden_fixtures.py <fix-gateway>/tests/fixtures/raim/augur
```

AUGUR answers a past date from its cached run for that date, so a rerun returns the same
outages only while AUGUR keeps that run.
