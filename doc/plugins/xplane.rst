===================================
X-Plane Flight Simulator Plugin
===================================

This plugin connects FIX-Gateway to the
`X-Plane <https://www.x-plane.com>`_ flight simulator over UDP.  It lets
X-Plane act as a data *source* -- so a pyEfis display (or any other FIX client)
can be developed and exercised against the simulator -- and as a data *sink*,
so the EFIS can write selected values back into X-Plane.  The headline use of
the write path is **nav-source follow**: when the pilot selects GPS / NAV1 /
NAV2 on the EFIS, the plugin tells X-Plane which source to drive its HSI from,
and X-Plane's own autopilot follows the EFIS (see `Nav-source selection and
autopilot follow`_ below).

The plugin is **data-driven**.  The mapping between X-Plane's data and FIX
database keys is declared entirely in the plugin's configuration block -- new
values are wired up by editing YAML, with no code changes.  The shipped
``connections/xplane.yaml`` is heavily commented and is the best line-by-line
reference; this page explains the concepts and each configuration section.

.. warning::

   **One key, one writer.** Do not enable this plugin together with the
   ``demo`` plugin. Both write attitude, air data and position, and
   FIX-Gateway does not choose between sources. The plugin refuses to start,
   and logs why, if ``demo`` is loaded. ``DEMO`` is enabled in the stock
   ``preferences.yaml``, so disable it in ``preferences.yaml.custom`` when you
   enable ``XPLANE``. (The ``fgfs`` plugin refuses to start beside this one.)

Data paths
==========

Data moves in four ways, each its own configuration section:

* ``recv`` -- *X-Plane to FIX* via X-Plane's indexed *Data Output* UDP stream.
* ``datarefs`` -- *X-Plane to FIX* via named datarefs requested with the
  ``RREF`` protocol (for values the indexed Data Output rows do not carry).
* ``dataref_writes`` -- *FIX to X-Plane* via named-dataref ``DREF`` writes,
  transmitted on change.
* ``send`` -- *FIX to X-Plane* via the indexed Data Output control stream
  (disabled by default; see the warning below).

Setting up X-Plane
==================

In X-Plane open **Settings -> Data Output** (named *Net Connections* in older
versions) and:

#. Enable **Send network data output** to the IP of the machine running
   FIX-Gateway, at the port you set as ``udp_in`` below.
#. Check the *Data Set* rows you intend to map.  The index numbers used in the
   ``recv`` section correspond to these rows, and the eight columns of each row
   map to the eight slots of that index.
#. In **Settings -> Network -> UDP Ports**, note the **legacy** receive port
   (default ``49000``).  FIX-Gateway sends control writes and both ``RREF`` and
   ``DREF`` dataref traffic there as ``udp_out``.  The newer "Port we receive
   on" (default ``49010``) does **not** accept the ``RREF`` protocol, so the
   legacy port must be used.

.. note::

   X-Plane must allow inbound UDP on ``udp_out`` through the host firewall, or
   the requests are silently dropped.  (X-Plane's outbound Data Output still
   flows, so ``recv`` can appear to work while ``datarefs`` / ``dataref_writes``
   do nothing -- check the firewall first.)

Configuration
=============

::

  xplane:
    load: XPLANE
    module: fixgw.plugins.xplane

    # IP of the machine running X-Plane -- the destination for FIX -> X-Plane
    # writes and for RREF/DREF dataref requests.
    ipaddress: 127.0.0.1

    # Local UDP port FIX-Gateway BINDS to receive X-Plane's Data Output.
    udp_in:  49001
    # X-Plane's LEGACY receive port -- where FIX-Gateway SENDS data, RREF and
    # DREF.  Must be the legacy port (default 49000), not the newer 49010.
    udp_out: 49000

    # Seconds between FIX -> X-Plane control bursts (0.1 = 10 Hz).
    send_interval: 0.1

    # RREF stream rate, Hz (how often X-Plane sends subscribed datarefs back).
    dataref_hz: 10

    # Seconds between re-sends of every RREF subscription.  X-Plane forgets
    # its subscriptions when it exits, so this is what makes an X-Plane started
    # after FIX-Gateway, or restarted under it, stream without a gateway
    # restart.  A repeat subscription is a no-op to a running X-Plane.
    rref_resubscribe: 5.0

    # Position from X-Plane's RPOS message, in double precision, at this rate
    # in Hz.  0 or absent: off.  One gateway per X-Plane only.  See "RPOS --
    # position in double precision".
    rpos_hz: 0

    # The aircraft profile whose per-tank unusable fuel comes off every
    # FUELQn this plugin writes.  Absent: tank contents are written unchanged.
    tank_unusable: ~/makerplane/pyefis/config/aircraft_profile.json

Tank quantity reads usable fuel
-------------------------------

``FUELQn`` reads usable fuel, and ``FUELQn.Max`` is capacity minus unusable
(``doc/fuel_computer.md``, "Tank quantity").  X-Plane's
``sim/cockpit2/fuel/fuel_quantity[n]`` is the whole contents of the tank, so
with ``tank_unusable`` set the plugin writes ``FUELQn`` as contents minus the
tank's ``unusable`` from the profile's ``meta.fuel`` (slot ``n``), never below
0.  Zero on the gauge is then the calibrated zero of 14 CFR 25.1337(b)(1): only
the unusable supply is left.  A tank the profile does not list, or lists with
no unusable fuel, and a missing profile, all write the contents unchanged.  The
profile is re-read within 5 s of a change; each converted tank is logged at
INFO.

recv -- indexed Data Output (X-Plane to FIX)
--------------------------------------------

Each key under ``recv`` is an X-Plane Data Output *index*; its value is a list
of up to eight FIX keys, one per slot, in the same order X-Plane lists that
row's columns.  Use ``_`` (or ``x`` / blank) to skip a slot.

::

  recv:
    # idx 3 -- Speeds: [Vind_kias, Vind_keas, Vtrue_ktas, Vtrue_ktgs, ...]
    3:  [IAS, _, TAS, GS, _, _, _, _]
    # idx 17 -- Pitch, roll, headings: [Pitch, Roll, Hdg_true, _, Hdg_mag, MagVar, _, Track]
    17: [PITCH, ROLL, _, _, HEAD, MAGVAR, _, _]
    # idx 20 -- Position: [lat, lon, alt_ft_msl, alt_ft_agl, ...]
    20: [LAT, LONG, ALT, AGL, _, _, _, _]

datarefs -- RREF subscriptions (X-Plane to FIX)
-----------------------------------------------

For values the indexed rows do not carry -- notably the nav-radio OBS course and
lateral/vertical deflection the HSI needs -- subscribe to X-Plane datarefs by
name.  FIX-Gateway issues an ``RREF`` request for each, so X-Plane needs no
extra Data Output checkboxes.  Four forms are accepted:

* ``FIX_KEY: dataref`` -- written to the key as-is.
* ``FIX_KEY: [dataref, scale]`` -- written multiplied by ``scale``.
* ``FIX_KEY: [dataref, scale, offset]`` -- written as ``value * scale +
  offset``, for a unit with a different zero.  degF to degC is
  ``[dataref, 0.555556, -17.7778]``.
* ``FIX_KEY: [dataref, {code: value, ...}]`` -- for an enumerated dataref whose
  X-Plane codes are not the FIX key's.  The raw value is rounded and looked up;
  a code not listed writes ``0``.

An array element is named with its index, ``dataref[n]``.  Quote it inside a
``[...]`` list, where YAML would otherwise read the brackets.

::

  datarefs:
    # X-Plane hdef is +/-2.5 dots full scale; the HSI needle is +/-1.0, so
    # scale by 0.4 (use -0.4 to flip the deflection sense).
    GPSCRS:  sim/cockpit/radios/gps_course_degtm
    GPSCDI:  [sim/cockpit/radios/gps_hdef_dot, 0.4]
    NAV1CRS: sim/cockpit/radios/nav1_obs_degm
    NAV1CDI: [sim/cockpit/radios/nav1_hdef_dot, 0.4]
    HEADBUG: sim/cockpit/autopilot/heading_mag
    # X-Plane navaid codes 3=VOR, 4=ILS, 5=LOC onto NAV1TYPE's 1=VOR, 2=LOC.
    NAV1TYPE: ["sim/cockpit/radios/nav_type[0]", {3: 1, 4: 2, 5: 2}]

**Engine and fuel gauges.**  The shipped ``xplane.yaml`` maps engine 1 and
tanks 1 and 2 (XPENG1).  Multi-engine aircraft and further tanks are not
mapped.

* ``TACH1``: ``sim/cockpit2/engine/indicators/engine_speed_rpm[0]``
* ``MAP1``: ``sim/cockpit2/engine/indicators/MPR_in_hg[0]``
* ``OILP1``: ``sim/cockpit2/engine/indicators/oil_pressure_psi[0]``
* ``OILT1``: ``[sim/cockpit2/engine/indicators/oil_temperature_deg_C[0],
  0.555556, -17.7778]`` (degF to degC; see below)
* ``CHT11`` to ``CHT16``: ``sim/flightmodel2/engines/CHT_CYL_cel[0]`` to ``[5]``
* ``EGT11`` to ``EGT16``: ``sim/flightmodel2/engines/EGT_CYL_cel[0]`` to ``[5]``
* ``FUELF1``: ``[sim/cockpit2/engine/indicators/fuel_flow_kg_sec[0], 1322.78]``
* ``FUELP1``: ``sim/cockpit2/engine/indicators/fuel_pressure_psi[0]``
* ``FUELQ1``, ``FUELQ2``: ``[sim/cockpit2/fuel/fuel_quantity[0], 0.367437]``
  and ``[1]``

The units rule: the FIX keys are degC, psi, inHg, gal and gal/hr, whatever the
aircraft's gauges show.

* CHT and EGT come from the ``flightmodel2`` ``*_CYL_cel`` datarefs, which are
  always degC.  The ``cockpit2`` ``*_CYL_deg_cel`` datarefs follow the
  aircraft's ``_CHT_is_C`` and ``_EGT_is_C`` and read degF on some aircraft.
* Oil temperature has no always-Celsius dataref.  ``oil_temperature_deg_C`` is
  in the unit the aircraft's ``.acf`` sets with ``_oilT_is_C``.  The shipped row
  converts degF to degC with the offset form, for the SR22, which sets
  ``_oilT_is_C 0``.  For an aircraft that sets ``_oilT_is_C 1``, map the plain
  dataref instead.  The plugin does not read ``_oilT_is_C``.
* X-Plane gives fuel in kg.  At 6.0 lb per US gallon of avgas a gallon is
  2.72155 kg, so quantity scales by 0.367437 and flow (kg/s to gal/hr) by
  1322.78.

``TALT``, the geometric MSL height the SVS camera reads, is written by every
position source.  When the config maps ``LAT`` (in ``recv`` or ``datarefs``)
but nothing to ``TALT``, as a config copied before TALTSRC1 does, the plugin
subscribes ``sim/flightmodel/position/elevation`` for it, in feet, and logs
that it did.

A key has one path.  When a key is mapped both by a ``recv`` slot and under
``datarefs``, the plugin keeps the dataref, ignores the slot, and logs a
warning naming both (XPDUP1, fix-gateway#553).  With both left in, the two
streams take turns writing the key at about 20 Hz each, and a slot need not
carry the same quantity as the dataref.  On 2026-12-14 this made the attitude
indicator flicker: Data Output row 17's pitch and roll are X-Plane's
``true_theta`` and ``true_phi``, against the local vertical, while
``sim/flightmodel/position/theta`` and ``phi`` are in the sim's flat frame,
a few tenths of a degree away.  To read attitude by dataref, use the ``true_``
pair.

Matched by capture in X-Plane 12: row 4 is ``[Mach, _, VVI, ?, g_nrml,
-g_axil, g_side, _]``, so ``ALAT`` is slot 6.

RPOS -- position in double precision (X-Plane to FIX)
-----------------------------------------------------

Row 20 and the RREF datarefs carry latitude and longitude as 32-bit floats.  A
float32 holds a latitude in the contiguous US to 0.42 m and a longitude to
about 0.7 m, so position read that way moves on that grid, not along the
aircraft's path.  On short final the SVS runway stepped with it (pyEfis
#1049), and the map and the flight plan's cross-track distance carry the same
steps.

With ``rpos_hz`` set, the plugin requests X-Plane's ``RPOS`` message at that
rate (XPPOS1, fix-gateway#793).  ``RPOS`` carries longitude, latitude and
elevation above MSL (metres) as doubles, then height above ground, pitch, true
heading, roll, the velocity east, up and south, and the three body rates as
floats.  The plugin writes position slot 1 from the doubles: ``GPS1LAT``,
``GPS1LONG`` and ``GPS1TALT`` (feet), in double precision through to the bus.
Compute's position select copies them into ``LAT``, ``LONG`` and ``TALT`` as
before.

* **One path.**  Row 20's latitude and longitude slots and the ``GPS1TALT``
  dataref are then not read; the plugin names them in one warning at start, as
  it does for a slot a dataref reads.  The shipped config keeps them, so they
  carry position whenever ``rpos_hz`` is 0.
* **Kept alive like RREF.**  The request is re-sent every ``rref_resubscribe``
  seconds, so an X-Plane started late or restarted streams again, and
  ``rpos_hz`` 0 is sent when fixgw stops.
* **Slot 1 only.**  If another source holds position slot 1, ``RPOS`` is not
  requested.
* **Not read from it:** attitude (the DATA rows carry it), and ``GPS1GS`` and
  ``GPS1TRACK``, which rows 3 and 18 already write by one path each.

* **One gateway per X-Plane.**  X-Plane keeps a single RPOS stream.  The
  latest request takes it from whoever had it, and a rate-0 request from
  anyone stops it, even from a program that never asked for it (measured on
  X-Plane 12, 2026-12-28, ``doc/evidence/aer-9189-xppos1/two/``).  Two
  gateways with ``rpos_hz`` set on one sim take position from each other at
  each re-request, and one stopping cuts the other off until its next
  re-request.  When RPOS falls silent while the sim still sends its other
  data, the plugin says so once, and again when it is back.

The shipped config leaves it off (``rpos_hz: 0``), because private gateways
and test kits copy the shipped config and would take the stream from the
gateway feeding the glass.  Set it in that one gateway; 20 Hz is about the
rate X-Plane sends Data Output to the bench.

dataref_writes -- DREF writes (FIX to X-Plane)
----------------------------------------------

Each ``FIX_KEY: dataref`` entry sends the FIX key's current value to a named
X-Plane dataref as a ``DREF`` packet, **on change** (the plugin tracks the last
value sent and only transmits when it differs).  This reuses the same UDP
socket as the rest of the plugin.

``FIX_KEY: [dataref, {code: value}]`` sends an index key in X-Plane's own
numbering, as the ``{code: value}`` form of ``datarefs`` reads one: the
rounded FIX value is looked up and the table's value is sent.  A code the
table does not list sends nothing, with a warning once per code.  The encoding
is this plugin's, so no catalog key carries X-Plane's numbering (PROV3).

::

  dataref_writes:
    NAVSRC: [sim/cockpit2/radios/actuators/HSI_source_select_pilot, {0: 0, 1: 1, 2: 2, 3: 2}]

An ``xplane.yaml`` edited before PROV3 that still names the retired
``XPHSISRC`` sends ``NAVSRC`` through that table instead, and says so once in
the log.

send -- indexed control output (FIX to X-Plane)
-----------------------------------------------

The mirror of ``recv``: each index maps FIX keys onto the eight slots of an
X-Plane Data Output control row, so hardware (a throttle/mixture quadrant, an
autopilot, etc.) publishing those FIX keys can *drive* the simulator.

.. warning::

   ``send`` is **disabled by default** and should stay that way for an ordinary
   X-Plane -> pyEfis test.  These rows are transmitted every ``send_interval``;
   if the mapped FIX keys are not actively driven by real hardware they read
   ``0`` and will command X-Plane's throttle **closed** and mixture to
   **cutoff**, killing the engine.  Only enable it when genuine hardware is
   publishing those keys.

Nav-source selection and autopilot follow
=========================================

In a real panel the EFIS is an active node in the navigation system: the pilot
selects which navigation source (GPS, NAV1, NAV2) the HSI displays, and the EFIS
publishes *that selected source's* guidance onto canonical FIX keys
(``COURSE`` / ``CDI`` / ``GSI``) that both the HSI **and the autopilot** read.
This plugin lets the same selection drive X-Plane so the simulator's native
autopilot tracks whatever the EFIS has selected.

The mechanism uses this plugin together with the :doc:`compute` plugin's
``select``:

#. A button on the EFIS cycles the ``NAVSRC`` selector key
   (``0`` = NAV1, ``1`` = NAV2, ``2`` = GPS).
#. The compute plugin's ``select`` function routes the chosen source's
   per-source keys (``NAV1CRS`` / ``NAV2CRS`` / ``GPSCRS``, etc., populated by
   the ``datarefs`` section above) into the canonical ``COURSE`` / ``CDI`` /
   ``GSI`` keys.  ``NAV1TYPE`` / ``NAV2TYPE`` are selected into ``NAVTYPE``
   the same way, which the HSI reads to label the source ``VOR1`` or ``LOC1``
   rather than ``VLOC1``.
#. ``dataref_writes`` sends ``NAVSRC`` out to
   ``sim/cockpit2/radios/actuators/HSI_source_select_pilot`` through its table,
   so X-Plane switches its HSI source and its autopilot follows.  ``NAVSRC``
   already matches X-Plane's ordering (``0`` = NAV1, ``1`` = NAV2, ``2`` =
   GPS), and a second GPS (``3``) goes to X-Plane's one GPS.

::

  EFIS button -> NAVSRC --select--> COURSE/CDI/GSI  (HSI + autopilot read these)
                       \--table---> DREF --> X-Plane HSI source + AP

See the :doc:`compute` plugin page for the ``select`` function definition, and
``connections/compute.yaml`` for the shipped rules.

adf -- X-Plane as the ADF receiver
==================================

With ``adf: {enabled: true}`` the plugin is the receiver behind roadmap 9.1's
ADF block (ADF1, AER-6955). It subscribes its own datarefs; do not add ADF rows
to ``datarefs`` or ``dataref_writes``.

* ``ADF1RB``, the relative bearing, from
  ``sim/cockpit2/radios/indicators/adf1_relative_bearing_deg``, wrapped to
  ``[0, 360)``. It is ``fail`` while the sim's ADF is OFF or in ANT, which
  measure no bearing, and ``bad`` while
  ``sim/cockpit2/radios/indicators/adf1_nav_id`` is empty (no station heard).
* ``ADF1MODE`` from ``sim/cockpit2/radios/actuators/adf1_power``: 0 off, 1
  antenna, 2 on and 3 tone read as OFF, ANT, ADF and BFO. 4 (test) has no
  ``ADF1MODE`` value and is written ``fail``, with the bearing. A pilot's mode
  request on the bus (the panel's ANT/ADF/BFO, ADF3) is written to the same
  dataref and held as a tune is; the bearing follows the mode the sim is in.
* ``ADF1FREQ``, kHz, from ``sim/cockpit2/radios/actuators/adf1_frequency_hz``
  times ``frequency_scale``. A pilot change on the bus is written to the same
  dataref and held on the bus until the sim shows it, or for 2 s, so a reply
  already in flight does not undo the tune.

Nothing is written while X-Plane is silent, so the keys go old by their tol.
The :doc:`compute` plugin makes ``ADF1BRG = wrap360(HEAD + ADF1RB)`` and routes
it to a bearing pointer at ``BRGnSRC = 4``.

::

  adf:
    enabled: true
    frequency_scale: 1.0

com -- X-Plane as the COM radios
================================

With ``com: {enabled: true}`` the plugin is the radio behind
``database/com_radio.yaml`` for COM1 and COM2 (TESS6, AER-7228). It subscribes
its own datarefs; do not add COM rows to ``datarefs`` or ``dataref_writes``.

* ``COMACTFREQd`` and ``COMSTDFREQd``, MHz, from
  ``sim/cockpit2/radios/actuators/com#_frequency_hz_833`` and
  ``com#_standby_frequency_hz_833`` (kHz, times ``frequency_scale``). A value
  outside 118.000 to 137.000 is written ``fail``, not clamped.
* ``COMACTNAMEd`` and ``COMSTDNAMEd``: X-Plane names no frequency, so the
  adapter keeps the name a tune gave it. ``COMACTNAMESETd`` written within
  1 s of ``COMACTFREQSETd`` (either order, as pyEfis's frequency lists write
  them) names that active tune. The name moves to standby on a swap and shows
  only while the sim reports that frequency on that side. Any other frequency
  (the knob, X-Plane's own panel) has an empty name, so the database's initial
  "Emergency" never sits beside a frequency it does not name.

The pilot's requests go to the sim, each as it is written (a database
callback), so the same frequency asked for twice is sent twice:

* ``COMACTFREQSETd`` and ``COMSTDFREQSETd`` (kHz, 0 ignored) are written to
  the active and standby dataref. A request outside 118000-137000 kHz is
  refused with a warning, not sent: the int key stores a list entry of
  ``122.900`` as ``122``.
* A knob spun fast writes a standby tune per detent. Of the standby tunes
  queued for a radio between two of its commands, only the newest is sent, so
  the sim never replays a backlog. Tunes are never merged across a ``SWAP``:
  tune A, ``SWAP``, tune B sends the newest A, the swap, then B.
* ``COMCMDd`` is the radio's command channel, ``"<seq> VERB [arg]"`` as
  ``FPLCMD`` is. ``SWAP`` sends ``sim/radios/com#_standy_flip`` (X-Plane's
  spelling), once per write, so two SWAP commands are two swaps. Any other
  verb, or a line with no seq or no verb, is refused with a warning.

The bus shows the frequencies the sim reports, never the request, so a
request the sim refuses never shows. X-Plane has no COM transmit, receive,
volume, squelch or signal level, so ``COMACTTXd``, ``COMACTRXd`` and the rest
are not written and stay old. Nothing is written while X-Plane is silent.

::

  com:
    enabled: true
    radios: [1, 2]
    frequency_scale: 1.0

nav -- X-Plane as the NAV radios
================================

With ``nav: {enabled: true}`` the plugin is the radio behind the NAV radio
keys for NAV1 and NAV2 (NAVR1, AER-7529; ``doc/nav_radio_keys.md``). It
subscribes its own datarefs; do not add NAV frequency rows to ``datarefs`` or
``dataref_writes``. The ``sdr_vor`` plugin refuses to start when this plugin
writes any key of its slot, and names them: leaving NAV2 to it takes
``radios: [1]`` and no NAV2 or VOR2 rows in ``datarefs``.

* ``NAVnFREQ`` and ``NAVnSTDFREQ``, MHz, from
  ``sim/cockpit2/radios/actuators/nav#_frequency_hz`` and
  ``nav#_standby_frequency_hz`` (10 Hz units, times ``frequency_scale`` for
  kHz). A value outside 108.00 to 117.95 is written ``fail``, not clamped.
* ``NAVnID`` from ``sim/cockpit2/radios/indicators/nav#_nav_id``, the first
  four bytes: the station the sim's receiver hears. While it is empty the key
  is written empty and ``bad``.

The pilot's requests go to the sim, each as it is written (a database
callback):

* ``NAVnFREQSET`` and ``NAVnSTDFREQSET`` (kHz) are written to the active and
  standby dataref. A request that is not a 50 kHz channel in 108000-117950 kHz
  is refused with a warning, not sent; X-Plane cannot tune no frequency, so 0
  is refused too. Of the standby tunes queued between two commands, only the
  newest is sent, as for COM.
* ``NAVCMDn`` = ``"<seq> SWAP"`` sends ``sim/radios/nav#_standy_flip``
  (X-Plane's spelling), once per write. Any other verb, or a line with no seq,
  is refused with a warning.

The bus shows what the sim reports, never the request. A request is pending
until the sim shows it, or for 2 s; while it is pending, that side keeps the
value it showed last (still written, so still fresh), so the bus never shows
a frequency the knob has already left. A swap holds both sides until both have
moved, so the bus never shows it half done. A request not shown by then is
logged and let go. A tune made in the sim, with nothing pending, shows at once.
Nothing is written while X-Plane is silent.

::

  nav:
    enabled: true
    radios: [1, 2]
    frequency_scale: 10.0

xpdr -- X-Plane as the transponder
==================================

With ``xpdr: {enabled: true}`` the plugin is the transponder behind the
transponder keys (XPDR1, AER-8407; ``doc/transponder_keys.md``). Off in the
shipped file. It subscribes its own datarefs; do not add transponder rows to
``datarefs`` or ``dataref_writes``.

* ``XPDRCODE`` from ``sim/cockpit2/radios/actuators/transponder_code``. A
  code with a digit 8 or 9 is written ``fail``.
* ``XPDRMODE`` from ``sim/cockpit2/radios/actuators/transponder_mode``: off,
  standby, on and alt straight (0-3), test (4) as TEST (5), GND (5) as GND
  (4), TA only and TA/RA (6, 7) as ALT (3). Another value is written ``fail``.
* ``XPDRREPLY`` from ``sim/cockpit/radios/transponder_light`` while the mode
  replies (ON, ALT, GND, TEST), false in OFF and STBY, where X-Plane's light
  keeps blinking (XPB-031). ``XPDRIDENT`` from
  ``sim/cockpit2/radios/indicators/transponder_id``.
* ``XPDRFLTID`` from ``sim/cockpit2/radios/actuators/flight_id``, eight
  bytes.
* With ``sim/operation/failures/rel_xpndr`` at 6 (failed) every key above is
  written ``fail``. X-Plane has no transponder altitude or ADS-B Out state, so
  ``XPDRALT`` and ``XPDRADSB`` are not written.

The pilot's requests go to the sim over ``XPDRCMD`` = ``"<seq> VERB [arg]"``,
each as it is written:

* ``CODE dddd`` writes the code; ``VFR`` writes ``vfr_code``. A code that is
  not four digits 0-7 is refused with a warning, not sent.
* ``MODE OFF|STBY|ON|ALT|GND`` writes the mode.
* ``IDENT`` sends ``sim/transponder/transponder_ident``, once per write.
* ``FLTID id`` writes the flight ID byte by byte: up to 7 letters and digits,
  X-Plane's limit; longer is refused.
* Any other verb, or a line with no seq, is refused with a warning.

The bus shows what the sim reports, never the request. After a code or mode
request the key keeps the value it showed last (still written, so still
fresh) until the sim shows the one asked for, or for 2 s; then it is logged
and let go. Nothing is written while X-Plane is silent. ``vfr_code`` must be
four digits 0-7, or the adapter stays off and logs it at start.

::

  xpdr:
    enabled: false
    vfr_code: 1200

audio -- X-Plane as the audio panel's mixer
===========================================

With ``audio: {enabled: true}``, or with no ``enabled`` and a top-level
``audio_mixer: xplane`` in ``preferences.yaml.custom``, the plugin stands in
for the audio panel's mixer on the sim bench (AUD1, AER-7360), beside the ``audio`` plugin with
``mixer: xplane`` (see ``audio.md``). The ``audio`` plugin owns the state; the
mixer has no controls of its own, so this is a sink with a read-back, not the
echo rule (brief ``doc/audio_panel_keys.md``, section 7.2). It subscribes its
own datarefs; do not add them to ``datarefs`` or ``dataref_writes``.

* When ``AUDSEQ`` moves, stations 1 and 2's state goes to X-Plane's pilot and
  copilot audio panels: ``AUDhMIC`` to ``audio_com_selection`` (6 COM1, 7
  COM2) and ``audio_com_selection_man_copilot``, and for each receiver
  ``AUDh<source>`` (AUD0d) to ``audio_selection_com1`` ... ``_adf1`` and
  ``audio_marker_enabled`` (with ``_copilot`` for station 2). A mic select of
  0 is not sent: X-Plane has no "none". ``audio_selection_com_auto`` (and the
  copilot's) is held at 0, so X-Plane changes no listen switch on its own.
* The same datarefs are read back. When all of them, heard after the block
  was sent, hold it, ``AUDACK`` is written that ``AUDSEQ``. ``AUDACK`` never
  comes from what was sent.
* A switch clicked in the sim's cockpit writes ``AUDACK`` 0 at once, and is
  sent back once it has stayed off the block for 1 s (logged once).
  ``AUDACK`` takes the ``AUDSEQ`` again when X-Plane holds the block; a
  departure longer than 2 s reads NOT APPLIED on ``AUDPATH``.
* ``AUDMIXER`` is written 3 (SIM) every 0.5 s while X-Plane answers.

Nothing is sent or written until the ``audio`` plugin has written ``AUDSEQ``.
Stations 3 to 8, the intercom, isolation, the levels, the alerts and the AUX
(music) input are gateway state only: X-Plane models none of them. An AUX
request (AUD0e) sends no dataref, and ``AUDACK`` still follows its
``AUDSEQ``. The copilot's datarefs are
X-Plane 12 and later.

::

  audio:
    enabled: true
    stations: [1, 2]

crossfill -- the flight plan to X-Plane's navigator
===================================================

With ``crossfill: {enabled: true}`` the plugin sends the plan the engine has
loaded to X-Plane's own navigator, so the sim's G1000 (or GNS 530, or FMS)
holds the route the glass flies (FPLX4, AER-7315; design: AeroCommons brief
FPLX1, ``makerplane/briefs/xplane_fpl_sync.md`` sections 3, 4, 5 and 8). With
``XFILL`` 1 it sends only: an edit made in the sim is logged and reported. With
``XFILL`` 2 an edit made in the sim is brought back too: see "The way back"
below (FPLX6).

**The in-sim plugin.** The flight plan can only be read and written from inside
X-Plane, so this needs `xplane-fpl-bridge
<https://github.com/billmallard/xplane-fpl-bridge>`_ installed in
``X-Plane 12/Resources/plugins/`` (X-Plane 12.1 or later; its ``docs/INSTALL.md``).
It listens on TCP port 49820, on 127.0.0.1 unless its ``config.txt`` says
``bind = <LAN address>``. Where fix-gateway runs on another machine, set that
address and open inbound TCP 49820 on the X-Plane machine from the gateway's
machine only: the link has no authentication, so anything that can reach the
port can load a plan into the sim.

**What is sent, and when.** Each new ``FPLLDSEQ``: the commit the engine
accepted. A commit the engine refuses leaves ``FPLLDSEQ`` where it was and is
never sent. Also on connect, and when ``XFILL`` goes from 0 to 1, unless
X-Plane already holds the plan. A plan is compared by content (the check
below, and each entry's airway), never as text, because X-Plane rewrites the
text it saves; so a plan the sim already holds is not sent again. Only on the
ground: see "Not in flight" below.

* The departure and destination airports (``ADEP`` and ``ADES``), always both:
  the first and last fix of the plan's waypoint and airway segments must be
  airports, or nothing is sent (``XP NO DEPARTURE AIRPORT``,
  ``XP NO DESTINATION AIRPORT``). X-Plane given no ``ADES`` writes the origin as
  the destination and drops the route.
* Waypoints, and user and map points as lat/lon entries. X-Plane keeps 5
  characters of a user waypoint's ident, so a longer one is cut to 5.
* Airways, fix by fix, with the airway in the via column. X-Plane is never
  asked to expand one.
* SIDs, STARs and approaches by their coded idents (FPLX7): ``SID``,
  ``SIDTRANS`` and ``DEPRWY``, ``STAR`` and ``STARTRANS``, ``APP``, ``APPTRANS``
  and ``DESRWY``, from the segment table's ``FPLSfPID``/``TRN``/``RWY``
  (``doc/flightplan_keys.md``). X-Plane builds their legs from its own
  navdata. A procedure row without a ``PID`` (a procedure the pilot has cut,
  or one a pyEfis from before FPLX7 wrote on an empty bus) is left out, the
  state reads partial, and the message names the first part left out
  (``XP NO SID``, ``XP NO STAR``, ``XP NO APPROACH``). Such a pyEfis can also
  leave an earlier commit's codes on a procedure row; the leg check below
  then rolls the plan back by name. Altitude and speed constraints are never
  sent.
* At most 100 entries; a longer plan is refused (``XP TOO LONG 102``).

**The check.** The in-sim plugin saves X-Plane's plan, loads ours, waits for the
navigator to settle (4 s) and reads every entry back. The plan stays only if
every entry is there, in order, with the type we sent and within 0.5 nm of our
position (1 nm for an airport). Otherwise the plugin is told to roll back, and
X-Plane keeps the plan it had. X-Plane does not refuse a fix its database
lacks: it loads it as a lat/lon point with our ident and position, which the
type check catches.

A procedure's legs are checked leg for leg against our slots, by ident and
position: a SID's and a STAR's in X-Plane's primary plan around the en-route
entries, an approach's and its missed approach's in the approach plan.
X-Plane's entries for legs with no fix (``(413)``, ``(INTC)``, ``VECTOR``), the
runway it puts at the head of a SID, and a fix it lists twice (a SID's exit
fix that is also the first en-route entry, a hold fix) are expected. X-Plane
gives no error for a procedure its navdata lacks; it loads the plan without
it, and the check names it.

=========================  ======================================================
``XFMSG``                  Meaning
=========================  ======================================================
``XP SENT 6``              The first plan sent after connect or switch-on (6 entries)
``XP NO FIX BLOSS``        X-Plane lacks BLOSS (it came back as a lat/lon point), or
                           lost it; rolled back
``XP MOVED GVO 0.6NM``     X-Plane's GVO is 0.6 nm from ours; rolled back
``XP EXTRA ELZUS``         X-Plane added ELZUS; rolled back
``XP TYPE GVO``            GVO came back as another kind of fix; rolled back
``XP APPROACH DIFFERS``    X-Plane kept an approach we did not send; rolled back
``XP NO APP S29``          X-Plane built none of the S29 approach (its navdata lacks
                           it); rolled back. Also ``XP NO SID ...``, ``XP NO STAR ...``
``XP APP R30 DIFFERS``     X-Plane built the R30 approach with other legs than ours;
                           rolled back
``XP NO READBACK``         No read-back within the settle time and 5 s; rolled back
``XP EDITED IN SIM``       The plan was changed in the sim; it stays until the next send
``XP NO LINK``             Crossfill is on and the in-sim plugin cannot be reached (X-Plane not running)
``XP OWN PLAN``            Our engine has no plan loaded and X-Plane has one
``XP NO FMS``              This X-Plane has no flight plan API (before 12.1)
``XP HELD IN FLIGHT``      Not sent: ``IAS`` is at or above ``IAS.Vgnd``; it goes on the ground
``XP HELD NO IAS``         Not sent: ``IAS`` is old, bad or failed, or ``IAS.Vgnd`` is unset
``XP TAKEN 4``             The first sync took X-Plane's plan (4 entries) into ours (``XFILL`` 2)
``XP FIX X NOT IN 2611``   The importer refused X-Plane's plan, and says why; ours is unchanged
``XP EDIT LOST``           An edit in the sim met a commit on the glass; the glass plan won
``XP NOT TAKEN``           No display answered X-Plane's plan in 15 s (none is the importer)
``XP EDIT REFUSED``        The importer committed X-Plane's plan and the engine refused it
                           (``FPLMSG`` says why)
``XP NO ROUTE IN SAVE``    X-Plane's saved text lists no en-route entries (the 737 FMS); not taken
``XP LEG DIFFERS``         ``GPSSRC`` 0: X-Plane has flown another leg than ours for 20 s;
                           nothing is written (partial)
``XP LEG SET GVO``         ``GPSSRC`` 1: our engine was moved to X-Plane's leg, toward GVO
``XP LEG REFUSED``         ``GPSSRC`` 1: our engine refused that, or did not answer in 5 s
                           (partial); not asked again until X-Plane's leg changes
``XP LEG OFF PLAN``        X-Plane has flown a leg none of our slots names for 20 s: a leg
                           with no fix, or an off-route direct-to (partial)
=========================  ======================================================

``XFSTAT`` is 0 no link, 1 in step, 2 syncing, 3 partial, 4 differ. It is
rewritten on each heartbeat from the in-sim plugin (one a second) with a
``tol`` of 3 s, so it goes old when X-Plane stops, and reads 0, flagged old,
once the gateway gives the link up (3 s without a message; it reconnects every
2 s). ``XFMSG`` then reads ``XP NO LINK``. That message is how a display tells a
lost link from an install with crossfill off, where nothing writes ``XFSTAT`` and
it also reads 0 and old. ``XFILL`` (0 off, 1 send, 2 both ways) is the pilot's switch; it starts at 1, and
``state_persist`` keeps it across a restart. The adapter is the only writer of
``XFSTAT`` and ``XFMSG``.

**Not in flight.** X-Plane puts its navigator on entry 0, the departure
airport, whenever a plan is loaded, and with the autopilot in NAV it turns back
toward it (bench, 2026-12-05, ``doc/evidence/aer-7315-fplx4-bench/``). No call
the in-sim plugin has puts it back on its leg reliably. Toward GVO on the bench
route, ``direct_to``, ``set_dest``, a walk up the plan, delays, repeats and the
plugin's own rollback all left the G1000 on GVO but flying the course of the leg
after it, 10 to 17 nm off, in 17 of 17 tries; toward RZS 2 of 5 did the same,
and toward SXC and AVOLS none (FPLX5a, 2026-12-12,
``doc/evidence/aer-7875-fplx5a-bench/``). So the plan goes to X-Plane only on
the ground, when ``IAS`` is fresh and below ``IAS.Vgnd`` (``init_data``, 40 kt
by default), the test the annunciator's ``on_ground`` condition uses. In flight
the send waits, ``XFSTAT`` reads differ and ``XFMSG`` ``XP HELD IN FLIGHT``;
with no usable airspeed it waits too (``XP HELD NO IAS``). The latest plan goes
once the aircraft is on the ground. A plan X-Plane already holds is never held,
and a held plan that X-Plane then gets another way (loaded in the sim) reads in
step at the next edit the in-sim plugin reports.

**The active leg** (FPLX5, AER-8026; brief section 6). X-Plane's leg is read,
never set: on a plan X-Plane already held, with no load, 5 of 29 ``set_dest``
and ``direct_to`` calls flew the leg asked for. The same call passed in one
session and failed in another, and after a direct-to every later ``set_dest``
kept the direct-to course (2026-12-14, ``doc/evidence/aer-8026-fplx5-bench/``).
So only our engine follows, and only when ``GPSSRC`` puts X-Plane on the HSI:

* X-Plane's leg is the entry the in-sim plugin reports active, taken to our
  slot through the alignment of our points to X-Plane's entries (brief 5.4).
  X-Plane flies its approach plan when its GPS ident (``gps_nav_id``, read over
  RREF) is the approach plan's active entry and not the primary's: on the bench
  the primary plan stayed on the destination airport through the approach.
  X-Plane flying to that airport before its approach is active is not
  followed: our engine holds the approach before the airport, and would skip it.
* ``GPSSRC`` 1: a difference that lasts ``follow_window_s`` (20 s) is a sequence
  one navigator made first, and the adapter writes ``FPLCMD ACT``. X-Plane turns
  7 to 24 s before it reports its next entry, and our engine sequences about
  6 s after X-Plane (XPB-001), so shorter differences pass without a write. A
  jump to another entry, or to the other plan, is a pilot action on X-Plane and
  is followed 2 s later: ``DTO`` when X-Plane's course (``EXTCRS``) is the
  bearing from present position, ``ACT`` otherwise. X-Plane past the MAP while
  our engine is suspended there (``FPLSUSPMAP``) is ``FPLCMD RESUME``, at once.
  A pilot SUSP or OBS on our engine is never overridden.
* ``GPSSRC`` 0: nothing makes X-Plane follow. A difference that lasts the
  window reads ``XP LEG DIFFERS``; our engine with no leg active is not compared.
* Only while the plans are equal (``XFSTAT`` in step or partial).

**The way back (XFILL 2).** An edit made on X-Plane's navigator, reported by the
in-sim plugin within a second, is put on the ``XFPL`` block
(``doc/flightplan_keys.md``, "X-Plane's plan, for the importer"): each en-route
entry from X-Plane's saved text, with its airway and X-Plane's position, and the
procedures by coded ident, ``XFSEQ`` last. The pyEfis display configured as the
importer rebuilds the plan from its own navdata and commits it as any edit, so
the engine loads it and every display shows it; or it refuses the whole plan,
by name, and ours stays as it was. Taking X-Plane's plan loads nothing into
X-Plane, so it works in flight too. Nothing is sent back for a plan the importer
took: the two hold the same content, and each side builds the procedures' legs
from its own navdata.

* **The glass wins a collision.** An edit in the sim that arrives while a commit
  on the glass has not reached X-Plane yet is lost, and so is one the importer
  finds behind a newer commit (``XFBASE``). X-Plane is sent the glass plan, held
  until the ground in flight, and ``XFMSG`` reads ``XP EDIT LOST`` until another
  plan is sent.
* **At start-up** (connect, or ``XFILL`` going on), a plan our engine has loaded
  is sent; with none, X-Plane's is taken (``XP TAKEN 4``).
* An off-route direct-to on the G1000 appends the fix after the destination; it
  is not a change of route and is not taken.

::

  crossfill:
    enabled: true
    host: 192.168.1.20   # the X-Plane machine; default ipaddress
    port: 49820
    device: 0            # 0 pilot side, 1 copilot side
    follow_window_s: 20  # the active leg: how long a difference waits (FPLX5)
