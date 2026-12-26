=================
Compute Plugin
=================

The compute plugin derives new FIX database keys from existing ones.  It is how
FIX-Gateway produces values that are not measured directly but calculated from
other points -- averages and maxima across a bank of cylinders, density
altitude from pressure and temperature, cross-track error from position and a
flight plan, and so on.  It also hosts the small *routing* primitives that
implement an EFIS nav-source selector (see `Nav-source selection`_).

The plugin watches the ``inputs`` of each configured function; whenever an input
changes it recomputes and writes the function's ``output`` key.  Most functions
propagate the input quality flags (``old`` / ``bad`` / ``fail``) to the output
and force the output to ``0`` when an input has failed.

Configuration
=============

The plugin is configured with a list of ``functions``.  Each function names a
``function`` type, its ``inputs`` (a list of FIX keys), and its ``output`` key.
An input named with a database variable expands as the database's keys do:
with ``t: 3`` in ``database/variables.yaml``, ``FUELQt`` is ``FUELQ1``,
``FUELQ2`` and ``FUELQ3``.

::

  compute:
    load: COMPUTE
    module: fixgw.plugins.compute
    functions:
      - function: max
        inputs: ["CHT1c"]       # CHT11 .. CHT1<c>, c from variables.yaml
        output: CHTMAX1

      - function: altd
        inputs: ["PALT", "OAT"]
        output: DALT

Every function also accepts an optional ``require_leader`` flag:

* ``require_leader: true`` (the default) -- the function only computes on the
  node that is the current *quorum leader*.  Use this in a redundant,
  multi-node installation so a derived key has a single writer.
* ``require_leader: false`` -- the function always computes.  Use this on a
  single-node system (and for the nav-source routing below, which must run
  regardless of quorum).

A few function types take an extra configuration key (``multiplier``, ``value``,
``table``, ``gate``) noted in the catalog.

Function catalog
================

``average``
    Arithmetic mean of the ``inputs`` that have been written.  Like ``sum``,
    ``average``, ``max`` and ``span`` leave out an input no source has
    written yet, and once written an input's ``old`` / ``bad`` / ``fail``
    flags carry to the output.  The shipped ``EGTAVG1``, ``EGTSPAN1``,
    ``EGTMAX1`` and ``CHTMAX1`` take ``EGT1c`` / ``CHT1c``, engine 1's
    cylinders up to ``c``, so a four-cylinder install on ``c: 6`` still
    publishes.

``sum``
    Sum of the ``inputs`` that have been written.  An input no source has
    written yet is left out, so the sum publishes from the first one; once
    written, an input's ``old`` / ``bad`` / ``fail`` flags carry to the
    output.  The shipped ``FUELQT`` is ``sum`` over ``FUELQt``.  It adds
    tanks together and does not integrate fuel flow over time.  The proposed fuel
    computer (fuel used, remaining, endurance) is designed in
    ``doc/fuel_computer.md``, as a plugin of its own rather than a compute
    function.

``max``
    Largest of the ``inputs`` that have been written (e.g. hottest CHT).

``fullest``
    Which input is the fullest: the 1-based position in ``inputs`` of the
    greatest value among those written, valid and above their own ``above``
    aux point (default ``lowWarn``), or ``0`` when none is.  A tie goes to
    the lower position; an input whose aux point is unset never counts.  The
    shipped block writes ``FUELXFER`` over ``FUELQt``, the tank CAS names on
    ``FUEL <n> LOW`` (FUELMM3, AER-8928).

``min``
    Smallest of the ``inputs``.  Unlike ``max``, it waits until every input
    has been written: the shipped ``NAV1GSV`` is ``min`` over ``NAV1DH`` and
    ``NAV1GSNF``, and must not publish from one of them alone.

``span``
    Difference between the largest and smallest input written (e.g. EGT
    spread).

``altp``
    Pressure altitude from ``inputs: [BARO, ALT_MSL]``::

        PALT = ALT_MSL + 145442.2 * (1 - (BARO / 29.92126) ** 0.190261)

``altd``
    Density altitude from ``inputs: [PALT, OAT]`` (OAT in degrees C)::

        std_temp = 15 - 1.98 * PALT / 1000
        DALT     = PALT + 120 * (OAT - std_temp)

    ISA temperature is defined on pressure altitude, so ``PALT`` is used in
    both terms.  An older config listing ``[PALT, TALT, OAT]`` still works:
    the middle input is ignored and never waited on.

``xte``
    Signed cross-track error in nautical miles from
    ``inputs: [ac_lat, ac_lon, wp_lat, wp_lon, desired_course]`` (course in
    degrees true).  Positive = right of the desired course.

``magvar``
    Magnetic variation at ``inputs: [LAT, LONG]`` from the World Magnetic
    Model, positive west (``MAGVAR = -declination``).  The model is WMM2025
    (``fixgw/magmodel/WMM2025.COF``, valid 2025.0 to 2030.0); the date is
    the system clock's.  An optional ``altitude`` key (ft MSL, the shipped
    config uses ``TALT``) is used while it is fresh and good, else sea
    level; it moves the value by hundredths of a degree.  The position's
    ``old`` / ``bad`` / ``fail`` flags carry to the output, and it is also
    ``bad`` outside the model's dates, in the WMM's blackout zone near the
    magnetic poles (H under 2000 nT), and beyond ``MAGVAR``'s +-30 range.

    A simulator writes its own ``MAGVAR``, so the function stands aside for
    the rest of the run once a position comes from one of ``stand_aside_for``
    (default ``[demo, fgfs, xplane]``) or any other module writes the
    output.  The key keeps one writer either way.

    **A newer model from a data pack** (MAGVAR2).  The built-in model is the
    fallback.  A makerplane-data ``magmodel`` pack replaces it when the pack's
    model is newer: a later epoch, or an out-of-cycle release of the same one
    (``WMM2025v2`` beats ``WMM2025``).  The file is ``pack`` if set, else
    ``<data root>/magmodel/current/magmodel.json``, where the data root is the
    makerplane-data updater's: ``root:`` in ``~/.makerplane/pyefis/data.yaml``
    (in the home of the user the gateway runs as), or ``~/makerplane-data``
    when that file or key is missing, exactly as the updater reads it.  A
    root moved in the updater's config moves the pack with it.  It is looked
    at every 60 s, so a pack the updater installs, or a root it moves, takes
    over without a restart.  Each choice logs one line naming the model and
    where it came from, and the plugin's status carries ``MAGVAR model``,
    ``MAGVAR model source`` (``built-in`` or ``pack``), its validity and the
    pack path (``none at <path>`` when there is no file there).

    The updater installs a pack only after its signature and sha256 check.
    The function checks what can still go wrong after that, and keeps the
    built-in model, with one logged line, when the file does not parse, its
    coefficients do not match their sha256 or are incomplete, its header
    disagrees with its version or epoch, or the model does not reproduce
    every one of the pack's check values (NCEI's test values, at least 10,
    to 0.006 deg).  A model whose epoch has not begun waits for it.

    ``model_output`` (the shipped config names ``MAGMODEL``) is written with
    the model and its source, ``WMM2025 BUILTIN`` or ``WMM2025v2 PACK``, when
    a model is chosen, so a display can show it (pyEfis About).  It is
    emptied when the function stands aside for a simulator, and never
    written in a session that starts on one.

    A model past its validity is a caution, not a lockout: ``MAGVAR`` stays
    good (a bad ``MAGVAR`` takes the SVS off the display), one warning is
    logged, status says ``MAGVAR model expired``, and ``MAGMODEL``'s
    annunciate flag is set, which raises the CAS caution ``MAG MODEL OLD``
    (``MAGOLD`` in ``cas.yaml``).  The flag clears when a newer model takes
    over.  A date before the
    model's epoch, a clock that was never set, is still ``bad``.

    The pack is one JSON document, ``mp-magmodel/1``::

        schema        "mp-magmodel/1"
        model         "WMM"
        version       "WMM2025v2"     NCEI's name; must match the .COF header
        epoch         2025.0          must match the .COF header
        valid_until   2030.0          decimal year
        cof           the .COF file, verbatim
        cof_sha256    hex sha256 of cof (UTF-8)
        checks[]      year, alt_km, lat, lon, decl (deg east), from NCEI's
                      <model>_TestValues.txt
        license, sources[], pack_meta   as for any pack

    makerplane-data's builder (``packtools/magmodel.py``) writes this format.
    CI builds a pack with that builder from makerplane-data's ``dev`` and loads
    it here (``tests/test_magmodel_crossrepo.py``), so a change to the format
    on one side only fails the build.

``aoa``
    Angle-of-attack estimator.  ``inputs`` are
    ``[PITCH, IAS, ANORM, VS, HEAD, <tuning ...>]`` followed by nine tuning
    constants; it learns a lift constant during steady, straight-and-level
    flight and derives alpha from normal acceleration and airspeed.  See the
    source for the full input list and constants.

``encoder``
    Adds ``input * multiplier`` to ``output`` (an accumulator driven by a
    rotary encoder).  Requires an extra ``multiplier`` key.

``set``
    When an input is truthy, writes a fixed ``value`` to ``output``.  Requires
    an extra ``value`` key.

``select``
    Routes one of several source keys to a single output, chosen by a selector
    key.  ``inputs[0]`` is the selector; ``inputs[1:]`` are the sources.  The
    selector value is rounded and clamped to pick a source, whose value (and its
    ``bad`` / ``fail`` flags) is copied to ``output``.  This is the heart of the
    nav-source selector -- one canonical key always carries the *selected*
    source.  A source may be a number instead of a key: a constant that is
    always fresh and valid.  A selected source key that nothing has written
    fails ``output``, unless the function sets ``unwritten: initial``: then
    the key's own initial value and flags are copied.  ``NAVSUPP`` uses this,
    because only a supplemental receiver writes its ``NAV<n>SUPP`` and a real
    radio's slot honestly reads its initial 0.

``remap``
    Emits ``table[round(index)]`` (clamped to the table) to ``output``, where
    ``inputs[0]`` is the index.  Requires an extra ``table`` key (a list).
    Translates one selector numbering into another.

``wind_triangle``
    Wind from the GPS wind triangle: the ground vector (``GS`` along a
    magnetic track) less the air vector (``TAS`` along ``HEAD``).  ``inputs``
    are ``[GS, TRACKM, TAS, HEAD]`` and ``output`` is the pair
    ``[WINDSPD, WINDDIR]``, ``WINDDIR`` the direction the wind blows from.
    The track must be magnetic, as ``HEAD`` is (fix-gateway#423).  Two
    optional keys make the validity gate (WIND2, fix-gateway#546):

    ``gate``
        ``{KEY: {max: m, min: n, smooth: s}}``, each entry with ``max``
        and/or ``min``.  The wind is flagged ``bad`` while ``|KEY| > max``
        or ``KEY < min``, or while ``KEY`` is old, bad or failed.  ``smooth``
        passes ``KEY`` through a first-order low-pass of time constant ``s``
        seconds first.  A key no source has ever written is skipped.
    ``settle``
        Seconds the gate must stay inside its limits before the wind reads
        good again.  Leaving the limits flags it ``bad`` at once.

    The stock ``connections/compute.yaml`` gates on ``ROLL`` (a turn),
    ``ALAT`` smoothed (a slip), ``TAS`` and ``GS`` (too slow to resolve a
    direction), and says why each limit is where it is.

    While the gate is closed (``settle`` included), both outputs hold the last
    wind computed with the gate open and every input good, still ``bad``, so
    a consumer that ignores the flag reads the wind from before the turn, not
    the turn's phantom.  With nothing held (from start, or after a failure)
    the computed value goes out under ``bad``.  A failed input writes ``0.0``
    with ``fail`` on both outputs and drops the held wind.  A held wind has no
    age cap; it stays ``bad`` for as long as the gate is closed (Safety and
    Compliance's ruling, AER-8365).

``wind_components``
    Head and cross components of the wind against the nose: ``inputs``
    ``[WINDSPD, WINDDIR, HEAD]``, ``output`` ``[HWIND, XWIND]``.  ``HWIND`` is
    positive on the nose, ``XWIND`` positive from the right.  Both carry their
    inputs' flags, so a gated wind reads ``bad`` here too.

Nav-source selection
====================

``select`` implements an EFIS navigation-source selector, so the EFIS can both
*display* the selected source and *publish* its guidance to the keys the
autopilot reads -- and, with the :doc:`xplane` plugin, drive a simulator's
autopilot to match.

A single selector key, ``NAVSRC`` (``0`` = NAV1, ``1`` = NAV2, ``2`` = GPS), is
cycled by a button on the EFIS.  ``select`` routes the chosen source's
per-source keys into the canonical ``COURSE`` / ``CDI`` / ``GSI`` keys that the
HSI and autopilot consume::

  functions:
    - function: select
      inputs: ["NAVSRC", "NAV1CRS", "NAV2CRS", "GPSCRS"]
      output: COURSE
      require_leader: false
    - function: select
      inputs: ["NAVSRC", "NAV1CDI", "NAV2CDI", "GPSCDI"]
      output: CDI
      require_leader: false
    - function: select
      inputs: ["NAVSRC", "NAV1GSI", "NAV2GSI", "GPSGSI"]
      output: GSI
      require_leader: false

The :doc:`xplane` plugin sends ``NAVSRC`` to X-Plane's HSI source itself, in
X-Plane's numbering, through a table on its ``dataref_writes`` entry; compute
makes no X-Plane copy of it (PROV3, fix-gateway#320).

The per-source keys (``GPSCRS``, ``NAV1CRS``, ...) are populated by the
:doc:`xplane` plugin's ``datarefs`` subscriptions; on a real aircraft they would
come from the GPS / nav-radio source plugins instead.

``NAVSRC`` allows ``0`` .. ``3`` and the bearing-pointer selectors ``BRG1SRC`` /
``BRG2SRC`` allow ``0`` .. ``4`` (``database/ahrs.yaml``). pyEfis's HSI labels
every value in those ranges, ``3`` as ``GPS2`` in the GPS colour (ENUM2,
AER-6457) and bearing source ``4`` as ``ADF1`` (ADF1, AER-6955). Nothing writes
``3`` yet; the ``NAVSRC`` selects have no fourth input for it, and the bearing
selects give it ``GPSBRG``, as their clamp did before ``ADF1BRG`` took slot
``4``. CI
runs pyEfis's ``tests/instruments/hsi/test_source_enums.py`` against this
tree's database, so a range widened here needs its pyEfis label first.
