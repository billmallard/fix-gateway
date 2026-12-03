# wx_online: weather from the internet (WXNET1)

FIS-B rebroadcasts National Weather Service products, and the same products
are public online. This plugin fetches them and fills the same weather stores
the `stratux` plugin fills from a 978 MHz receiver. The radar layer, the METAR
flight-category marks and the weather page then draw live weather on a bench
or at a booth with no ground station in range. It writes no FIX key. NetFIX
`@xweather`, `@xstations` and `@xnexrad` answer from its stores with
`"source":"internet"` (`doc/plugins/netfix.rst`).

It does not prove the FIS-B radio path, and it is supplemental, as FIS-B is:
the weather display is advisory.

## Turning it on

The connection ships off. In `preferences.yaml.custom`:

```yaml
enabled:
  WX_ONLINE: true
```

The gateway needs a network that reaches `aviationweather.gov` and
`mesonet.agron.iastate.edu` over HTTPS.

**One weather source per installation**, as for traffic. While a `stratux`
plugin with `fisb: true` has its store registered, this plugin logs an error,
shows `State: off: fisb weather source running` in its status and fetches
nothing. The other way round, the stratux plugin logs why and decodes no FIS-B,
and its traffic and AHRS still run. Whichever starts first wins, so turn one
off.

## Configuration (`connections/wx_online.yaml`)

| Option | Default | Meaning |
|---|---|---|
| `text` | `true` | fetch METAR, SPECI, TAF, PIREP, AIRMET and SIGMET text |
| `radar` | `true` | fetch the radar mosaic |
| `box` | `"18,-180,72,-60"` | keep station products (METAR, TAF, PIREP) inside `south,west,north,east`; `""` keeps the whole feed. The default is the US and its neighbours, about 3,100 METAR stations |
| `metar_s`, `pirep_s`, `advisory_s` | `300` | seconds between fetches |
| `taf_s` | `600` | seconds between fetches |
| `radar_s` | `300` | seconds between checks for a new image |
| `timeout_s` | `10` | seconds a request may wait on the network |

A period below its feed's update rate is raised to it, with a warning: 60 s
for the text feeds, 300 s for radar.

## Sources, and why these

**Text: the Aviation Weather Center's cache files.** The AWC Data API
(https://aviationweather.gov/data/api/) asks bulk users to read its cache files
rather than query the API, and sets a limit of 100 requests a minute and a
custom user agent. The cache files are gzipped XML, rebuilt every minute, each
holding every current report of one kind:

| Feed | File | What is kept |
|---|---|---|
| METAR, SPECI | `metars.cache.xml.gz` | every report in `box`, dated by `observation_time` |
| TAF | `tafs.cache.xml.gz` | every TAF in `box`, dated by `issue_time`, old at `valid_time_to` |
| PIREP | `aircraftreports.cache.xml.gz` | PIREPs and urgent PIREPs in `box`, under the station they are filed against (`FAT UA ...`). The feed's AIREPs (airline position reports) are skipped |
| AIRMET, SIGMET | `airsigmets.cache.xml.gz` | the US AIRMETs and SIGMETs (convective too), with no station, as FIS-B stores them. Dated by `valid_time_from`, old at `valid_time_to` |

Every report carries a full UTC date, so it is dated from its own time, never
from the fetch. It is stored by the same constructors and age rules as a FIS-B
report (`plugins/stratux/weather.py`), so a METAR is old 75 minutes after its
observation whichever source brought it. A report with no usable time is not
stored, and is counted in the status as `Undated`. AWC is a US government
service and its data are public.

**Radar: the Iowa Environmental Mesonet's N0Q CONUS composite.**
(https://mesonet.agron.iastate.edu/docs/nexrad_mosaic/) It is a mosaic of the
NWS WSR-88D radars, a new image every 5 minutes. The image is a paletted PNG,
12200 x 5400 pixels of 0.005 degrees, from 50N 126W to 23N 65W (world file
`n0q_0.wld`). Pixel value 0 is missing, and value v is (v - 65) / 2 dBZ
(IEM's raster table, `GIS/rasters.php?rid=2`). `n0q_0.json` gives the current
image's valid time, and the plugin fetches the image from IEM's archive under
that time (`archive/data/YYYY/MM/DD/GIS/uscomp/n0q_YYYYMMDDHHMM.png`), so the
picture always carries the time of the image it shows. IEM's materials are
public domain; it asks for attribution, which this page gives: radar from the
Iowa Environmental Mesonet of Iowa State University. The other candidate,
NOAA's MRMS composite reflectivity, is published as GRIB2. Reading it needs a
GRIB2 decoder (eccodes or pygrib), a new dependency, and the IEM image needs
only numpy, which the gateway already uses.

Both sources were checked on 2026-12-03: format, update rate and terms as
above.

## Being polite

- Each feed is fetched no faster than its product updates, and once per cycle:
  one request per text feed, and per radar cycle one small JSON request, plus
  the image only when the JSON names a new one (about 4 MB, every 5 minutes).
- Text fetches send `If-None-Match` and `If-Modified-Since`. A `304` counts as
  a fetch, and the products held are received again.
- A failed fetch is not retried until the feed's next period.
- Every request sends the user agent `fix-gateway-wx_online`: the software,
  nothing about the installation.

## The radar picture

The image is cut into the blocks the FIS-B decoder delivers
(`plugins/stratux/nexrad.py`), so the radar layer draws it unchanged:

- **CONUS (64), scale 1**: blocks 4 degrees x 20', bins 7.5' x 5'. Every block
  the image touches is sent. A bin outside the image is level 0, no data.
- **Regional (63), scale 0**: blocks 48' x 4', bins 1.5' x 1'. A block is sent
  where the CONUS picture under it has something the display draws (level 2,
  20 dBZ and up), and only if the image covers it whole. So the display shows
  the fine picture wherever there is weather, and the coarse one nowhere it
  would draw.
- A bin's level is that of the highest pixel whose centre falls in it, by
  `nexrad.LEVEL_FLOORS_DBZ`, the decoder's own level table.
- A block with nothing at level 1 or above is sent empty (no bins), as FIS-B
  sends one.
- Every block carries the image's valid time as `observed`. The mosaic holds
  one image: a new one replaces every block, and a block is dropped 30 minutes
  after its image time, by the rule that applies to FIS-B blocks.

On the first image fetched (2026-12-03 21:45Z, a convective line over Texas
and the Mississippi valley), the cut gave 1,296 CONUS blocks (714 of them
empty) and 4,770 regional ones, in 1.5 s on the development host.

## When the network goes

The plugin fails closed. The stores stay registered, so a request is answered
and never comes back `!005`. What they hold ages out by the products' own
times: METARs go old and drop out, and radar blocks drop 30 minutes after
their image time. The display shows its existing stale and not-updated states,
never old data as current. An image that is already 30 minutes old when the
JSON names it means the source has stopped updating. It is not fetched, and it
counts as a failed fetch.

Every reply from these stores carries `"source":"internet"`, `"fisb":null` and
`"internet":{"last_fetch":...,"fetching":...}`. `last_fetch` is when every
feed last succeeded, and `fetching` is true while that is within two periods
and a minute (11 minutes with the shipped periods). The plugin status shows
each feed's state, last success, fetch and failure counts, the product counts
and the radar image time.

## Limits

- **An empty radar block means "no echo", not "covered".** IEM's missing
  value covers both clear air and places no radar sees (far offshore, deep in
  Canada or Mexico), and the plugin cannot tell them apart. FIS-B's empty
  block says the area has radar coverage. Inside the US radar network the two
  agree. Outside it, this source shows no precipitation where it has no data.
- **Composite, not FIS-B's product.** IEM's mosaic is built from base
  reflectivity, and FIS-B's from the provider's own composite. Intensities can
  differ by a level at the edges of a cell.
- **The text matches FIS-B's, but not every field.** A PIREP's text starts
  with its station (`FAT UA /OV ...`), without FIS-B's `PIREP <id> <time>`
  header. Winds aloft, NOTAMs, TFRs and CWAs are not fetched.
- **CONUS only for radar.** The image stops at 23N and 50N; Alaska, Hawaii and
  Puerto Rico have text but no radar.
- **No 978 MHz.** This is not evidence that FIS-B reception works.

## Tests

`tests/plugins/wx_online/` runs on trimmed real responses recorded on
2026-12-03 and a crop of the real image (`data/make_fixtures.py` has the
commands that made them). No test touches the network.
