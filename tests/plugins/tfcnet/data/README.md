# Recorded readsb responses (TFCNET2, AER-8760)

Traffic data: adsb.fi, https://adsb.fi (open data, personal and
non-commercial use).

`adsbfi_2026-12-23.json` holds adsb.fi open-data v3 point queries recorded on
2026-12-23 (server `now` 15:54:38 to 15:55:26 UTC), one per area, keyed by
area: `atl`, `lhr`, `fra`, `den`, `nyc`, `phx`, `ord`, `dfw`. Each is the
response as received, trimmed in two ways and no other:

- `ac` keeps only the aircraft the tests name. `total` still counts the
  whole response.
- Each aircraft drops `r`, `t`, `desc`, `ownOp` and `year`: the aggregator's
  aircraft-database fields, which name the airframe and its owner. The mapper
  never reads them.

What each kept aircraft is there for:

| Area | `hex` | Case |
|---|---|---|
| atl | `a130cb` | airborne ADS-B; `geom_rate` only; `dir` nearly the reciprocal of `track` |
| atl | `ab34f3` | on the ground, no track or heading, no `nac_p`; `seen_pos` 5.8 s |
| atl | `a1710d` | ADS-R, on the ground, category C1, no `emergency` |
| lhr | `42594c` | on the ground, no `gs` and no track |
| lhr | `400fbc` | MLAT with `track`, `true_heading` and `mag_heading` |
| lhr | `405c46` | `adsb_icao_nt` |
| fra | `ae1237` | MLAT, `nic` 0, no `nac_p` |
| den | `~27c3a1` | `~` hex, TIS-B track file |
| nyc | `~a543d5` | `~` hex, `adsb_other`, on the ground |
| nyc | `a67b51` | TIS-B ICAO, `alt_baro` -100 |
| phx | `~2687ad` | `~` hex, `tisb_other` |
| ord | `a05cc7` | airborne with no `track`, `true_heading` only |
| dfw | `adacfd` | on the ground, `seen_pos` 54 s: too old to slot |

Reproduce one area (one request; adsb.fi allows one a second):

```sh
curl -s -A fix-gateway-tfcnet -o atl.json \
  https://opendata.adsb.fi/api/v3/lat/33.6367/lon/-84.4281/dist/25
```

The other areas: lhr 51.47 -0.45, fra 50.03 8.57, ord 41.97 -87.90, all 60
nm; nyc 40.70 -73.90, phx 33.43 -112.01, dfw 32.90 -97.04, 60 nm; den 39.86
-104.67, 80 nm. A new recording holds different aircraft; pick each case
again from it.
