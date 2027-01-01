# FIXLATCH1 evidence (AER-8976, fix-gateway#714, #738)

On the Beelink on 2026-12-25, a display-performance feed wrote `GPS_FIX_TYPE` 3
onto the bench gateway and stopped. Hours later X-Plane, which sends no fix
type, filled position slot 1. The position select failed the leftover value,
and the flight plan engine read it as a receiver that went silent. NAV was
refused: "no GPS guidance". fix-gateway#738 changed that. This kit shows the
same order of events on the Beelink, before and after #738.

## The kit

| File | What it is |
|---|---|
| `session.py` | SITLNAV1's session (`doc/evidence/aer-8624-sitlnav1/session.py`) with two changes. The private gateway also runs the shipped position select, taken from the tree's `connections/compute.yaml`, so X-Plane's position reaches `LAT`/`LONG` through slot 1 as on the bench. With `FIXLATCH_STRAY=1`, every plugin but X-Plane's starts first. Then `GPS_FIX_TYPE` 3 is written once by no position source, 3 s of silence pass (its tol is 2 s), and only then does the X-Plane plugin start. |
| `run.sh` | SITLNAV1's Beelink dry run (`dry.sh`): the stand-in X-Plane (`fake_xplane.py`, no fix type), AFC8b's patched SITL as the inner loop, and the private gateway built from the tree under test. It stops the bench gateway and starts it again on exit, so run it under the bench lock, outside the sim window, with `~/sitlbench/hold` touched. |

The sequence after the stray write: AP, ALT, a plan 1 nm right of the
airplane, `ACT 2`, HDG, then NAV pressed over netfix (`APCMD`). The run ends
at the NAV step. The stand-in X-Plane does not respond to the controls, so this
shows whether NAV has guidance to arm on, not a flown leg.

```sh
cd ~/bench-scratch/AER-8976          # kit/fgw: this tree; pre/fgw: dev at 11a4d997
touch ~/sitlbench/hold
flock -w 300 /tmp/pyefis-bench.lock sh kit/fgw/doc/evidence/aer-8976-fixlatch1/run.sh pre ~/bench-scratch/AER-8976/pre/fgw
flock -w 300 /tmp/pyefis-bench.lock sh kit/fgw/doc/evidence/aer-8976-fixlatch1/run.sh fix ~/bench-scratch/AER-8976/kit/fgw
rm ~/sitlbench/hold
```

## Result (2026-12-26, Beelink)

| | `run-pre/`: dev at 11a4d997, before #738 | `run-fix/`: dev at e7e97343, with #738 |
|---|---|---|
| after the silence | `GPS_FIX_TYPE` 3, old, written | the same |
| slot 1 taken (`POSUSED` 1) | `GPS_FIX_TYPE` 3, flags old and **failed** (`01010`) | `GPS_FIX_TYPE` 3, old only (`01000`): withdrawn, no slot wrote it |
| `GPSCRS`, `XTRACK` after `ACT 2` | **failed** (`00010`), 0.0 | 348.0 deg and -1.00 nm, valid |
| NAV pressed from HDG | **"NAV refused: no GPS guidance"**, nothing armed | armed: `APLATARM` GPS |
| `STEP NAV arms from HDG` | FAILED | ok |

The netfix readouts in the table come from `run.sh`'s console lines:

```
pre  SLOT TAKEN: @rPOSUSED;1;00000  @rGPS_FIX_TYPE;3;01010
pre  AT NAV:     @rGPSCRS;0.0;00010  @rXTRACK;0.0;00010  @rAPLATARM;;00000
fix  SLOT TAKEN: @rPOSUSED;1;00000  @rGPS_FIX_TYPE;3;01000
fix  AT NAV:     @rGPSCRS;348.0000000000144;00000  @rXTRACK;-1.0000203655535247;00000  @rAPLATARM;GPS;00000
```

`run-pre/keys_fixlatch.csv` shows `APMSG` "NAV refused: no GPS guidance" at
162.05 s, the press. The pre tree predates the "GPS fix lost" wording.

**`run-pre-first/` is a failed baseline, kept on purpose.** The first version
of the kit wrote the stray value before any plugin started. The engine was
not listening yet, its old latch never saw the write, and NAV armed on the
pre-fix tree too. A baseline that did not fail proves nothing. The stray write
was moved to after the engine starts, as on the bench, and `run-pre/` then
failed as the bench did.

## Files

Each run directory holds `session.out` (the session's console),
`session.log`, `summary.json` (the steps), and `keys_fixlatch.csv`. That last
file is the session's 5 Hz key table, cut to the position, guidance and mode
columns.
