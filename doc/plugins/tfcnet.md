# tfcnet: traffic from the internet (TFCNET2)

Today traffic reaches the display only from an ADS-B receiver. This plugin
polls an internet aggregator of ADS-B, MLAT and TIS-B positions round
ownship, and writes what it hears into the same `TFC` key block a receiver
writes. The map's traffic layer then draws it unchanged. It drives the
`stratux` plugin's own traffic writer (`plugins/stratux/traffic.py`), so slot
commit, eviction, nearest-kept and the ownship filter are the receiver's
rules. Only the field mapping, the polling and the dead reckoning are new.
The design and its measurements are in
[`doc/internet_traffic_spike.md`](../internet_traffic_spike.md) (TFCNET1).

**Traffic data: adsb.fi, https://adsb.fi** (the default provider; cite it
wherever its data is shown).

## What it is not

- **Late.** A position is about 1.15 s old (median) when it arrives from
  adsb.fi, measured from when the aggregator received it. 10.5% are older
  than 3 s. The hop from the aircraft through a ground feeder to the
  aggregator is not measured (TFCNET6). AC 20-172B's 3.5 s CDTI budget cannot
  be claimed for it.
- **Incomplete.** Only aircraft some ground feeder hears. Away from feeders
  there is nothing, low traffic in valleys included. Mode C and Mode S
  targets appear only where MLAT covers them.
- **Link-dependent.** It stops when the network does.
- **Never an alert.** `TFCkALRT` is always 0.

It is not a substitute for a receiver. The map labels it `TFC (NET)` once
pyEfis reads `TFCSRC` (TFCNET3); until then nothing on the glass says the
traffic came over the internet.

## Turning it on

The connection ships off. In `preferences.yaml.custom`:

```yaml
enabled:
  TFCNET: true
```

The gateway needs a network that reaches the provider over HTTPS, and a
valid ownship position (`LAT`/`LONG`): the query is centred on it, and with
no valid position nothing is polled. The provider learns that position, to
four decimal places, at every poll.

**One traffic source per installation** (pyEfis
`docs/fix_dynamic_list_spec.md` 2.9). The traffic block goes to the first
source that claims it when the gateway loads its plugins, and `stratux`
loads before `tfcnet`:

- With a `stratux` plugin running `traffic: true`, this plugin logs an error,
  shows `State: off: stratux traffic source running` and polls nothing.
  Set `traffic: false` on the stratux connection, or turn this one off.
- With this plugin running, the `demo` plugin flies without its traffic and
  says so in its status.

Automatic fallback between a receiver and the internet is TFCNET4, under the
source-select epic (SRC5), not this plugin.

## Providers

| `provider` | Terms | Key | Poll |
|---|---|---|---|
| `adsb.fi` (default) | open data, **personal, non-commercial use only**, citing adsb.fi with a link | none | every 2 s (1 request a second allowed) |
| `adsb.lol` | ODbL 1.0. Its coverage notes say it is "not a navigation service" | your own, sent as `x-api-key` | 173 s without a key (500 requests a day per IP), 12 s with a feeder key |

Without a key adsb.lol is too slow to show traffic: each target is drawn for
6 s after a poll, then reads old and goes. A pilot who wants adsb.lol gets a
free key from adsb.lol (https://www.adsb.lol/docs/open-data/free-adsb-api).
Any other readsb v2 point query, such as airplanes.live on the pilot's own
plan, goes in `url`. Each provider's terms are the pilot's to accept; this
software makes no agreement with any of them.

## Configuration (`connections/tfcnet.yaml`)

| Option | Default | Meaning |
|---|---|---|
| `provider` | `adsb.fi` | `adsb.fi` or `adsb.lol` |
| `api_key` | `""` | the pilot's adsb.lol key; adsb.fi takes none, and one given for it is not sent |
| `url` | `""` | another readsb v2 point query instead of the provider's, with `{lat}`, `{lon}` and `{nm}` in it |
| `api_key_header` | `x-api-key` | the header `api_key` goes in, for `url` |
| `radius_nm` | `40` | radius of the query, 1 to 250 nm. The block keeps the 32 nearest; the rest count in `TFCDROP` |
| `period_s` | the provider's | seconds between polls; a value faster than the provider allows is raised to its floor |
| `timeout_s` | `5` | seconds a request may wait before it counts as failed |
| `dr_max_s` | `6` | a target is re-reported until its newest position is this old |
| `evict_s` | `10` | seconds without a report before a target is removed |
| `ownship_address` | `""` | our own 24-bit ICAO address, hex, quoted; `""` uses the top-level `ownship_address` in `preferences.yaml.custom` |

## What it writes

The `TFC` block, as `doc/plugins/stratux.md` "Traffic" describes it for a
consumer, plus `TFCSRC` = 2 (internet; the receiver writer writes 1). Field
by field, from the readsb v2 schema (spike section 4):

| Key | From | When the source lacks it |
|---|---|---|
| `TFCkADDR` | `hex`, without a leading `~` | not slotted |
| `TFCkATYP` | `type`: ADS-B, ADS-R, MLAT and Mode S ICAO 0; other 1; TIS-B ICAO 2; TIS-B other and track files 3. A `~` hex is never 0 or 2 | 1 |
| `TFCkLAT`, `TFCkLON` | `lat`, `lon`, dead-reckoned to the write | not slotted |
| `TFCkALT` | `alt_baro`, pressure altitude. `"ground"` is bad, with `AIR` false. `alt_geom` is never used | bad |
| `TFCkGS` | `gs` | bad |
| `TFCkVS` | `baro_rate`, else `geom_rate` | bad |
| `TFCkTRK`, `TFCkTTYP` | `track` (1), else `true_heading` (3), else `mag_heading` (2). `dir` is the bearing from the query point, never a track | bad, `TTYP` 0 |
| `TFCkEXTR` | true once the projection is over 1 s | |
| `TFCkNIC`, `TFCkNACP` | `nic`, `nac_p` | 0: MLAT and TIS-B draw the degraded symbol |
| `TFCkCAT` | `category`, A1-A7 1-7, B1-B7 9-15, C1-C7 17-23 | 0 |
| `TFCkCS` | `flight`, trimmed | `""` |
| `TFCkEMRG` | `emergency` | 0 |
| `TFCkALRT` | always 0 | |

A value outside the block key's range is marked bad, never clamped into a
plausible wrong one.

**Dead reckoning and staleness.** Each poll gives every aircraft's position
and how old it was when the provider answered (`seen_pos`). The plugin adds
the answer's own age (this host's clock against the provider's `now`; when
the two disagree by more than 30 s, it logs once and trusts `seen_pos`
alone). Once a second it reports every target whose newest position is no
older than `dr_max_s`, projected along its true track at its ground speed.
A target with only a heading, or no speed, is reported where it was, not
marked extrapolated. A target with nothing fresher stops being reported,
reads `old` 3 s later, and is removed at `evict_s`.

**Liveness.** There is no GDL90 Heartbeat; a successful poll stands in for
one. Three missed polls plus a second (7 s at adsb.fi's 2 s) set `fail` on
`TFCCOUNT` and every occupied `TFCkTGT`, and the map shows `TFC FAIL`. The
poll runs on its own thread, so a slow server holds up the next poll, not
the once-a-second writes. A `Retry-After` on a refusal is honoured, up to
10 minutes.

## Ownship

The internet sees our own ADS-B Out too. The only identity it gives is the
configured `ownship_address` (there is no Ownship Report). With none set, our
own aircraft is drawn as traffic, and the plugin warns once at start.

Not done: readsb also carries `r`, the registration from the aggregator's
aircraft database. Matching it would catch a non-US aircraft whose address
the configurator cannot derive, but it is a second identity, and that needs
a ruling (spike section 7).

## Status

`Provider`, `Poll period s`, `Radius nm`, `State` (`polling`, `waiting for a
position`, or `off: ...` with the reason), `Polls`, `Failed polls`, `Last good
poll`, `Aircraft in last poll` and `Targets reported`.
