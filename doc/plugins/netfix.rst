=============================
Net-FIX Protocol Plugin
=============================

Net-FIX is the TCP/IP implementation of the FIX protocol suite.  There will be two versions of
this protocol set ASCII and Binary.  Currently this plugin only deals with the ASCII version of
the protocol.  [1]_

.. [1] The binary version hasn't even been invented yet.

Currently only the server side is implemented.

Net-FIX is the main way in which we connect FIX-Gateway to the pyEFIS program.  Net-FIX/ASCII is
currently the only communication mechanism that pyEFIS understands.  In fact FIX-Gateway was
written specifically to remove the complexities of multiple communications and data gathering
mechanisms from pyEFIS.

Configuration
--------------

::

  netfix:
    load: NETFIX
    module: fixgw.plugins.netfix
    type: server
    host: 127.0.0.1
    port: 3490
    buffer_size: 1024
    timeout: 1.0

**host** is the address the server listens on.  The shipped default is
``127.0.0.1``, so only clients on the same host can connect.  Leaving it
empty, or setting ``0.0.0.0``, listens on every interface.  **port** is the
TCP port it listens on, 3490 if it is not set.

**send_queue_size** is how many messages the server holds for one client
that is not reading, 10000 if it is not set.  Each client's messages wait in
its own queue until the client reads them.  A client that stops reading (a
hung display) fills its queue, and the server then drops it: it logs a
warning naming the client, closes the connection in order, and counts the
client under ``Clients Dropped`` in the plugin status.  The writers that
publish to the client never wait for it.  A pyEfis that is dropped sees a
normal disconnect: it marks every value failed, reconnects after two
seconds and subscribes again.

Network exposure
----------------

Net-FIX has no authentication.  Any client that can connect can write any
key, and a value sentence with its flags omitted (``PITCH;15.0``) is written
with every flag clear, which means valid.  A display that trusts the gateway
will show that value as a good attitude, airspeed or altitude.  So the port
must be reachable only by the clients the installation intends.

**Single host** (pyEfis and FIX-Gateway on the same computer): keep the
default ``host: 127.0.0.1``.  Nothing off the host can reach the server.

**Multiple hosts** (a second display, a moving map or a control head on its
own computer): set ``host:`` explicitly, to the address of the one interface
that faces those clients, for example ``host: 192.168.50.1`` on a dedicated
avionics network.  Do not use ``0.0.0.0`` to make it work: that also listens
on every other network the host has joined.  Put the change in
``connections/netfix.yaml`` in your configuration directory.  An update keeps
an edited file and writes the new default beside it as ``netfix.yaml.dist``.

**Installation note.** The computer running FIX-Gateway should join only the
networks the installation needs.  In the aircraft that is the avionics
network, if there is one, and not a hangar, shop or home network, a phone
hotspot or a simulator bench.  On a network it does not need, any host that
can reach port 3490 can write data to the displays.  This applies to every
plugin that listens on the network, not only Net-FIX.

**Playback** (``--playback-start-time``) starts its own Net-FIX server on
port 3490.  It listens on the ``host:`` of the configured Net-FIX server, so
it is exposed exactly as a normal run is, and on ``127.0.0.1`` if none is
configured or its ``host:`` is empty.

FIS-B weather request
---------------------

*Protocol addition, AER-5936.*  A client asks for the FIS-B text weather the
gateway holds for one station with a server specific command::

  @xweather;KSCK

The station is an identifier as the FIS-B text carries it, two to five letters
or digits; lower case is accepted and upper-cased.  The products come from the
weather store of every ``stratux`` plugin running with ``fisb: true`` (see ``doc/plugins/stratux.md``,
*FIS-B text weather*).  The match on the station is exact, and FIS-B does not use one
form for every product: METARs, TAFs and NOTAM-Ds name the airport by its ICAO
identifier (``KSCK``), while PIREPs and winds aloft use three letters (``SCK``,
or a winds-aloft site such as ``BCE``).  Ask for each form wanted.  TFRs,
SIGMETs, AIRMETs and CWAs carry no station, so they never match one; every
reply lists them in ``area`` instead.

The reply is one line: the command, the station, and a JSON object::

  @xweather;KSCK;{"station":"KSCK","now":"2026-11-18T16:05:00Z","fisb":{...},"products":[...],"area":[...]}

Each product in ``products`` is an object with these fields:

``kind``
  ``METAR``, ``SPECI``, ``TAF``, ``TAF.AMD``, ``PIREP``, ``WINDS``,
  ``NOTAM-D`` and so on: the first word of the product.
``station``
  The station the product is stored under.
``text``
  The product text, exactly as stored.  A TAF's line breaks and any ``;`` are
  part of it.
``issued``
  The product's own time (observation, issue, report or forecast availability
  time), or ``null`` for a NOTAM, which is dated by its effective period.
``valid_from``
  When the product takes effect, or ``null``.  Before it, ``state`` is
  ``future``.
``old_at``
  When the product becomes old, or ``null`` for one that does not age (a
  NOTAM with no end time).
``first_received``, ``last_received``
  When the gateway first and last received the product.
``state``
  ``current``, ``future`` or ``old``, computed when the reply was built.
  ``now`` in the reply is the gateway's clock at that moment.  The age limits
  are in ``doc/plugins/stratux.md``.

Times are UTC, in ISO 8601 form (``2026-11-18T16:05:00Z``).  Products are
sorted by kind, then newest first.  A station the store holds nothing for gets
``"products":[]``.

*Addition, AER-6962.*  Two more fields tell a client whether FIS-B is being
received and what area products are held:

``fisb``
  An object with two fields.  ``last_uplink`` is when the gateway last
  received a FIS-B uplink, from any ``stratux`` plugin with ``fisb: true``, or
  ``null`` if none has arrived since it started.  ``receiving`` is ``true``
  when that was 30 seconds or less before ``now``, and ``false`` otherwise.
  The gateway decides this, so a display shows "no FIS-B" from ``receiving``
  and does not work it out itself.  Within ground-station range an uplink
  arrives every few seconds: in the fisb-decode tg30 capture the 99th
  percentile gap was 3.0 s and the longest 9.9 s.  The stored products keep
  their own ages when reception stops.
``area``
  Every stored product with no station (AIRMET, SIGMET, CWA, NOTAM-TFR, and
  any other product sent without one), in the same form and order as ``products``.
  The list is the same whatever station was asked for.  It is not filtered by
  location, because the gateway does not decode the products' geometry: it
  holds what the receiver heard, which is what the ground stations in range
  sent.  In the tg30 capture that was 62 AIRMETs and 4 TFRs, and the reply was
  about 40 kB.

A gateway from before this addition sends neither field.  A client treats a
missing ``fisb`` or ``area`` as "not available", not as "not receiving" or
"none".

*Addition, WXNET1.*  The products may come from the internet instead of a
FIS-B receiver: the ``wx_online`` plugin fills the same store from the
aviationweather.gov cache files (see ``doc/plugins/wx_online.md``).  One
weather source runs per installation.  Two more fields say which, and the
weather, station-list and NEXRAD replies all carry them:

``source``
  ``"fisb"`` when the store is a ``stratux`` plugin's, ``"internet"`` when it
  is the ``wx_online`` plugin's.  A display names the source from this.
``internet``
  The internet source's reception, in place of ``fisb``: ``last_fetch`` is
  when its fetches last all succeeded, or ``null`` before the first, and
  ``fetching`` is ``true`` while that is within two fetch periods and a
  minute of ``now`` (11 minutes with the shipped periods).  ``null`` when the
  source is FIS-B.

With ``"source":"internet"``, ``fisb`` is ``null``: an internet source never
claims FIS-B reception, and a client reads the ``null`` as "not available",
never as "not receiving".  The products keep their own ages either way, so
when the fetches stop they go old and drop out by the same rules.  A gateway
from before this addition sends neither field; a client takes a missing
``source`` as ``"fisb"``.

Why JSON: Net-FIX is a line protocol with ``;`` between fields.  A TAF spans
several lines and a NOTAM may contain ``;``, and either would break a plain
``;``-separated value.  The JSON encoder escapes every line break, so the reply
is always one line.  The JSON object is the last field, so a client takes
everything after the second ``;`` and decodes it; a ``;`` inside it is never a
separator.

Errors follow the usual form, ``!`` and a code after the request:

``@xweather;KSCK!005``
  No store: no ``stratux`` plugin with ``fisb: true`` and no ``wx_online``
  plugin is running, so nothing could answer.  This is not the same as an empty list.
``@xweather;KS-CK!003``
  The station is missing or is not two to five letters or digits.

A gateway from before this addition answers ``@xweather;KSCK!001`` (unknown
server specific command).  Before the same change that reply was sent without
its line ending, so a client should not wait on it indefinitely.

FIS-B NEXRAD box request
------------------------

*Protocol addition, AER-7012.*  A client asks for the NEXRAD radar blocks the
gateway holds in a box of latitude and longitude, in decimal degrees::

  @xnexrad;37.0,-122.5,38.5,-120.0

The fields are south, west, north and east.  South must be below north, both
within -90 to 90; west and east are within -180 to 180 and differ.  A west
greater than east is a box across the 180th meridian.  The blocks come from
the NEXRAD mosaic of every ``stratux`` plugin running with ``fisb: true`` (see
``doc/plugins/stratux.md``, *FIS-B NEXRAD*).

The reply is one line: the command, the box exactly as it was sent, and a JSON
object::

  @xnexrad;37.0,-122.5,38.5,-120.0;{"box":[37.0,-122.5,38.5,-120.0],"now":"2026-11-30T16:05:00Z","fisb":{...},"sequence":412,"max_blocks":4000,"total":231,"held":1712,"truncated":false,"blocks":[...]}

``box``
  The box as the gateway read it, ``[south, west, north, east]``.
``now``
  The gateway's clock when it built the reply.
``fisb``
  The reception state, as in the weather reply: ``last_uplink``, when a
  ``stratux`` plugin with ``fisb: true`` last received a FIS-B uplink, or
  ``null``, and ``receiving``, ``true`` when that was 30 seconds or less
  before ``now``.
``source``, ``internet``
  Where the blocks came from and the internet source's reception, as in the
  weather reply (WXNET1).  The ``wx_online`` plugin cuts the radar mosaic it
  fetches into the same blocks, products and levels as FIS-B's, stamped with
  the image's time.
``sequence``
  A number that changes whenever a block is stored, replaced by a newer image
  or dropped as old.  A display can skip redrawing while it holds still.  It
  is not a count, and it starts again when the gateway restarts.
``max_blocks``
  The most blocks one reply carries: 4,000.
``total``
  How many current blocks overlap the box.
``held``
  How many current blocks the gateway holds, anywhere, in the box or not.
  ``0`` means it has no radar picture at all: before the first image after
  power-up (the CONUS image comes every 15 minutes, AIM table 7-1-3), or once
  every block has gone old.  A display tells "no radar yet" from "no radar
  in this box" by it, and need not guess (pyEfis WXD4b).
``truncated``
  ``true`` when ``total`` is more than ``max_blocks`` and some blocks were left
  out, ``false`` when ``blocks`` holds every one.  A display that gets
  ``true`` must not show the picture as complete; it can ask for a smaller box.
``blocks``
  The blocks, nearest the centre of the box first, so a cut drops the edges.

Each block is an object with these fields:

``product``
  ``63`` (regional) or ``64`` (CONUS).  The two products overlap, and a box
  gets both.
``block``, ``scale``
  The FIS-B block number and scale: 0 for a regional block, 48 arcminutes of
  longitude by 4 of latitude, and 1 for a CONUS block, five times that each
  way.
``north``, ``south``, ``west``, ``east``
  The block's edges in degrees, rounded to six places.  A block is in the
  reply when it shares some area with the box, so its edges may lie outside
  the box.  ``east`` is past 180 only for a block across the 180th meridian.
``observed``
  The observation time of the image the block belongs to.
``first_received``, ``last_received``
  When the gateway first and last received this block of that image.
``state``
  Always ``current``.  A block is old 30 minutes after ``observed``, and an old
  block is never sent, whether or not the store has purged it yet.  The age
  rule lives in the store (``doc/plugins/stratux.md``), not in the client.
``bins``
  128 digits, one intensity level (0 to 7) per bin: 32 bins west to east, then
  4 rows north to south.  The levels are in ``doc/plugins/stratux.md``; the
  products differ at levels 0 and 1.  ``null`` for an empty block, which means
  radar coverage and no precipitation.

Times are UTC, in ISO 8601 form.  A box with nothing in it gets
``"total":0,"truncated":false,"blocks":[]``, with ``held`` still the
count of every current block.

Why a cap: the worst-case mosaic, every CONUS and regional position from 20N to
55N, holds 48,090 blocks (``doc/evidence/aer-5937-nexrad-pi5/``), and a block is
about 370 bytes of reply, so one line could reach 18 MB.  4,000 blocks is about
1.5 MB: every CONUS block (1,890) and some 2,100 regional ones, about nine
ground stations' worth at the 226 per image one station sent in the tg30
capture.

Errors follow the usual form, with the box echoed:

``@xnexrad;37.0,-122.5,38.5,-120.0!005``
  No mosaic: no ``stratux`` plugin with ``fisb: true`` and no ``wx_online``
  plugin with ``radar: true`` is running, so nothing could answer.  This is
  not the same as an empty box.
``@xnexrad;38.5,-122.5,37.0,-120.0!003``
  The box is missing, is not four numbers, or breaks one of the rules above.

A gateway from before this addition answers ``@xnexrad;...!001`` (unknown
server specific command).

FIS-B station list with flight category
---------------------------------------

*Protocol addition, AER-7106 (WXD5).*  A client asks for every station with a
current METAR and the flight category the gateway computed from it::

  @xstations

The command takes no argument.  A FIS-B METAR names its station and carries no
position, and the gateway reads no navigation data, so there is no box to
filter by.  The display places each category on the airport it already draws,
matched by identifier (Bill, 2026-12-01).  The reports come from the weather
store of every ``stratux`` plugin running with ``fisb: true``, the same store
as the weather request.

The reply is one line: the command and a JSON object::

  @xstations;{"now":"2026-12-01T16:05:00Z","fisb":{...},"stations":[...]}

``now``
  The gateway's clock when it built the reply.
``fisb``
  The reception state, as in the weather reply: ``last_uplink`` and
  ``receiving``.
``source``, ``internet``
  Where the reports came from and the internet source's reception, as in the
  weather reply (WXNET1).
``stations``
  One object per station whose newest METAR or SPECI is ``current``, sorted by
  station.  A station whose report is old, or that has no METAR, is not
  listed: no current METAR, no category.

Each station is an object with these fields:

``station``
  The identifier as the METAR carries it (ICAO form, ``KSCK``).
``category``
  ``LIFR``, ``IFR``, ``MVFR`` or ``VFR``, per AIM 7-1-7 a, or ``null`` when
  the report does not carry enough to decide it.  A display shows ``null`` as
  no category, never as VFR.
``kind``
  ``METAR`` or ``SPECI``: the newest report for the station, across every
  store.
``issued``
  The report's observation time.
``old_at``
  When the report becomes old (75 minutes after ``issued``), after which the
  station leaves the list unless a newer report arrives.

The category is the worse of the ceiling's and the visibility's, by the AIM's
definitions:

======== ================================ ==============================
Category Ceiling                          Visibility
======== ================================ ==============================
LIFR     below 500 ft                     below 1 SM
IFR      500 to below 1,000 ft            1 to below 3 SM
MVFR     1,000 to 3,000 ft inclusive      3 to 5 SM inclusive
VFR      above 3,000 ft, or no ceiling    above 5 SM
======== ================================ ==============================

The ceiling is the lowest broken, overcast or vertical-visibility layer (14 CFR
1.1); few and scattered layers are no ceiling.  The visibility is the
prevailing visibility in statute miles (``M1/4SM`` is below 1/4, ``P6SM``
above 6); a four-digit metric visibility is converted.  Remarks and trend
groups are not read.  A report with no visibility group or no sky condition,
or a broken or overcast layer with no height, gets ``null``, unless the
element that can be read is already LIFR, which the other could only confirm.
The code is ``src/fixgw/plugins/stratux/category.py``.

In the fisb-decode tg30 capture, read at its last uplink, the reply listed 552
stations in about 64 kB: 300 VFR, 205 MVFR, 29 IFR, 8 LIFR, and 10 with
``null``, all automated reports missing an element: nine with no sky
condition (two of them with no visibility either), and one with no visibility.

Errors follow the usual form:

``@xstations!005``
  No store: no ``stratux`` plugin with ``fisb: true`` and no ``wx_online``
  plugin is running, so nothing could answer.  This is not the same as an empty list.
``@xstations!003``
  The request carried an argument.

A gateway from before this addition answers ``@xstations!001`` (unknown server
specific command).
