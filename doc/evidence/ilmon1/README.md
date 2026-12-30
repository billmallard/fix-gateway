# ILMON1: the wrong-law loss per monitoring tier

Backlog `ILMON1` (fix-gateway#820). The design is `doc/flight_guidance.md` 9.13. APMEAS1's cases
(`doc/evidence/apmeas1/`) on ATTSIM1's fitted SR22 (`tests/sr22_model.py`), re-run per tier
configuration. No simulator session was flown.

```
PYTHONPATH=.:src python3 doc/evidence/ilmon1/tier_loss.py doc/evidence/ilmon1/tier_loss.md
```

From the repository root, about 3,000 flights on 6 processes (`WORKERS`), 25 to 50 minutes. The tables are in `tier_loss.md`.

- **Soft IFR, met:** the provider runs 9.11's bounds and limits (`BOUNDS`, `LIMITS`), as every
  gateway-hosted attitude-level provider does. Every case is flown at four levels of MIL-F-8785C
  vertical turbulence (APMON1's `test_divergence.Turbulent`): calm (one flight), light and
  low-altitude moderate (100 seeds each) and moderate (300). Each height is the 99th percentile of
  twice the loss at the worst level, the largest over the cases it covers, up to the next 100 ft
  (Safety and Compliance's H5 on fix-gateway#850). The worst of N seeds is not a bound.
- **Soft IFR, not met:** the provider's bounds and limits taken out, in calm air. A cost, not a
  minimum: such a provider is refused at attitude level, so no height is given.
- **Hard IFR** is not run: the second lane is CERT13's and is not modelled.

Each case counts from the first `AP MISTRACK` (APMON1's caution, fix-gateway#847) or release,
whichever comes first, not from a pilot's scan. Then AC 23-17C's delay for the regime (3 s cruise
and descent, 1 s approach and manoeuvring), the fault flying on, and a 0.25 g pull-out. LVL has the
guidance computer's air-data check out, as Safety and Compliance planned on in 9.11. A flight with
no cue is cut 60 s after the law goes wrong.

Twice the loss is AC 25.1329-1C para 101b(4)(d)4(bb)'s rule, a transport rule taken for scale.
