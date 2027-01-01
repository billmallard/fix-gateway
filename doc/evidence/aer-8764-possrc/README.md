# SRC5a: the position select in the real gateway (AER-8764)

`run.txt` is one run of `run_gateway.py`: the real gateway process
(`fixgw.server`) on a copy of the shipped `default.yaml`, so the shipped
database, `compute.yaml`, `cas.yaml`, `demo.yaml` and the rest. The demo
flies its route into position slot 1. A thread in the same process plays a
second receiver on slot 2, writing `GPS2LAT` and the rest at 5 Hz as a gpsd on
`position_slot: 2` would, and turns `POSSRC` as the panel would. It never
writes a canonical key.

Regenerate, from the fix-gateway root (the demo needs geographiclib):

```sh
C=$(mktemp -d)/config && cp -r src/fixgw/config "$C"
sed -i 's/^\(\s*\)port: 3490/\1port: 3590/' "$C/connections/netfix.yaml"  # beside a running gateway
PYTHONPATH=src timeout 110 python3 doc/evidence/aer-8764-possrc/run_gateway.py "$C" > run.txt
```

Each line is seconds since start, the step, and what the bus held. `LAT` and
the other group keys are `[value, flags]`, flags being annunciate, old, bad,
fail. `CAS` is the CAS message slots, `level|acked|id|text|detail`.

What it shows:

- The first choice after the start writes `POSUSED` 1 and raises no CAS
  line: only `CAS TEST` is up at step 1. `LAT` is `GPS1LAT`, and `LAT`'s
  only writer is `compute`.
- Step 2: slot 2 comes up healthy and automatic stays on slot 1, the better
  slot.
- Step 3: the pilot pins slot 2. Every group key moves together: `LAT`,
  `LONG`, `TALT` 3333, `GS` 99 and `TRACK` 222 are all slot 2's. `POSCHG`,
  GPS SOURCE CHANGED, is up; acknowledged, it goes.
- Step 4: back to automatic, slot 2 holds. Slot 1 first went healthy at the
  start, under 10 s before.
- Step 5: 10 s after slot 1 went healthy, automatic returns to it, and
  `POSCHG` is up again.
- Step 6: the pilot pins slot 3, which no source writes. The select takes
  it, and every group key is failed (flags `0001`), never slot 1's value
  shown as good.
- Step 7: automatic again, back to slot 1 at once, flags clear.

This run also found a defect the unit tests had missed. Its first version
showed `POSCHG` at step 1: CAS compared the item's live "written" flag with
its own cached value, so an evaluation between compute's first write and its
event counted 0 to 1 as a change.
`tests/plugins/cas/test_cas.py::test_the_first_choice_is_not_a_change_before_its_event_is_applied`
reproduces it and fails on that version.
