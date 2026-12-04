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
extra Data Output checkboxes.  Three forms are accepted:

* ``FIX_KEY: dataref`` -- written to the key as-is.
* ``FIX_KEY: [dataref, scale]`` -- written multiplied by ``scale``.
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

``TALT``, the geometric MSL height the SVS camera reads, is written by every
position source.  When the config maps ``LAT`` (in ``recv`` or ``datarefs``)
but nothing to ``TALT``, as a config copied before TALTSRC1 does, the plugin
subscribes ``sim/flightmodel/position/elevation`` for it, in feet, and logs
that it did.

dataref_writes -- DREF writes (FIX to X-Plane)
----------------------------------------------

Each ``FIX_KEY: dataref`` entry sends the FIX key's current value to a named
X-Plane dataref as a ``DREF`` packet, **on change** (the plugin tracks the last
value sent and only transmits when it differs).  This reuses the same UDP
socket as the rest of the plugin.

::

  dataref_writes:
    XPHSISRC: sim/cockpit2/radios/actuators/HSI_source_select_pilot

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

The mechanism uses this plugin together with the :doc:`compute` plugin:

#. A button on the EFIS cycles the ``NAVSRC`` selector key
   (``0`` = NAV1, ``1`` = NAV2, ``2`` = GPS).
#. The compute plugin's ``select`` function routes the chosen source's
   per-source keys (``NAV1CRS`` / ``NAV2CRS`` / ``GPSCRS``, etc., populated by
   the ``datarefs`` section above) into the canonical ``COURSE`` / ``CDI`` /
   ``GSI`` keys.  ``NAV1TYPE`` / ``NAV2TYPE`` are selected into ``NAVTYPE``
   the same way, which the HSI reads to label the source ``VOR1`` or ``LOC1``
   rather than ``VLOC1``.
#. ``NAVSRC`` already matches X-Plane's own source ordering (``0`` = NAV1,
   ``1`` = NAV2, ``2`` = GPS), so the compute plugin's ``remap`` copies it to
   ``XPHSISRC`` unchanged (an identity map).
#. ``dataref_writes`` sends ``XPHSISRC`` out to
   ``sim/cockpit2/radios/actuators/HSI_source_select_pilot``, so X-Plane
   switches its HSI source and its autopilot follows.

::

  EFIS button -> NAVSRC --select--> COURSE/CDI/GSI  (HSI + autopilot read these)
                       \--remap---> XPHSISRC --DREF--> X-Plane HSI source + AP

See the :doc:`compute` plugin page for the ``select`` and ``remap`` function
definitions, and ``connections/compute.yaml`` for the shipped rules.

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
