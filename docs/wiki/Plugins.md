# Plugins

Every connection FIX-Gateway makes — to a simulator, a sensor, a bus, a display,
a log file — is a **plugin**. They all share one shape (a `Plugin` class talking
to the database) and are turned on/off in the config. This page is the
catalogue; see **[[Configuration]]** to enable them and **[[Writing a Plugin]]**
to add your own.

Per-plugin reference docs live under
[`doc/plugins/`](https://github.com/billmallard/fix-gateway/tree/dev/doc/plugins).

## How a plugin connects

A plugin does exactly one of three things with the database (a few do more than
one): **write** keys (a source), **read/subscribe** to keys (a consumer), or
**derive** keys from other keys (compute). It never talks to another plugin —
only to the database, which notifies whoever subscribed. That is what lets you
add a data source without changing anything downstream.

Plugins on in the shipped config: `netfix`, `compute`, `annunciate`, `system`,
`demo`, `flightplan`, `state_persist`, `cas` and `host_health`. Turn others on with their `enabled:`
flag (**[[Configuration]]**). The one plugin marked *not wired* ships no
connection file; write one and wire it in as **[[Configuration]]** describes.

## Sources — bring data in

### Simulators
| Plugin | Brings in |
|---|---|
| `xplane` | X-Plane 11/12 over UDP — air data, attitude, position (to position slot 1, and in double precision with `rpos_hz` set), engine 1's gauges and two fuel tanks, nav radios and the X-Plane GPS; writes the HSI source back, and is the autopilot source when its `autopilot:` block is on, the ADF receiver when its `adf:` block is on, the COM radios when its `com:` block is on and the NAV radios when its `nav:` block is on (all four as shipped). Its `xpdr:` block makes it the transponder (off as shipped). Its `audio:` block makes it the audio panel's mixer on the bench, and its `crossfill:` block sends the loaded flight plan to X-Plane's navigator, and with `XFILL` 2 brings an edit made there back (both off as shipped). Its `trim:` block (on as shipped) writes the trim positions `TRIMP`, `TRIMR` and `TRIMY`. See **[[X-Plane]]** |
| `fgfs` | FlightGear generic protocol — the same keys as `xplane` |
| `demo` | a simulated flight, looped: the default profile climbs out of KSBA, flies V27 with 30 s of no GPS fix, then the KSMX RNAV (GPS) RWY 30 approach, the missed approach and the hold, and the real flight-plan engine guides it. It also writes engine-monitor values and, with `traffic: true` (the default), a few ADS-B targets around the hold. Needs `pip install 'fixgw[sim]'`, and refuses to run beside another source of its keys |
| `data_playback` | replays `data_recorder` files (`--playback-start-time`, or `data_playback.yaml`) |

### GPS, navigators & ADS-B
| Plugin | Brings in |
|---|---|
| `gpsd` | position, track, ground speed, GPS altitude, fix type and accuracy from a `gpsd` daemon |
| `stratux` | GDL90 from a Stratux: ADS-B traffic, into its traffic slot (`traffic_slot`, 1 as shipped) that compute copies into the `TFC*` block, AHRS and ground speed. The receiver's own position, integrity and GPS altitude go to its `STX*` keys, and to a position slot only when `position_slot` is set (commented out as shipped, slot 3), and receiver health and GPS quality come from its `/getStatus` page. AHRS over Wi-Fi drives the attitude display: set `source:` to the receiver's address (the health poll needs it too). Traffic matching `ownship_address` (in the connection file, or top-level in `preferences.yaml.custom`) is not shown. With `fisb: true` (off by default; the receiver needs UAT enabled) it also decodes FIS-B text weather and NEXRAD into the plugin, not into FIX keys; a NetFIX client asks for one station's text weather with `@xweather`, the radar blocks in a box with `@xnexrad`, and the stations with their flight category with `@xstations` ([[NetFIX Protocol]]). See [`doc/plugins/stratux.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/stratux.md) |
| `navigator_adapter` | an external navigator's RS-232 NMEA: position and `EXT*` guidance, see **[[Navigator Adapter]]** |
| `garmin_gnx375` | an alias for `navigator_adapter` with the `garmin_nmea` adapter, kept for existing installs; a new install enables `navigator_adapter` |
| `ifly` | next waypoint (`WPNAME`, `WPLAT`, `WPLON`) from the iFly EFB over UDP; experimental |
| `wx_online` | weather from the internet: METAR, SPECI, TAF, PIREP, AIRMET and SIGMET text from the aviationweather.gov cache files, and the NWS radar mosaic from the Iowa Environmental Mesonet cut into FIS-B NEXRAD blocks, into the same stores the `stratux` plugin fills from FIS-B. No FIX keys; NetFIX `@xweather`, `@xstations` and `@xnexrad` answer them with `"source":"internet"` ([[NetFIX Protocol]]). Needs internet access; does not prove the 978 MHz path. One weather source per installation: it stays idle while `stratux` has `fisb: true`. Off by default. See [`doc/plugins/wx_online.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/wx_online.md) |
| `tfcnet` | traffic from the internet: an adsb.fi (default) or adsb.lol readsb point query round ownship, dead-reckoned into the same `TFC` block the `stratux` plugin fills from a receiver, with `TFCSRC` 2. Late, incomplete and link-dependent; never an alert. It writes its own traffic slot (`traffic_slot`, 2 as shipped), and compute's traffic select draws it while no receiver slot is live; the two are never merged. Off by default; adsb.fi is personal, non-commercial use, cite https://adsb.fi. See [`doc/plugins/tfcnet.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/tfcnet.md) |

A position source writes its own numbered slot (`GPS1LAT`…`GPS3ELLIPSOID_ALT`),
named by `position_slot` in its connection file: `gpsd`, `mavlink`,
`navigator_adapter`, `garmin_gnx375`, `avionicsduino` and `demo` default to
slot 1, the simulators name their slot in their key maps, and `stratux` writes
none unless set. compute's position select copies one slot into `LAT`, `LONG`
and the rest ([[Architecture]] → *The compute plugin*). Two sources on one slot
are refused: the second logs an error naming the holder and writes no
position. Give each receiver its own slot.

### Buses & autopilots
| Plugin | Brings in |
|---|---|
| `canfix` | the **CAN-FIX** bus — bidirectional, and a transponder bridge when `transponder:` is set (`none` as shipped). See **[[CAN-FIX]]** |
| `canaerospace` | CANaerospace engine data (Rotax 912iS / 915iS ECU), listen-only, see **[[CANaerospace Input]]** |
| `dronecan` | DroneCAN v0 sensors; listen-only unless given a node id |
| `avionicsduino` | an AvionicsDuino CAN bus (AHRS, wingtip magnetometer, RDAM air data), listen-only, on its own adapter |
| `mavlink` | an ArduPilot / Pixhawk link, mainly as a GPS, AHRS and air-data source. `ALT` is indicated altitude from the static pressure and `BARO`; `TALT` is the GPS receiver's MSL height (`GPS_RAW_INT`), bad below a 3-D fix. Position goes to the slot `position_slot` names (1 as shipped). It is never an autopilot source and writes no `AP*` key; an `autopilot:` option is retired and only logs a warning. With `inner_loop: true` (off as shipped) it is the `guidance` plugin's inner loop: it flies the targets on `ILCMD` and writes the `IL*` keys, and the `guidance` plugin writes the autopilot keys. It never arms or disarms ArduPlane; the pilot does. See [`doc/plugins/mavlink.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/mavlink.md) |
| `megasquirt` | MegaSquirt ECU over CAN: `TACH1`, `FUELF1`, `H2OT1`, `MAP1`, `THR1` |
| `mgl` | MGL RDAC over CAN |

### Serial EMS & avionics
| Plugin | Brings in |
|---|---|
| `dynon` | Dynon D10/D100 serial stream |
| `mgl_serial` | MGL Avionics serial |
| `grand_rapids_eis` | Grand Rapids Technologies EIS. It writes `BARO` only when the EIS's own baro setting changes, so a setting made on the panel holds until the EIS knob moves |
| `shadin` | Shadin fuel protocol: `FUELF1`, `FUELF2`, `FUELQT` |
| `onspeed` | OnSpeed Gen2 AOA: `AOA` and `AOA.Warn`. Options `attitude` (`PITCH`, `ROLL`), `airspeed` (`IAS`) and `altitude` (`ALT`, corrected to `BARO`) add air data for an installation where OnSpeed is the source; all off by default. See [`doc/plugins/onspeed.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/onspeed.md) |

### Raspberry Pi & panel hardware
| Plugin | Brings in |
|---|---|
| `rpi_bno055` | IMU attitude (BNO055). It adds `PITCHSET`, the installation pitch offset, to the pitch, clamped to +/-10 deg; an old, bad or failed offset is not applied |
| `rpi_bmp085` | barometric pressure and altitude (BMP085) |
| `rpi_mcp3008` | 8-channel SPI ADC, to `VKEY1`…`VKEY8` |
| `rpi_rotary_encoder` | one GPIO encoder writing a counter key, with an optional button-held second key |
| `rpi_button` | GPIO buttons |
| `rpi_virtualwire` | VirtualWire radio receiver for `IAS` / `OAT` |
| `rtl_433` | sensors decoded by `rtl_433` on an RTL-SDR; shipped for tire pressure |
| `sdr_vor` | a VOR or localizer decoded from an RTL-SDR (`rtl_sdr`) into one NAV slot, NAV2 by default: needle, TO/FROM, type and bearing, tuned through `NAV2FREQSET`, `NAV2STDFREQSET` and `NAVCMD2`, and reporting `NAV2FREQ` (the NAV radio contract, `doc/nav_radio_keys.md`). **Supplemental, not a certified nav receiver, day VFR situational awareness**; never presented as a certified, approach or IFR source, and marked supplemental on the HSI (`NAVSUPP`); no glideslope. It refuses to start while the `xplane` plugin writes any key of its slot (`nav_slot`). See [`docs/sdr_vor.md`](https://github.com/billmallard/fix-gateway/blob/dev/docs/sdr_vor.md) |
| `knobster` | Sim Innovations Knobster USB encoder |
| `hidmap` | a plain USB HID knob, button box or switch panel, read through Linux hidraw and mapped to FIX keys by a YAML profile: encoder steps, buttons, selector positions. Off by default; proven with a virtual `uhid` device only, see [`doc/plugins/hidmap.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/hidmap.md) |
| `tessera` | a Tessera touch panel over USB serial as a control head: its keys show FIX values, and a press writes the FIX keys its page file names. `pages:` lists up to 7 page files, each with a rail button down the panel's left edge; the shipped set is the transponder, the moving map, the autopilot, the flight plan, the COM radios, the NAV radios and the audio panel. The plugin also sets the panel's clock to UTC. Off by default; experimental, see [`doc/plugins/tessera.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/tessera.md) |
| `rais` | a RAIS sensor pipeline |
| `X728` / `strom_pi` | Pi UPS boards: power-fail and battery keys, and shutdown after a delay |

## Consumers — send data out
| Plugin | Sends to |
|---|---|
| `netfix` | **the network** — pyEfis, moving maps, control heads, debug clients, over the [[NetFIX Protocol]] (TCP :3490). Loopback only by default; a client on another host needs `host:` set (see the plugin doc) |
| `canfix` | out to CAN-FIX bus nodes (same plugin, both directions) |
| `data_recorder` | every key (or those matching `key_prefixes`) to JSON-lines segments: a new one at each gateway start, each hour and past `segment_bytes`, under a disk cap (`max_bytes`, `min_free`) that prunes the oldest closed segment first, flushed every `flush_seconds`. Optional raw CAN-FIX frame capture beside each segment (`can_frames`, off by default). Off by default. Layout: `src/fixgw/plugins/data_recorder/segments.py`. One gateway run is one flight: `python3 -m fixgw.plugins.data_recorder.g3x RECORDING.json [-o OUT.csv]` converts it to a Garmin G3X Touch CSV data log, one row a second, for FlySto, Savvy and other tools that read G3X logs; `--list FDR_DIRECTORY` lists the runs |
| `db_persister` | keys matching a regex to an HDF5 file — *not wired* |
| `dimmer` | `DIM` to a backlight brightness file |
| `gdl90_out` | EFB apps (ForeFlight and others) over Wi-Fi: GDL-90 by unicast UDP with the panel's position, ForeFlight's AHRS message (`ahrs: true`), and the `TFC` traffic block if `traffic: true`. It sends to tablets found by ForeFlight's discovery broadcast (UDP 63093) and to those listed in `clients:` (port 4000 by default). For a sim or FMS source that writes no accuracy keys, `assumed_accuracy_ft` (unset by default) is sent as the accuracy ForeFlight needs to place ownship and show altitude; never set it with a real GPS. Reads keys, writes none; supplemental only; off by default. See [`doc/plugins/gdl90_out.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/gdl90_out.md) |
| `fpl_exchange` | an EFB app, as a Garmin `.fpl` file: a small web page (port 8080) offers the loaded plan as a download and takes an upload or a pasted route string. An upload becomes a pending plan on the `FPLIMP*` keys, and a route string pending text on `FPLRTE`; neither is flown until the pilot accepts it (see [[Flight Plan Engine]]). The page has no login: set `allow:` to the Wi-Fi network. Off by default. See [`doc/plugins/fpl_exchange.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/fpl_exchange.md) |
| `aircraft_page` | **a phone or laptop browser** on the aircraft's Wi-Fi: a read-only web page (port 8000) whose home page is a diagram of the plugins, the CAN-FIX nodes, the engines and the tanks with their live values, and feed paths when the aircraft profile is delivered, with the gateway's version, every plugin running or not and those that failed to load, every key with its value, flags and writer, the data packs' currency from makerplane-data's status file, the data recorder's files as downloads, each flight also as a G3X CSV (`aircraft_ident:` puts the N-number in its header and file name), and the gateway's recent log. Each page is also JSON, the page's read API. It writes no key, and refuses every method but `GET` and `HEAD`. No login: set `allow:` to the Wi-Fi network. Off by default. See [`doc/plugins/aircraft_page.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/aircraft_page.md) |

## Compute & infrastructure
| Plugin | Does |
|---|---|
| `compute` | **derives keys** — pressure and density altitude, `MAGVAR` from the World Magnetic Model when no other plugin writes it, `wrap360` track, the `NAVSRC` and `GPSSRC` source selects, the position select (`POSSRC`, `POSUSED`) and the traffic select (`TFCSEL`, `TFCUSED`), the wind (`WINDSPD`, `WINDDIR`, `HWIND`, `XWIND`), the transponder's special-code series `XPDRSPECIAL`, and more (see [[Architecture]] → *The compute plugin*) |
| `flightplan` | the GPS navigator: flies a route and writes guidance — see **[[Flight Plan Engine]]** |
| `fuel` | **the fuel computer**: fuel used, remaining, endurance, range and fuel at the destination (`FUELFT`, `FUELUSED`, `FUELREM`, `ENDUR`, `FUELDIFF`, `FUELSTAT`, `FUELRNG`, `FUELDEST`) from the fuel flow `FUELF1`..`FUELFe` and a fuel load the pilot sets with `FUELCMD` = `"<seq> VERB [arg] [@START]"` (`FULL`, `TABS`, `SET <gal>`, `ADD <gal>`, `TANKS`, `SAME`; `@START` on `FULL`, `TABS` and `SET` applies the load as of engine start). `FULL` is the sum of the tanks' `FUELQn.Max`, so set those or it is refused; `TABS` needs `tabs_gal:`. `FUELRNG` and `FUELDEST` charge the miles at the fuel per nm of the basis `FUELEST` names: the last 2 min of settled flight, that basis held, or before the first settle `cruise_ff_gph` and `cruise_tas_kt` if set. With `disagree_gal` and `disagree_s` set (both unset as shipped) CAS raises FUEL DISAGREE and FUEL LOAD > TANKS. An engine run starts above `start_rpm` (500). It never writes a tank key, writes only on the quorum leader, and keeps its state in `state_file` (`{CONFIG}/fuel_state.json`). Each fuel load is a line in `log_file` (`{CONFIG}/fuel_log.jsonl`); `python -m fixgw.tools.fuel_report fuel_log.jsonl --pumped N=GAL` (the gallons pumped at interval N's closing fill) turns it into a K-factor correction for the flow sender. Off by default (`FUEL: false`). See [`doc/plugins/fuel.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/fuel.md) |
| `glide` | **engine-out glide reach**: once a second, 36 radials (`GLDRNG1`..`GLDRNG36`, nm along true bearing 0, 10 .. 350 deg) from the present position at best-glide speed, through the wind and over the installed terrain, and the airports still in reach, nearest first (`GLDAPTCNT`, `GLDAPTj`, `GLDAPTBRGj`, `GLDAPTDISj`, `GLDAPTARRj`; `j` is 5). No ring until `glide_ratio`, `arrival_height_ft`, `turn_bank_deg` and `IAS.Vg` are all set; none has a default, and each of the first three may instead come from the top-level `glide_ratio`, `glide_arrival_height_ft` and `glide_turn_bank_deg`. A stale input or a missing terrain tile fails the whole ring; `GLDSTAT` says why. In a turn the ring stays up on the wind `compute` held from before it (`WINDHELD` true), and `GLDSTAT` marks it held. Writes only on the quorum leader. Off by default (`GLIDE: false`). See [`doc/plugins/glide.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/glide.md) |
| `guidance` | **the guidance computer, for simulators and SITL only**: no servo may be driven through it. It flies the autopilot modes (AP, ROL, HDG, VS, ALT and the capture at the selected altitude, LVL, DISC, FD, and NAV on the flight plan or on a VOR) as the autopilot source, through an inner loop on the `IL*` keys: the `mavlink` plugin with `inner_loop: true`, or `xplane_inner`. It stays off while another autopilot source runs. Off by default (`GUIDANCE: false`). See [`doc/plugins/guidance.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/guidance.md) |
| `xplane_inner` | **X-Plane as the guidance computer's inner loop, for simulators only** (module `fixgw.plugins.xplane.inner`). The guidance computer sends a pitch and a bank (`ATT` on `ILCMD`), and X-Plane's own servos fly them through its flight director override, with its trim. No ArduPlane is in the path. Off by default (`XPLANE_INNER: false`). See [`doc/plugins/guidance.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/guidance.md) |
| `quorum` | leader election between redundant gateways |
| `host_health` | **the display computer's own health**: every `interval` (2 s) its processor temperature, fan speed and heat slowing from Linux sysfs, to `DSPTEMPx`, `DSPFANx`, `DSPSLOWx`, `DSPFANFx` and `DSPHOTx`, `x` being `box:` (1 as shipped; `x` in `database/variables.yaml`, 2). CAS raises DISPLAY FAN (advisory) when the fan should be turning and has been below `fan_min_rpm` (100) for `fan_delay` (30 s), and DISPLAY HOT (caution) within `hot_margin` (5 C) of the temperature where the processor slows itself. A sensor the computer lacks is written `fail`, so its line stays silent. On by default (`HOST_HEALTH: true`) |
| `annunciate` | sets a key's `annunciate` flag when it crosses its alarm limits (`lowAlarm`/`highAlarm` by default). A key may be named with a database variable (`CHTec` is every cylinder of every engine). In the shipped config each cylinder's low CHT and EGT alarm waits, from engine start, until that cylinder first reads above its low alarm (plus its deadband) or `IAS` reaches `IAS.Vgnd`; high alarms do not wait. `TACH1.warmup` is no longer read |
| `cas` | **crew alerting**: watches the keys its catalogue names and publishes the sorted warning, caution and advisory list (`CASMSG1`..`CASMSG12`, `CASCNT`, `CASTOP`, `CASSEQ`) and `NAVFAIL`. A display acknowledges by writing the `CASSEQ` it shows to `CASACK`, and a panel button can write `CASACKBTN`; on by default, see [`doc/plugins/cas.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/cas.md) |
| `audio` | **the audio panel's state**: per headset station (`h` in `database/variables.yaml`, 1 to 8, 4 shipped) the mic select, radio listens, intercom isolation, volume and alert level, whether it hears the AUX (music) input and at what level, and for the aircraft the intercom mode and squelch and the AUX duck (`AUD*` keys). A head asks with one command channel, `AUDCMD` = `"<seq> VERB args"` (`MODE`, `MIC`, `LISTEN`, `ISO`, `VOL`, `VOLSTEP`, `ALRTV`, `ALRTSTEP`, `SQL`, `SQLSTEP`, `AUX`, `AUXV`, `AUXSTEP`); the plugin applies each request in order, refuses one that would leave the pilot without the COM their mic selects or the crew without alerts, then bumps `AUDSEQ`. The state is saved to `state_file` (`{CONFIG}/audio_state.json`) and restored at start. `mixer:` is `none`, `icom1` or `xplane`; blank reads a top-level `audio_mixer:` in `preferences.yaml.custom`, else `none`. `aux_duck:` (dB, 10 to 15) is how far the mixer lowers the AUX input at a seat while a COM that seat hears carries traffic; blank reads `audio_aux_duck:`, else 12. `AUDPATH` reports the audio path for a display. **Operating constraints:** any `MODE` press resets every seat it gives the radios to COM1 and COM2 on, NAV1, NAV2 and ADF off and the marker as at first boot, so a receiver a crew member added (NAV1 for an ident) has to be selected again; and at first boot COM2 is not heard although the mode is ALL, until the first ALL press. Off by default (`AUDIO: false`). See [`doc/plugins/audio.md`](https://github.com/billmallard/fix-gateway/blob/dev/doc/plugins/audio.md) |
| `command` | an interactive console on the gateway's terminal (read, write, list, subscribe, flag) |
| `state_persist` | persists pilot **selections** across restarts: in the shipped config `NAVSRC`, `GPSSRC`, `POSSRC`, the moving-map declutter level, layer, style, radar, METAR, traffic and glide ring keys (`MAPDCLTR`, `MAPAIRPORTS` and the like), the X-Plane crossfill switch `XFILL`, and the AHRS pitch offset `PITCHSET` |
| `system` | the clock: `TIMEZ*` and `TIMEL` keys, once a second |

## Templates
- **`skel.py`** — the annotated starting point for a new plugin.
- **`test.py`** — a minimal plugin used in the test suite.

## Enabling & the golden rule

Set a plugin's flag under `enabled:` in `preferences.yaml.custom` to load it,
or clear it to unload it (**[[Configuration]]**). And before enabling two
**sources**, confirm they don't write the same keys — two writers on one key
fight (last-writer-wins).
[`src/fixgw/database/writers.yaml`](https://github.com/billmallard/fix-gateway/blob/dev/src/fixgw/database/writers.yaml)
lists, for each key, the plugins that write it, and for some plugins the keys
they need. It is a record only: the gateway does not load it. From a
repository checkout, `python tools/check_provider_coverage.py
preferences.yaml.custom` lists each key an enabled plugin needs that no enabled
plugin writes, and exits 1 if there is one. It also warns, and exits 1, when a
setting stands in for a key beside a live position source: for example
`gdl90_out`'s `assumed_accuracy_ft` with a GPS navigator enabled, since the
setting is for sim sources and never for a real GPS.
