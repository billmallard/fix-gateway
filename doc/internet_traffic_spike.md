# Internet traffic as a TFC source: spike brief (TFCNET1)

TFCNET1, fix-gateway#613, AER-8412, CAP-401. Brief and throwaway prototype,
2026-12-18. Nothing here ships: no plugin, no key, no configurator setting.
Every follow-on is drafted in section 9.

## 0. Recommendation

- **Source: adsb.fi open data**, v3 point query, polled every 2 s. It is the
  only provider that is keyless at a usable rate (1 request per second), and its
  readsb fields map onto the TFC block with nothing invented. Its terms allow
  **personal, non-commercial use only, with a citation and link**. That fits one
  pilot running their own gateway. It does not fit a product that ships the feed
  turned on. So the plugin ships **off**, and the pilot turns it on and picks the
  provider. adsb.lol (ODbL, commercial use allowed) is the second provider. It
  needs a key for any rate above one request every 173 s. Section 2 has the
  comparison.
- **Coexistence: one writer, chosen by configuration.** The internet writer and
  the stratux writer are both enabled only by mistake, as spec 2.9 already
  rules. Live selection between the two belongs to the SRC5 source-select epic
  (#312). Do not merge the two sources (section 6).
- **Dead-reckon every target to the write time, and mark it extrapolated.** A
  2 s poll and a 3 s `tol` mean the writer re-projects each target once a
  second, sets `TFCkEXTR`, and stops after 6 s with no fresh position.
  Measured: at 10 s, dead reckoning leaves 0.006 nm median error where holding
  the old position leaves 0.98 nm (section 3).
- **One new key, proposed for Architecture (ORG-018): `TFCSRC`**, the kind of
  source writing the block. The map uses it to label the traffic as
  `TFC (NET)`, as it already labels `METAR (NET)` and `RADAR (NET)`. Without
  it, internet traffic looks the same as ADS-B traffic on the glass. Look at
  the bench frame below: nothing on it says the traffic came over the
  internet.
- **Latency, measured from the Beelink's network:** a position is 1.15 s old
  (median) on arrival from adsb.fi, measured from the time the aggregator
  received it. 10.5% of positions are older than 3 s. The hop from the aircraft
  through the feeder to the aggregator is **not measured**. Section 3 says why,
  and follow-on TFCNET6 measures it.

## 1. Bench evidence

![Beelink map, live adsb.fi traffic written by the prototype, 40 s and 70 s after start](https://raw.githubusercontent.com/billmallard/fix-gateway/91f0a2430f2038ff843fe8fd84230c831e6453e2/doc/evidence/aer-8412-tfcnet1/tfcnet1_map_t40_t70.png)

The Beelink's map pane, 10 NM north up, 40 s (left) and 70 s (right) after the
prototype started. The traffic layer and symbols are pyEfis's own, reading the
TFC block. Each tag is the target's altitude relative to ownship in hundreds of
feet, with a trend arrow above 500 fpm. Between the frames the targets move
along their tracks and their altitudes change: `+80` climbing to `+90`, and
`+276` descending to `+267`. Ownship is a parked stand-in at the bench position
(35.966 N, 83.265 W, ALT 1300 ft), because the sim bench has no position source
outside its flying window. The full screen is
[tfcnet1_glass_t70.png](evidence/aer-8412-tfcnet1/tfcnet1_glass_t70.png). How
it was made, and what else it changed on the bench, is in
[the evidence README](evidence/aer-8412-tfcnet1/README.md).

Traffic data in these frames: adsb.fi open data, https://adsb.fi.

## 2. Sources compared

Terms were read on 2026-12-18 from each provider's own pages; the quotes are in
the PR body that landed this brief. Limits marked *measured* come from response
headers or from responses on that day.

| | adsb.fi | adsb.lol | OpenSky Network | airplanes.live | ADS-B Exchange |
|---|---|---|---|---|---|
| Terms for this use | "personal, non-commercial use only"; must cite adsb.fi and link it | ODbL 1.0: commercial use and redistribution allowed, share-alike for a derived database. Its coverage doc says "this is not a navigation service" | non-profit research and education only; "operational use ... in any live product" needs a written licence; no redistribution | personal non-commercial below the paid Pioneer plan | JETNET terms: internal use only, no presenting data "on behalf of any third-party end user" |
| Key | none | none up to 500 per day per IP; free keys at 1,000 (ad hoc) and 7,200 (feeder) per day | optional (OAuth2 client credentials) | required, paid (*measured*: keyless request gets 403) | required, paid |
| Rate limit | 1 request/s | 500/day keyless (*measured*: `x-ratelimit-limit: 500, 500;w=86400`) | 400 credits/day anonymous, 4,000 with an account; a box up to 25 sq deg costs 1 credit | plan quota | plan quota |
| Sustained poll rate the limit allows | 1 s | 173 s keyless, 12 s with a feeder key | 216 s anonymous, 22 s with an account | per plan | per plan |
| Query shape | point and radius, up to 250 nm | point and radius, up to 250 nm | bounding box only | point and radius, up to 250 nm | point and radius |
| Schema | readsb v2 | readsb v2 | OpenSky state vectors | readsb v2 | readsb v2 |
| Time resolution | per request (*measured*: snapshot 0.89 s old) | per request (*measured*: 0.53 s) | 10 s anonymous, 5 s with an account (*measured*: snapshot 6.4 s old, median) | not measured | not measured |
| Position age on arrival, median / p95 (*measured*) | 1.15 / 12.3 s | 0.91 / 10.1 s | 8.9 / 105 s | not measured | not measured |
| Integrity fields | `nic`, `nac_p` | `nic`, `nac_p` | none | `nic` (no `nac_p` in its spec) | readsb v2 set, per its docs (not seen live) |
| Address type | `type` (adsb_icao, mlat, tisb_*, adsr_*, other), `~` prefix for non-ICAO | same | `position_source` only (ADS-B, ASTERIX, MLAT, FLARM) | same as adsb.fi | same as adsb.fi |

So:

- **OpenSky is out** for a live display: its terms need a written licence for
  operational use, and its anonymous data was 8.9 s old (median) on arrival.
- **ADS-B Exchange is out**: its terms forbid presenting data to anyone who is
  not a direct subscriber.
- **airplanes.live** is now paid, and non-commercial below the Pioneer plan. It
  could be a pilot's own choice, on their own key.
- **adsb.fi and adsb.lol** serve the same readsb schema. One mapper covers both,
  and airplanes.live too. The provider is then a URL and a key header, not
  code.

The licence decision is Bill's, not the gateway's: which provider (if any) the
configurator offers, and the attribution and notice wording. It is drafted as
TFCNET5.

## 3. Latency, measured

**Method.** `measure_latency.py` ran on the Beelink (NTP synchronised) for
12 minutes from 15:47 UTC on 2026-12-18. It polled a 60 nm circle round the
bench position: adsb.fi every 2 s, adsb.lol every 15 s and OpenSky every 10 s.
It recorded every response with the local send and receive times.
`analyse_latency.py` produced [latency_summary.txt](evidence/aer-8412-tfcnet1/latency_summary.txt).
Neither the raw capture nor any OpenSky data is committed: OpenSky's terms
forbid redistribution.

| Measure | adsb.fi | adsb.lol | OpenSky (anonymous) |
|---|---|---|---|
| Requests / failures | 360 / 0 | 48 / 0 | 72 / 0 |
| Round trip, median (p95, max) | 0.15 s (0.21, 0.52) | 0.29 s (1.86, **27.0**) | 0.15 s (0.16, 0.47) |
| Snapshot age on arrival, median | 0.89 s | 0.53 s | 6.40 s |
| Position age on arrival, median (p95) | **1.15 s** (12.3) | 0.91 s (10.1) | 8.89 s (105) |
| Positions older than 3 s / 6 s / 10 s | 10.5% / 7.0% / 5.6% | 11.3% / 7.3% / 5.1% | 95.7% / 59.4% / 36.0% |
| Aircraft per response, median | 45 | 42 | 47 |
| Position kinds | ADS-B 96.4%, ADS-R 1.8%, TIS-B 1.2%, MLAT 0.5% | ADS-B 98.7%, TIS-B 1.1%, ADS-R 0.2% | ADS-B 100% |

"Position age on arrival" is the local receive time minus the time of the
position in the provider's own clock (readsb `now - seen_pos`, OpenSky
`time_position`). It starts when the **aggregator** got the message.

**Do the providers' clocks agree?** For aircraft above 100 kt that two providers
both carried, the time shift that puts one provider's position on the other's
track has a median of +0.07 s (adsb.lol against adsb.fi, n = 1,796) and -0.16 s
(OpenSky against adsb.fi, n = 2,335). The stamps agree to within about 0.2 s,
so the ages above can be compared with each other.

**What is not measured: aircraft to aggregator.** A position is stamped when the
aggregator receives it, so the hop from the aircraft through a ground feeder to
the aggregator is invisible from the internet side. Neither bench has a live
ADS-B receiver: STRATUX is off on both, and `TFCCOUNT` read 0 on both. The
honest figure is therefore "1.15 s plus that hop". TFCNET6 measures it with
Bill's FlightBox beside the Pi 5: the same ICAO addresses heard locally and
from adsb.fi, with the delay computed from where each puts the aircraft along
its track. The capture flag, the analysis and the bench steps are in the
[TFCNET6 run sheet](evidence/aer-8759-tfcnet6/run_sheet.md).

**Against the CDTI rule.** AC 20-172B (2015-05-20) para 2-8.c(2), p. 14:
"The total latency to receive, process, and display traffic data must be less
than 3.5 seconds. The traffic time of applicability must be within 1 second of
the time of display." Appendix A para 4 (p. 23) asks for traffic "estimated
forward to be within 1 second of the time of display". Internet traffic cannot
claim that budget:

- 10.5% of positions are already older than 3 s on arrival.
- The feeder hop is unknown.
- The link is not under the installation's control.

That is a reason to label it, not to forbid it (section 5). Dead reckoning
still matters, because it is what keeps the picture usable:

| Interval | Hold last position, median (p95) | Dead-reckoned along track and GS, median (p95) |
|---|---|---|
| 1.5-2.5 s | 0.195 nm (0.285) | 0.004 nm (0.013) |
| 4-6 s | 0.449 nm (0.757) | 0.004 nm (0.017) |
| 9-11 s | 0.975 nm (1.375) | 0.006 nm (0.032) |

These are adsb.fi aircraft above 100 kt, over successive real positions of the
same aircraft, so the p95 includes turning traffic. A target drawn at its last
reported position is about 0.2 nm behind at a 2 s poll. Projected, it is
0.004 nm off.

## 4. Field mapping onto `TFCk*`

From the readsb v2 schema that adsb.fi, adsb.lol and airplanes.live share. The
prototype's `to_report()` implements exactly this table. "bad" is the field's
`bad` flag (dash it), never a made-up value. OpenSky is listed for completeness
only; section 2 rules it out.

| Key | readsb v2 (adsb.fi, adsb.lol) | OpenSky | Notes |
|---|---|---|---|
| `TFCkADDR` | `hex`, without a leading `~` | `icao24` | |
| `TFCkATYP` | `type`: adsb_icao, adsb_icao_nt, adsr_icao, mlat, mode_s = 0; adsb_other, adsr_other, other = 1; tisb_icao = 2; tisb_other, tisb_trackfile = 3. A `~` hex never gets 0 or 2 | 0 | MLAT has no GDL90 address type. It maps to 0 and shows as degraded through NIC/NACp 0 (below). A new value 6 would be a format change, so it is not proposed |
| `TFCkLAT`, `TFCkLON` | `lat`, `lon`, dead-reckoned to the write time (section 3) | `latitude`, `longitude` | A report with no position is not slotted |
| `TFCkALT` | `alt_baro` (ft, pressure altitude). `"ground"`: ALT bad, AIR false. Absent: bad | `baro_altitude` (m) | `alt_geom` is **never** substituted (spec 4.9) |
| `TFCkGS` | `gs` (kt), else bad | `velocity` (m/s) | |
| `TFCkVS` | `baro_rate`, else `geom_rate` (fpm), else bad | `vertical_rate` (m/s) | A rate, not a reference, so the geometric rate is acceptable |
| `TFCkTRK`, `TFCkTTYP` | `track` = 1 (true track); else `true_heading` = 3; else `mag_heading` = 2; else bad with TTYP 0 | `true_track` = 1 | `dir` is the bearing from the query point, not a track. Never use it |
| `TFCkEXTR` | true when the position was projected more than 1 s | | See below |
| `TFCkAIR` | false only for `alt_baro: "ground"` | `on_ground` | |
| `TFCkNIC`, `TFCkNACP` | `nic`, `nac_p`, else 0 | 0 (none given) | MLAT and Mode S carry none. 0 draws the degraded (open) symbol, and that is honest |
| `TFCkCAT` | `category`: A1-A7 = 1-7, B1-B7 = 9-15, C1-C7 = 17-23, any x0 = 0 | `category` (own enum, needs a table) | GDL90 G§3.5.1.10 numbering |
| `TFCkCS` | `flight`, trimmed | `callsign`, trimmed | Not an identity (spec 4.8 item 4) |
| `TFCkALRT` | **0, always** | 0 | No threat logic. readsb's `alert` is the Mode S alert bit (squawk change), not a traffic alert |
| `TFCkEMRG` | `emergency`: none 0, general 1, lifeguard 2, minfuel 3, nordo 4, unlawful 5, downed 6, reserved 7 | from `squawk` 7500/7600/7700 | |
| `TFCkTGT` | `(ATYP << 24) \| ADDR`, written last | | Unchanged commit rule (spec 2.5) |
| `TFCCOUNT`, `TFCDROP` | as today | | `TFCDROP` counts targets beyond the 32 slots. The 40 nm query on the bench filled all 32 |

Fields readsb has and the block does not carry: `r` (registration), `t`
(type), `squawk`, `nav_altitude_mcp`, `rssi`, `messages`. None is invented,
and none is needed for the display.

**Staleness, `TFCkEXTR` and the 3 s `tol`.** The writer keeps, for each target,
the newest position and its time (`now - seen_pos`). Once a second it re-reports
every target whose newest position is no older than **6 s** (`dr_max`). The
report is dead-reckoned to that moment, with `EXTR` true once the projection
exceeds 1 s. This mirrors a GDL90 receiver, which extrapolates and sets the same
bit (spec D7: the gateway passes the source's extrapolation through; here the
writer *is* the source). A target with no fresh position for 6 s stops being
re-reported. `TGT` then reads `old` 3 s later and draws grey. The writer evicts
it at `evict_s` 10 s, so a stale target is still shown stale before it goes
(spec 4.6). Measured: 7.0% of adsb.fi positions are already older than 6 s on
arrival, so they are never slotted live. The bench dump shows such a target
going `old`: slot 28 in
[block_t70.txt](evidence/aer-8412-tfcnet1/block_t70.txt).

**Source liveness.** There is no GDL90 Heartbeat, so a successful poll stands
in for one. Three missed polls plus 1 s (7 s at a 2 s poll) set `fail` on
`TFCCOUNT` and every occupied `TGT` (spec 4.7), and the map raises `TFC FAIL`.
adsb.lol's 27 s request shows why that timeout must not be the GDL90 3 s.

## 5. Safety framing: annunciate, never restrict

What internet traffic is not:

- It is **late**: 1.15 s median from the aggregator, plus an unmeasured feeder
  hop, plus the poll.
- It is **incomplete**: only aircraft that some ground feeder hears. Away from
  feeders there is nothing, and that includes low traffic in valleys. Mode C
  and Mode S targets with no ADS-B appear only where MLAT covers them (0.5% of
  positions here). TIS-B (1.2%) appears only when a feeder hears a ground
  station's uplink.
- It is **link-dependent**: it stops when the data link does.
- **No alert is ever raised**: ALRT stays 0.

Proposed marking, all from data the gateway has; nothing restricts the
picture:

1. **`TFC (NET)` on the map's traffic chip and legend, from `TFCSRC`.** This is
   the same pattern as `METAR (NET)` and `RADAR (NET)`
   (`pyefis.weather_client.SOURCE_TAGS`). Absent `TFCSRC` means ADS-B, so an
   older gateway reads as it always did.
2. **`NO NET TFC`** in place of `TFC FAIL` when the internet source fails, as
   `NO NET WX` does for weather.
3. **Degraded symbol for MLAT and Mode S targets**, through NIC/NACp 0. This
   comes free from the mapping above.
4. **Every target drawn with `EXTR` set is still drawn normally.** Extrapolation
   is how the picture stays current. Marking each target would mark all of
   them.

Not proposed: hiding internet traffic in flight, a range limit, a speed gate,
or any alerting from it. If both sources ever run at once, the pilot sees which
one is drawn, and that is the whole safety control.

## 6. Coexistence with an ADS-B receiver

| Model | What the pilot sees | Cost |
|---|---|---|
| **One writer, by configuration** (recommended now) | Either receiver traffic or internet traffic, labelled. Switching means a config change and a gateway restart | None: spec 2.9 already says this. Needs only a startup check that refuses to start the second traffic writer |
| **Select (SRC5, #312)** | Automatic fallback: receiver traffic when the receiver is live, internet traffic when it is not (a bench, a demo, a receiver failure) | A source-select design record under SRC5. Both writers run into separate blocks and a selector publishes one. That is a new block per source, so it is an Architecture item |
| Merge, de-duplicated by address | Both at once, one symbol per address | Rejected. The internet copy of an address is always older than the receiver's copy. A merge must either prefer the receiver (then the internet adds only aircraft the receiver missed, which are exactly the ones nobody can see from the cockpit) or alternate (then the symbol jumps). TIS-B track files and MLAT have no shared address to merge on. It also breaks "the pilot knows which source is drawn" |

The recommendation is one writer now, and select later under SRC5, once a
pilot has both and asks for the fallback.

## 7. Ownship

The internet sees our own ADS-B Out too, so ownship must be filtered. The
prototype hands `ownship_address` to the stratux `TrafficWriter`'s own filter,
unchanged: identity only, never geometry (Bill's F6 ruling, spec 4.8). The
plugin takes the address the same way the stratux plugin does
(`resolve_ownship_address`, P3f). That is the connection's `ownship_address`,
else the preference that `pyefis-data config-pull` writes from the
configurator's registration (P3e). There is no 0x0A ownship report from the
internet, so the configured address is the **only** identity. With none set,
ownship is shown, the same as the stratux plugin with no 0x0A. TFCNET2 should
log that once at start.

readsb also carries `r`, the registration from the aggregator's aircraft
database. Matching it against the configured registration would catch a non-US
aircraft whose address the configurator cannot derive. But it is a database
lookup keyed on the same hex, so it adds nothing for an N-number. For any other
registration it is a second identity Bill has not ruled on. It is not
proposed; TFCNET2 records the gap.

## 8. Proposed key (for Architecture, ORG-018; not built)

```yaml
- key: TFCSRC
  description: What writes the traffic block (0 none, 1 ADS-B receiver, 2 internet); the display labels internet traffic
  type: int
  min: 0
  max: 2
  initial: 0
  tol: 3000
```

The traffic writer writes it once a second with `TFCCOUNT`, so the block keeps
one writer (spec 2.9). It is an int, not a string, so a select under SRC5 can
switch it like `GPSSRC`. A design-record block for roadmap section 9.1 goes
with TFCNET2's Architecture review; this brief only proposes it.

## 9. Follow-on items (drafted, not filed)

Each is a draft for `BACKLOG.md`. Bill promotes or drops them; none is in this
PR.

- **TFCNET2: an internet traffic plugin** (fix-gateway, size M, needs-Bill:
  new plugin, new key, network egress). `plugins/tfcnet`: readsb v2 client
  (provider URL and key header from config), the section 4 mapper, dead
  reckoning, poll liveness. It drives the existing `TrafficWriter` with no copy
  of the slot rules. Ships disabled. Startup refuses it alongside `STRATUX`
  traffic. Writes `TFCSRC` once Architecture rules. Tests: the mapper against
  recorded readsb fixtures (ground, MLAT, `~` hex, missing track, the
  `dir`-is-not-track trap) and liveness on a slow server. Depends on TFCNET5
  for the default provider.
- **TFCNET3: label internet traffic on the glass** (pyEfis, size S, look
  decision for Bill). `TFC (NET)` on the map traffic chip and SVS legend,
  `NO NET TFC` for a failed internet source, both from `TFCSRC` through the
  `weather_client` tag table. Depends on TFCNET2's key.
- **TFCNET4: traffic under SRC5 select** (fix-gateway plus a 9.1 record, size
  M). Automatic receiver-or-internet fallback. A child of #312, after its
  design record.
- **TFCNET5: provider and licence posture** (decide, Bill). Which providers the
  configurator offers. Whether the default is off (recommended) or adsb.fi.
  The adsb.fi citation and link in the About screen and the docs. Whether a
  pilot's own adsb.lol or airplanes.live key is supported. No contact with any
  provider is made without this ruling.
- **TFCNET6: measure the aircraft-to-aggregator hop** (fix-gateway, size S,
  `Field: bench -- see FIELD.md`). Bill's FlightBox (Stratux) powered beside
  the Pi 5 with its antenna, `STRATUX` on, `measure_latency.py` polling adsb.fi
  round the Pi. The script matches ICAO addresses and reports the along-track
  delay. Agent half: extend `analyse_latency.py` to read a local GDL90 capture.
  Built (fix-gateway#660): `measure_latency.py --gdl90-port`, the matching in
  `analyse_latency.py`, and the
  [run sheet](evidence/aer-8759-tfcnet6/run_sheet.md). The plugin stays off
  for the run: the capture needs its UDP port.
- **TFCNET7: configurator settings** (makerplane-data, size S, after TFCNET2
  and TFCNET5). Enable, provider, key, query radius.

## 10. Reproduce

Everything is in [doc/evidence/aer-8412-tfcnet1](evidence/aer-8412-tfcnet1/README.md):
the measurement and analysis scripts, the prototype, the capture commands and
the frames.
