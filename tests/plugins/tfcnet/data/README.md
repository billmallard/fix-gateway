# Synthetic readsb responses (TFCNET2, AER-8760)

`readsb_synthetic.json` is built by `make_fixture.py`:

```sh
python3 make_fixture.py > readsb_synthetic.json
```

Nothing in it is recorded traffic. The addresses (0xF000xx, `~f001xx`),
call signs (`TESTnn`), positions (offsets from each area's centre) and
receiver figures (`rssi`, `messages`, `squawk`, ...) are made up. What it
copies from adsb.fi's v3 point query, as returned on 2026-12-23, is the
shape: the field names and their types, the response envelope (`ac`, `now`
in ms, `ctime`, `ptime`, `msg`, `total`), and which fields each kind of
target leaves out. The responses first recorded for these tests were
replaced by this file before merge. adsb.fi's open data is for personal,
non-commercial use, and a public repository is neither.

Each aircraft carries the field pattern of one mapper case:

| Area | `hex` | Case |
|---|---|---|
| atl | `f00001` | airborne ADS-B; `geom_rate` only; `dir` nearly the reciprocal of `track` |
| atl | `f00002` | on the ground, no track or heading, no `nac_p`; `seen_pos` 5.8 s |
| atl | `f00003` | ADS-R, on the ground, category C1, no `emergency` |
| lhr | `f00004` | on the ground, no `gs` and no track |
| lhr | `f00005` | MLAT with `track`, `true_heading` and `mag_heading` |
| lhr | `f00006` | `adsb_icao_nt` |
| fra | `f00007` | MLAT, `nic` 0, no `nac_p` |
| den | `~f00101` | `~` hex, TIS-B track file |
| nyc | `~f00102` | `~` hex, `adsb_other`, on the ground |
| nyc | `f00008` | TIS-B ICAO, `alt_baro` -100 |
| phx | `~f00103` | `~` hex, `tisb_other` |
| ord | `f00009` | airborne with no `track`, `true_heading` only |
| dfw | `f0000a` | on the ground, `seen_pos` 54 s: too old to slot |
