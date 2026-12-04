# WXSIM1: X-Plane 12's own weather as a gateway weather source

Study for backlog item WXSIM1 (fix-gateway#386, board AER-7253), epic
pyEfis#653 (CAP-402). It answers the item's five questions from the bench
X-Plane itself: three sim-bench sessions on 2026-12-04, read from the Beelink
by a probe on its own UDP socket. The logs, the probe, and the commands that
reproduce each excerpt are in `doc/evidence/aer-7253-wxsim1/`. Laminar's own
documentation fills in where the bench could not reach. Each source is cited
where it is used, and listed in full at the end.

## Why

A pilot flying pyEfis against X-Plane should see the weather the sim is
flying. WXNET1 (fix-gateway#385, merged as #388) brings real-world weather from
the internet. That matches the sim only while X-Plane flies real weather at the
real time. The bench showed the other case is the default: every session started
on the **Clear** preset with the sim clock at 19:50Z, while the wall clock read
05:00Z and 06:05Z. Real-world weather on the glass would contradict the view out
the window in exactly this case.

## Answers in brief

1. **What an outside program can read:** every `sim/weather/*` dataref, over
   UDP RREF, from any machine on the LAN. Weather at the aircraft is read-only;
   the region is mostly writable. Wind, temperature and dewpoint come in 13
   levels, clouds in 3 layers. The web API cannot be reached from another
   machine, and it has no weather endpoints anyway.
2. **A radar layer: yes, without a plugin.** X-Plane's UDP `RADR` output
   streams cloud base, tops, cloud ratio and precipitation ratio. It covers a
   box about 240 x 300 nm around the aircraft, on a 1 nm grid, and refreshes
   about once a minute, sent to whichever program asks. On the IFR preset,
   49,115 of 67,120 points in one minute carried precipitation. It is not
   reflectivity: the level mapping is a design choice, and it is Bill's.
3. **Real-weather mode:** X-Plane builds its weather from a GRIB forecast with
   downloaded METARs blended over it. The gateway cannot reach those files: they
   live on the sim PC, and Laminar documents no network interface to them. The
   one handle is the plugin call `XPLMGetMETARForAirport`, which returns the
   last-downloaded METAR. On the bench, real weather is one DREF away
   (`change_mode` 7). It took effect about 100 s later. Its RADR then showed
   cloud and precipitation over half the box, while every coastal METAR that
   hour read `CLR`. Even in real-weather mode, the sim's weather is not the
   METARs.
4. **A report for nearby airports:** possible only from a plugin
   (`XPLMGetWeatherAtLocation` at each airport). It is honest only if it is
   never a `METAR`: a distinct kind, a text that says `SIM`, a time stamp from
   the gateway's clock, and a flight category computed from the numbers rather
   than parsed back out of the text. In real-weather mode the plugin can pass
   X-Plane's own downloaded METAR through instead, labelled as the sim's copy.
5. **Label and sources:** `source: "sim"`, displayed as `SIM`. The
   one-source-per-installation rule holds as written. A sim install wants sim
   weather and nothing else; online weather beside it is the contradiction this
   item exists to remove.

## The three ways into X-Plane's weather

| Path | Reach from the gateway | What it gives | Evidence |
|---|---|---|---|
| UDP RREF / DREF (port 49000) | yes, from any LAN box; the bench gateway already uses it | any dataref by name, one array element at a time, as floats | sessions 1-3 below |
| UDP `RADR` (port 49000) | yes, from any LAN box | cloud and precipitation over an area | sessions 1-2 below |
| Web API (TCP 8086, REST and websocket, 12.1.1+) | **no**: localhost only | dataref list (no array sizes), values, commands; **no weather endpoints** | `web.txt`: `tcp 8086: timed out` from the Beelink while X-Plane ran; [WEBAPI] |
| Plugin SDK (`XPLMWeather.h`, XPLM 4.0+) | needs code running inside X-Plane | point weather in the region, the last downloaded METAR, setting weather | `XPSDK420/CHeaders/XPLM/XPLMWeather.h` |

[WEBAPI] lists access from other machines as roadmap work ("LAN access and
authorization"), and lists weather the same way. The bench driver itself talks
to `127.0.0.1:8086` from the sim PC.

## Q1. What X-Plane exposes as datarefs

The probe subscribed 495 names: every `sim/weather/*` and EFIS weather-radar
dataref that Laminar lists as current for 12.4.4 [DRJSON], with arrays expanded
one element per subscription. It read them at 1 Hz throughout each session. The
bench sim reports X-Plane 12.4.4-r2 (xplane-fpl-bridge
`bench/2026-12-01-fplx3-g1000.md`).

**The sets.** `sim/weather/aircraft/*` is a point sample at the aircraft, all
read-only. `sim/weather/region/*` is the base weather for about one square degree
around it, mostly writable [WXDR]. `sim/weather/view/*` is at the camera. The
pre-12 top-level names (`sim/weather/rain_percent`, ...) are deprecated.

| Quantity | At the aircraft | Region | Size |
|---|---|---|---|
| Cloud layers | `cloud_base_msl_m`, `cloud_tops_msl_m`, `cloud_coverage_percent` (0-1), `cloud_type` (0 cirrus, 1 stratus, 2 cumulus, 3 Cb, blended) | same names, writable | float[3] |
| Wind | `wind_altitude_msl_m`, `wind_speed_kts`, `wind_direction_degt`, `shear_*`, `turbulence`; `wind_now_*` scalars | `wind_speed_msc` (**m/s**), others as aircraft | float[13] |
| Temperature, dewpoint | `temperatures_aloft_deg_c`, `dewpoint_deg_c`, `temperature_ambient_deg_c` | `temperatures_aloft_deg_c`, `temperature_altitude_msl_m`, `atmosphere_alt_levels_m`, `sealevel_temperature_c` | float[13] |
| Visibility | `visibility_reported_sm` | `visibility_reported_sm` | scalar |
| Pressure | `qnh_pas`, `barometer_current_pas` | `qnh_pas`, `sealevel_pressure_pas` | scalar |
| Precipitation | `precipitation_on_aircraft_ratio`, `snow_...`, `hail_...` (on the windshield) | `rain_percent` (0-1) | scalar |
| Mode | | `weather_source` (0 preset, 1 real, 2 control pad, 3 plugin), `weather_preset`, `change_mode` (3 static, 7 real), `rwx_time_source` (0 real time, 1 sim time), `update_immediately` | scalar |
| Storms | | `storm_points` float[100], `storm_dim`: Laminar's description is "TODO" | 100 |

**Excerpts from the bench** (`rref.jsonl`, session 1 at 05:03:02Z, Clear preset;
session 2 at 06:07:52Z, 40 s after the IFR Precision preset was set):

| Dataref (`sim/weather/...`) | Session 1 | Session 2 |
|---|---|---|
| `region/weather_source` | 0.0 | 0.0 |
| `region/weather_preset` | 0.0 | 6.0 |
| `region/change_mode` | 3.0 | 3.0 |
| `region/rwx_time_source` | 1.0 | 1.0 |
| `region/visibility_reported_sm` | 40.0 | 0.4545 |
| `aircraft/visibility_reported_sm` | 40.0 | 0.4539 |
| `region/cloud_coverage_percent[0]` | 0.0 | 1.0 |
| `region/cloud_base_msl_m[0]` | 3048.0 | 118.56 |
| `region/cloud_tops_msl_m[0]` | 3547.87 | 1947.36 |
| `aircraft/cloud_coverage_percent[0]` | 0.0 | 0.9959 |
| `aircraft/cloud_base_msl_m[0]` | 2438.40 | 116.72 |
| `region/rain_percent` | 0.0 | 0.25 |
| `aircraft/precipitation_on_aircraft_ratio` | 0.0 | 0.0 (above the tops, at 7,000 ft) |
| `region/sealevel_pressure_pas` | 101355.0 | 101355.2 |
| `aircraft/qnh_pas` | 101323.70 | 101324.28 |
| `aircraft/temperature_ambient_deg_c` | 1.24 | 1.24 |
| `region/wind_speed_msc[0]` | -0.514444 | -0.514444 |
| `aircraft/wind_speed_kts[0]` | -1.0 | -1.0 |
| `region/storm_dim` | 0.0 | 0.0 |
| `sim/time/zulu_time_sec` | 71404.3 (19:50Z; wall clock 05:03Z) | 71460.3 (19:51Z; wall clock 06:07Z) |

What the readings settle:

- **Region wind is in m/s.** -0.514444 m/s is exactly -1 kt, the value the
  aircraft array shows in knots. Laminar's two dataref lists disagree on this
  unit [DRTXT, DRJSON]. -1 kt is the "undefined layer" sentinel: in a preset with
  no wind, all 13 layers read it, and a reader must treat a negative speed as no
  data, not as wind.
- **A dataref that does not exist reads 0.0.** So does an index past the end of
  an array. `aircraft/wxsim1_no_such_dataref`, `aircraft/cloud_coverage_percent[3]`
  and `aircraft/wind_speed_kts[13]` all streamed 0.0 for the whole session, with
  no error. Over RREF, a missing name cannot be told from a real zero. A reader
  must fix its names and sizes from Laminar's list, and must not probe for them.
- **The aircraft sample follows the region.** After the preset, the at-aircraft
  cloud and visibility matched the region within 20 s. Then they drifted along
  the route (coverage 1.0 to 0.51 in about two minutes), as X-Plane's spatial
  variability says they should.
- **Clouds with zero coverage still have bases.** The Clear preset leaves layer
  bases at 3,048 / 6,096 / 9,144 m with coverage 0. A layer exists only where
  its coverage is above 0.
- **A direct write to the region does not hold on this bench; a preset does.**
  Session 1 wrote region visibility 3 SM and one overcast layer over DREF, with
  `update_immediately` set. Region visibility read 3.0 for one sample (545 s),
  and 40.0 again five seconds later. The at-aircraft value dipped to 3.3 SM and
  climbed back to 40 over about a minute. The cloud write never showed. Session
  2 wrote `weather_preset` 6, and it held until the session ended (`writes.jsonl`
  in both).

How much a reader costs: 498 subscriptions at 1 Hz came back as one reply of
about 4 KB a second. The bench gateway's own subscriptions, on another port, were
untouched.

## Q2. Precipitation over an area (a radar layer)

**No dataref gives it.** The only precipitation datarefs are scalars (region
rain, on the windshield, at the camera). The aircraft weather radar added in 12.3
probes the sim's 3D cloud field in real time [RN-12.3.0, RADARLOVE]. Its returns
reach a plugin only as a GPU texture (`xplm_Tex_Radar_Pilot`, [WXR123]), and no
dataref or web endpoint carries them. The `EFIS_weather_*` datarefs are the
radar's controls (the bench SR22 reads mode 3, WX+T, at a 20 nm map range).

**UDP `RADR` gives it, from the LAN.** Send `RADR\0<n>\0` to port 49000, and
X-Plane answers the sending socket with `n` scan points per frame. Each point is
six floats: lon, lat, cloud base m, cloud tops m, cloud ratio, precip ratio
("as seen from top looking down") [RADRDOC]. The probe asked for 20 per frame.
Measured on the bench (`radr.jsonl`, `radr_raw.txt`):

| Property | Measured |
|---|---|
| Packet | 485 bytes = 5-byte header + 20 points x 24 bytes; about 63 packets/s (3,813 in the first 60.7 s) |
| Area | latitude 32.33 to 36.32 N, longitude 122.29 to 116.26 W with the aircraft near 34.3 N 119.3 W: about +/-2 deg latitude by +/-3 deg longitude, roughly 240 x 300 nm |
| Grid | rows 1 arcminute apart (0.0167 deg); points 0.0202 deg apart along a row, 1.0 nm at 34 N; 251 rows x 298 points |
| Refresh | the scan walks the rows in order: 74,800 points at about 1,260 a second, so the box takes about a minute at 20 points per frame |
| No cloud | base 15000, tops -1000, ratios 0 (every point, Clear preset) |
| IFR Precision preset | one minute later: 58,956 of 67,120 points with cloud, 49,115 with precipitation, ratio up to 0.48; bases quantised at 250 / 750 / 1,250 m |
| Convective preset | in the 30 s before the session ended: precipitation ratio 1.0 |
| Real weather (session 3) | from 240 s: cloud at 30,000-35,000 points a minute, precipitation ratio up to 0.81, tops up to 11,250 m |

![One minute of RADR after the IFR Precision preset](evidence/aer-7253-wxsim1/radr_ifr_preset.png)

*One minute of RADR, 300 s into session 2 (73,380 points), binned on the feed's
own grid. Blue is the precipitation ratio on a 0-1 scale; grey is a point the
scan reported at 0. The triangle is the aircraft. The box moves with the
aircraft during the minute.*

What this means for a radar layer:

- The resolution matches FIS-B regional NEXRAD (1 arcminute by 1.5 arcminutes
  per bin), so the existing block geometry and the radar layer fit without
  change.
- The area is a box that moves with the aircraft. Beyond it, the display should
  draw "no coverage", not clear air: WXD4b (pyEfis#710) already draws that state.
- **`precip_ratio` is not reflectivity.** FIS-B levels are dBZ bands. Any
  mapping from a ratio to levels is invented, so the threshold table is a
  judgement about how the glass looks, and it is Bill's. The legend has to say
  `SIM` so nobody reads it as NEXRAD.
- Not measured: the sim frame-rate cost of `RADR` at 20 points per frame, and
  whether the box scales with anything (it was the same size in both sessions).

## Q3. Real-weather mode: what X-Plane downloads, and can the gateway reach it

From Laminar: in real-weather mode X-Plane lays a GRIB forecast (GFS) over the
world as the background, and blends downloaded METARs on top as point samples
that fade with distance and age [METAR, WXSRC]. Since 12.1 the downloads come
from a Laminar weather server. Since 12.3 the weather can follow either real time
or sim time (`rwx_time_source`), and it can be historic, up to a year back
[RN-12.1.0, RN-12.3.0]. Laminar documents neither the file names on disk nor the
GRIB grid. Third-party pages name `Output/real weather/`, and that could not be
checked here, because the agent has no access to the sim PC's disk.

**Can the gateway reach it? No, not as files.** They sit on the sim PC, and the
gateway normally runs elsewhere. Even on the same PC, reading X-Plane's private
cache files would be building on an undocumented format. The documented handle
is the plugin call `XPLMGetMETARForAirport`: "the last-downloaded METAR ... THIS
CALL DOES NOT RETURN THE CURRENT WEATHER AT THE AIRPORT, and returns an empty
string if the system is not in real-weather mode" (`XPLMWeather.h`).

Laminar also warns against the obvious shortcut: "External sources should never
be used for obtaining weather conditions in the simulator, even when flying in
'Real Weather' mode" [WXSRC]. One METAR does not determine the sim's weather
[METAR]. So even in real-weather mode, WXNET1's online feed is only
approximately the sim's weather.

**On the bench (session 3).** The bench sim starts on the Clear preset, so the
probe asked for real weather 90 s in: `rwx_time_source` 0 (real time), then
`change_mode` 7. `weather_source` read 1 (Real Weather) at the next sample. The
sim PC downloads on its own, so nothing on the gateway side was involved. About
100 s later the region changed (`s3_rref.jsonl.gz`):

| Dataref (`sim/weather/region/...`) | Before (06:16:07Z) | Real weather (06:18:28Z) |
|---|---|---|
| `weather_source` | 0.0 | 1.0 |
| `change_mode` | 3.0 | 7.0 |
| `weather_preset` (closest UI preset) | 0.0 | 1.0 (VFR Few) |
| `visibility_reported_sm` | 40.0 | 14.88 |
| `sealevel_pressure_pas` | 101355.0 | 101519.99 |
| `sealevel_temperature_c` | 15.0 | 16.63 |
| `dewpoint_deg_c[0]` | -11.2 | 9.68 |
| `wind_speed_msc[3]`, `wind_direction_degt[3]` | -0.514 (undefined), 0 | 10.28, 301.6 |
| `cloud_coverage_percent[1]`, `cloud_base_msl_m[1]` | 0.0, 6096 | 0.10, 1453.8 |

The real METARs for that hour (aviationweather.gov data API, fetched at 06:19Z):
`KSBA 040553Z 32006G18KT 10SM CLR 15/05 A3001 ... SLP163`,
`KOXR 040551Z AUTO 28014KT 10SM CLR 16/09 A2998 ... SLP149`,
`KLAX 040553Z 26016KT 10SM FEW030 SCT200 18/12 A2996 ... SLP145`. The sim's
sea-level pressure (1015.2 hPa) and wind sit within that spread. Its clouds and
precipitation do not. From 240 s on, RADR reported cloud at 30,000-35,000 of
about 72,000 points each minute, with precipitation ratios up to 0.81:

![One minute of RADR in real-weather mode](evidence/aer-7253-wxsim1/radr_real_weather.png)

*One minute of RADR, 240 s into session 3, in real-weather mode (68,360 points).
Same scale as the preset map above. Every coastal METAR that hour read `CLR`
with no precipitation.*

This is the case Laminar warns about, now shown on the bench. The weather the
pilot sees out the window comes from the GRIB background, blended and varied by
the sim, not from the METARs. A gateway showing online weather would show clear
skies under the sim's clouds. Two more things from the same session:

- **The sim clock still read 19:49Z** (`sim/time/zulu_time_sec` 71364), while
  the wall clock read 06:16Z. With `rwx_time_source` at its bench default of 1,
  real weather would have followed the sim's 19:49Z instead.
- **A real-weather session ran its full length.** It ended at max_s like
  session 1. So switching to real weather is safe on the bench, unlike the
  Convective preset.

## Q4. A METAR-like report from the sim's state

**From datarefs alone: no, not for airports.** The datarefs give one point at the
aircraft and the region's base weather. A report for KSMX, 40 nm away, would be
the region's base weather with KSMX's name on it. That is a guess, not a report.

**From a plugin: yes.** `XPLMGetWeatherAtLocation(lat, lon, alt)` returns the
sim's weather at any point in the region. It includes temperature, dewpoint,
pressure, visibility, precipitation rate, 13 wind layers and 3 cloud layers. It
also says whether airport-specific data was found. The region is "approximately
one square degree", and accuracy "will drop significantly outside" it [WXDR], so
the plugin should answer only for airports inside that region. A plugin already
runs on the bench sim, xplane-fpl-bridge (127.0.0.1:49820, one TCP client), and
its protocol could grow a weather request.

**What a synthesised report must say about itself:**

- **Not `METAR`.** The store's station list (`station_list_reply`) and the
  weather page treat kind `METAR`/`SPECI` as an observation. A sim report needs
  its own kind (working name `SIMWX`), so nothing downstream mistakes it for one.
- **The text names itself.** For example `SIMWX KSMX 040612Z 00000KT 1/2SM OVC004
  15/M11 A2993 RMK X-PLANE`, not a string a reader could paste somewhere as a
  real observation.
- **The gateway's time, not the sim's.** The bench sim's clock read 19:50Z while
  the wall clock read 05:03Z. The store ages products against the gateway's clock
  (`weather.state`), so a report stamped with sim time would show as hours old,
  or in the future. Stamp it on receipt, and if the sim time matters, carry it as
  a separate field.
- **A category from the numbers.** `category.flight_category` parses METAR text.
  A sim report should carry its ceiling and visibility as numbers, so the gateway
  computes the category from them without a round trip through text.
- **In real-weather mode, prefer the real text.** The plugin can return X-Plane's
  downloaded METAR, which is a real METAR, possibly old. It goes in the store as
  kind `METAR`, dated by its own `DDHHMMZ`, under `source: "sim"`, so its normal
  age rules apply.

## Q5. Label, and one source per installation

**The label is `source: "sim"`,** displayed `SIM`: for example
`RADAR (SIM) DDHHMMZ` on the legend, and `SIM WX` in the weather page's header.
WXNET2 (pyEfis#735) shows an unknown `source` verbatim, so `sim` is visible even
before pyEfis learns the word. A wording row is below.

**One source per installation holds as written.** WXNET1's `weather.register`
already refuses a second store and names the holder, so a sim plugin gets the
refusal both ways for free. A sim installation wants the sim's weather and
nothing else: online weather beside it brings back the contradiction this item
removes. A real airplane does not have this problem, because there is only one
sky.

## Recommended design

1. **Radar first, with no plugin: a `wx_xplane` gateway plugin.** It asks for
   `RADR` on its own UDP socket, using the same X-Plane address the `xplane`
   plugin already holds in config. It assembles a minute's points into the FIS-B
   block geometry (regional product, bins 1' x 1.5') and registers a
   `nexrad.Mosaic` with `source = SOURCE_SIM`. Each block is stamped with the
   gateway's time at the end of the sweep that produced it, and the existing age
   rules apply unchanged. Off by default, and refused while another weather
   source is registered. The ratio-to-level table is Bill's call (WXSIM2 below).
2. **Station reports through the existing plugin: xplane-fpl-bridge grows two
   requests.** `wx_point` (`XPLMGetWeatherAtLocation` for a list of airports) and
   `wx_metar` (`XPLMGetMETARForAirport`). The gateway side (`wx_xplane`) fills a
   `WeatherStore` with `source = SOURCE_SIM`: kind `METAR` for passed-through real
   text, kind `SIMWX` for synthesised reports. Both calls are "not intended to be
   used per-frame", so the bridge serves them from its flight loop, a few airports
   per cycle.
3. **No datarefs-only station source.** Readings at the aircraft describe the
   aircraft's own environment. A station built from them would name an airport
   it has not measured.

## Not feasible, or not worth it

- **The web API from the gateway:** localhost only today, with no weather
  endpoints (Q1). Revisit when Laminar ships LAN access.
- **X-Plane's real-weather cache files:** on the sim PC's disk, in an
  undocumented format (Q3).
- **The aircraft radar's picture:** a GPU texture inside X-Plane, shaped by the
  antenna, tilt and gain. `RADR` is the better feed for a map layer anyway (Q2).
- **Writing weather into the sim from the glass:** out of scope, and a direct
  region write did not even hold on the bench (Q1).

## Found on the way

- **The bench does not fly live weather.** xplane-bench's README says "X-Plane's
  weather is live". All three sessions started on the Clear preset
  (`weather_source` 0, `weather_preset` 0), with the sim clock at 19:50Z. That
  matters to any session whose evidence assumes real weather. Real weather is
  one DREF away (session 3). This is reported on the board, not changed here:
  xplane-bench is not this agent's repository.
- **The Convective preset ended a session.** Session 2 set `weather_preset` 7 at
  06:12:11Z. The driver ended it at 06:12:39Z with `error: TimeoutError: timed
  out`, most likely while X-Plane rebuilt its weather. A sim-weather design should
  never write the sim's weather.

## Follow-on rows (drafted needs-Bill)

The rows are drafted here because this repo's backlog lives in the AeroCommons
workspace, where this agent does not publish. INTAKE or Product copies them to
`makerplane/BACKLOG.md` and publishes them.

```
## WXSIM2: X-Plane radar into the gateway's radar store, from UDP RADR
Status: needs-Bill (drafted by AVIONICS from the WXSIM1 brief, 2026-12-04)
Capability: CAP-402 (flight-sim market)
Epic: https://github.com/billmallard/pyEfis/issues/653
Owner: AVIONICS
Repo: billmallard/fix-gateway (branch from dev)
Est. size: M
Architecture: a new plugin `wx_xplane` registers a `nexrad.Mosaic` with source "sim"
  on the existing weather store registry (WXNET1). No new FIX key, no new netfix verb.
  New constant SOURCE_SIM = "sim" beside SOURCE_FISB and SOURCE_INTERNET.
Why: WXSIM1 measured RADR on the bench: a 1 nm grid over about 240 x 300 nm around the
  aircraft, refreshed about once a minute, reachable from the LAN with no plugin.
Scope: ask RADR on its own socket; assemble each sweep into FIS-B regional blocks; stamp
  blocks with the gateway's time; refuse to run beside another weather source; off by
  default. Bill decides the precip_ratio-to-level table (it is not reflectivity).
Done when: unit tests on a recorded RADR capture (doc/evidence/aer-7253-wxsim1); on the
  Beelink against X-Plane with a weather preset, @xnexrad answers "source":"sim" and the
  map draws it; the refusal is tested both ways.
```

```
## WXSIM3: weather requests in xplane-fpl-bridge (point weather and the downloaded METAR)
Status: needs-Bill (drafted by AVIONICS from the WXSIM1 brief, 2026-12-04)
Capability: CAP-402 (flight-sim market)
Owner: AVIONICS
Repo: billmallard/xplane-fpl-bridge
Est. size: M
Architecture: two new requests on the bridge's existing TCP protocol (docs/PROTOCOL.md):
  wx_point (XPLMGetWeatherAtLocation for a list of idents and positions inside the
  region) and wx_metar (XPLMGetMETARForAirport). Served from the flight loop a few per
  cycle; no per-frame calls. No gateway change in this row.
Done when: core tests against the fake sim; a bench check on the G1000 machine with real
  weather on (a METAR comes back) and with a preset (wx_metar is empty, wx_point matches
  the region datarefs).
```

```
## WXSIM4: sim station reports into the gateway's weather store
Status: needs-Bill (drafted by AVIONICS from the WXSIM1 brief, 2026-12-04)
Capability: CAP-402 (flight-sim market)
Owner: AVIONICS
Repo: billmallard/fix-gateway (branch from dev)
Est. size: M
Depends on: WXSIM3, WXSIM2 (the plugin it extends)
Architecture: wx_xplane fills a WeatherStore with source "sim": kind METAR for X-Plane's
  downloaded text, and a new kind SIMWX for reports synthesised from wx_point, stamped
  with the gateway's time. station_list_reply learns SIMWX, with its category computed
  from the numbers it carries. A new product kind in an existing reply format.
Done when: unit tests for both kinds and for a sim clock hours away from the gateway's;
  on the bench, @xweather for KSMX answers "source":"sim" with a SIMWX report matching the
  preset, and @xstations colours it.
```

```
## WXSIM5: the weather screens say SIM for the sim source
Status: needs-Bill (drafted by AVIONICS from the WXSIM1 brief, 2026-12-04)
Capability: CAP-402
Owner: AVIONICS
Repo: billmallard/pyEfis (branch from dev)
Est. size: S
Depends on: WXNET2 (pyEfis#735), WXSIM2
Architecture: none beyond WXNET2: the source table gains "sim" -> RADAR (SIM) / SIM WX,
  and the weather page shows SIMWX reports under a SIM heading, never as METARs.
Done when: tests for source "sim" on each surface and a SIMWX report; renders on the PR;
  a bench screenshot with WXSIM2 running.
```

## How this was gathered

| Session | Profile | What the probe did | Outcome |
|---|---|---|---|
| `8386a8f0d79e`, 05:00Z | V27 HENER to DOYLE, driver-flown | 498 datarefs at 1 Hz, RADR at 20 per frame; at 545 s, wrote region visibility and one cloud layer | complete (timeout at max_s, as normal) |
| `3c5f33993789`, 06:04Z | same | the same reads; at 120 s `weather_preset` 6, at 420 s `weather_preset` 7 | error 30 s after the Convective preset |
| `276251c8268d`, 06:14Z | same, 900 s | the same reads; at 90 s `rwx_time_source` 0 and `change_mode` 7 | complete (timeout at max_s, as normal) |

The probe (`wxprobe.py`), its dataref list, the session hooks and profiles, and the
logs are in `doc/evidence/aer-7253-wxsim1/`, whose README gives the commands. The
probe runs on the Beelink on its own UDP socket and restarts nothing.

Session 1's RADR summaries after its first three minutes are not usable. Its
cumulative grid hit a 200,000-cell cap at 182 s and froze. The probe used in
sessions 2 and 3 counts each minute separately. The first-minute grid of session 1
is complete, and the geometry in Q2 comes from it and from session 2.

## Sources

- [DRJSON] Laminar's dataref master list, 12.4.4 era:
  https://developer.x-plane.com/wp-content/plugins/datarefs-app/datarefs.json
- [DRTXT] DataRefs.txt 12.0.8 (header `2 1208`), in Laminar's XPlane2Blender repo:
  https://raw.githubusercontent.com/X-Plane/XPlane2Blender/master/io_xplane2blender/resources/DataRefs.txt
- [WXDR] Weather Datarefs in X-Plane 12:
  https://developer.x-plane.com/article/weather-datarefs-in-x-plane-12/
- [WXSRC] Sources of Weather Information in X-Plane 12:
  https://developer.x-plane.com/article/sources-of-weather-information-in-x-plane-12/
- [METAR] A METAR does not tell you the sim's weather!:
  https://developer.x-plane.com/article/a-metar-does-not-tell-you-the-sims-weather/
- [RADRDOC] Weather Radar Data (UDP RADR):
  https://developer.x-plane.com/article/weather-radar-data/
- [WXR123] Weather Radar for X-Plane 12.3:
  https://developer.x-plane.com/article/weather-radar-for-x-plane-12-3-1/
- [RADARLOVE] 12.3.0 Radar Love: https://developer.x-plane.com/2025/11/12-3-0-radar-love/
- [WEBAPI] X-Plane local Web API: https://developer.x-plane.com/article/x-plane-web-api/
- [RN-x.y.z] X-Plane release notes, e.g.
  https://www.x-plane.com/kb/x-plane-12-3-0-release-notes/
- `XPLMWeather.h` in the plugin SDK XPSDK420 (fetched by xplane-fpl-bridge
  `tools/fetch_sdk.py`, SHA-256 pinned there).
