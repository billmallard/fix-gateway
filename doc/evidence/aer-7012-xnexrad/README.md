# Cost of the `@xnexrad` box request on the Pi 5 (WXD3, AER-7012)

`pi5-2026-11-30.txt` is three runs of `bench_xnexrad.py` on the bench Pi 5
(10.110.10.199, Raspberry Pi 5 Model B Rev 1.1, Python 3.13.5) at the
AER-7012 branch, with pyEfis running on the glass (load average 0.06 at the
start). The script ran from a copy of the tree in `~/bench-scratch/AER-7012`,
deleted afterwards; it did not touch the live gateway, pyEfis or the
checkout.

The mosaic is the AER-5937 worst case (`doc/evidence/aer-5937-nexrad-pi5/`):
every CONUS and every regional position from 20N to 55N and 130W to 60W,
48,090 blocks. The times are what the netfix server spends per request,
best of 5:

| Box | Blocks in it | Sent | Truncated | Reply | `box_reply()` | `json.dumps` |
|---|---|---|---|---|---|---|
| 1 x 1 deg | 36 | 36 | false | 13.5 kB | 11.5 ms | 0.1 ms |
| 3 x 3 deg | 250 | 250 | false | 92.6 kB | 14.6 ms | 1.0 ms |
| 6 x 8 deg | 954 | 954 | false | 352.9 kB | 23.2 ms | 3.9 ms |
| 20N-55N, 130W-60W | 48,090 | 4,000 | true | 1,472 kB | 165 ms | 17.6 ms |

About 10 ms of every request is the scan of all 48,090 stored blocks; the
rest grows with the blocks in the box. A real mosaic holds far fewer regional
blocks than this (tg30 heard 226 per image from one ground station), so these
are upper bounds.

To regenerate, from a fix-gateway checkout:

```sh
PYTHONPATH=src python3 doc/evidence/aer-7012-xnexrad/bench_xnexrad.py \
    tests/plugins/stratux/data/fisb-decode-tg30-2020.978.gz
```

As with AER-5937, this is the store on a recorded capture: the bench's
FlightBox hears no UAT where it sits.
