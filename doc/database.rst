=============================
The Main Database
=============================

The central feature of FIX-Gateway is the **database**.  The database is essentially just
a table of information stored in memory.  All the data from all the plug-ins must pass through
the database for the system to become functional.  One plugin may be reading the Airspeed from
a sensor and would write this data to the database.  Another plugin may be communicating the
airspeed to an EFIS or other type of indicator.

Each item in the database is identified by a key.  The key is a short string that is unique for
each entry in the database.  An example would be ``IAS`` which is for indicated airspeed.

The value of the entry is not the only piece of information stored in the database.  There are also
descriptions of the entry, the range of the value, etc.

* Value - This is the actual value that the entry represents.  An airspeed might be 123.4.

* Units - This would be the engineering units of the give database entry.  For airspeed it is ``knots``.

* Description - A detailed description of what the point represents.  i.e. "Altimeter Setting" or
  "Exhuast Gas Temp Engine 1 Cylinder 3"

* Min / Max - The maximum range the of the value.  On an index key, ``max`` is the highest valid
  value, inclusive, not the number of values: ``MAPORIENT`` (0 track up, 1 north up) has max 1.

* Values - An index key's value names, as a map in the key's entry, for example
  ``values: {0: NAV1, 1: NAV2, 2: GPS, 3: GPS2}`` on ``NAVSRC``.  ``min`` is the lowest of them
  and ``max`` the highest.  It is optional; the database keeps it on the item and enforces
  nothing with it.  A Tessera ``enum:`` on such a key may name only these values.

* Bad - A flag indicating that the data might be in doubt.  Some indication should be made that
  this data may be untrustworthy.  ``True`` if data is bad and ``False`` otherwise.

  *Bad* has two sources and reads ``True`` if either is set.  One is the writer's, which holds
  until the writer clears it.  The other is the database's own: see `Non-finite values`_.

* Fail - A flag indicating that the data is known to be bad.  This flag is set when the plugin
  that is writing the data knows that the data is bad.  Typically a zero value will be sent as well.
  This data should not be displayed at all and should not be used in any calculations.

* Old - A flag indicating that the database entry has not been updated within the specified period of
  time.  Each database entry has a *time to live* and if this time is exceeded before another update to
  the database is made the *Old* flag will be set to ``True``.  For some data this is not relevant so
  the *time to live* is set to zero and the entry will never be marked as old.

  *Old* has two sources and reads ``True`` if either is set.  One is the entry's own expiry, which
  the database records once the *time to live* has passed and clears on the next write.  The other
  is a writer that sets the flag explicitly, such as a compute function whose output was calculated
  from an input that is itself old.  An explicitly set *Old* holds until the writer clears it, the
  same way *Bad* and *Fail* do.  The writer's own fresh write of the value does not clear it, and
  reading the entry never clears either source.

  A flag belongs to the writer that set it, and a writer hands it on with the key (WOLD1).  When a
  different writer writes the value -- a bare value, a tuple, or ``set`` -- each of *Old*, *Bad*,
  *Fail* and *Secondary Fail* that another value writer of the entry set is cleared, and the write
  then applies the flags it carries.  So a simulator taking a key over from the magnetic model does
  not inherit the model's last *Old*.  Three cases keep their flags:

  - the same writer's bare writes, as above (AER-4450).  Two senders of one plugin, such as two
    CAN-FIX nodes, are two writers;
  - a flag set by a writer that has never written the entry's value, such as ``fixgwc flag`` or a
    Net-FIX ``@f`` client injecting a failure.  It holds over the source's writes until it is
    cleared;
  - a flag set by a write from outside any plugin (database init, the ini files, a restored
    setting).  Such a write neither clears a flag nor takes it over.

  The expiry and the database's own non-finite *Bad* are not a writer's and are not affected.

* Annunciate - This is a flag that would tell indicating equipment that this point needs to be
  annunciated.  This might mean that an oil pressure limit has been exceeded.  It's more appropriate
  for the sending devices to decide when to annunciate information than the display equipment.  There
  are a couple of reasons for this.  The first is that the equipment that generates the data is
  better equiped to know when that data has exceeded limits.  An example is oil temperature.  There
  are typically low oil temperature limits, but they are useless right after engine startup when the
  oil temperature will be low anyway.  No need to alarm on that.  The other reason is, there may
  be more than one piece of display equipment and configuring each one with alarm limits is redundant.

* Auxillary Data - The Auxiliary Data (or Aux Data) is additional data that is associated with the
  point.  It is mostly used for ranging instruments and indicating alarm and
  warning set points.  It could be used for other things like 'V' speeds for
  Indicated airspeed as well.  These aux data values are assumed to be of the same
  data type and should be within the same range as the item itself.  They are
  simply stored in the database and delivered to the plugins that need them.

Non-finite values
-----------------

A NaN or an infinity (``nan``, ``-nan``, ``inf``, ``-inf``, as a number or as text) written to a
``float`` key is not stored, whatever the key's bounds and whoever writes it: a plugin, a Net-FIX
client (``@w`` or a value sentence), the ``state_persist`` restore or an init file.  Every
comparison with a NaN is false, so a stored NaN passes every limit test as in range: an oil
pressure alarm already showing would clear, with the flags clean.  An infinity would be clamped to
``min`` or ``max`` and shown as good.

Instead the entry keeps its last finite value and its timestamp, so a key with a *time to live*
also goes *Old* if no finite value follows, and *Bad* reads ``True``.  The write still fires the
callbacks, so every reader sees the flag.  The gateway logs one warning when this starts, naming
the key, the value and the plugin, and one when it ends.  It does not raise: a raise in a plugin's
thread can stop the thread, and every key it writes would then stay as it was, with clean flags.

The next finite write of the value ends it and clears this *Bad*.  The one-writer rule makes that
the same writer that sent the NaN.  A value the database clamps counts as finite.  It clears only
the database's *Bad*, never the writer's, and a writer clearing *Bad* by hand (``@f<key>;b;0``)
does not clear the database's: the value is still the stale one.

An aux value takes the same rule.  A non-finite ``lowAlarm`` would never alarm, so it is not
stored: the aux keeps its last finite value, or stays unset, and the entry reads *Bad* until that
aux is written a finite value or ``None``.  Writing the entry's value or another aux does not end
it.  Alarms keep working on the kept limit.

``bool``, ``int`` and ``str`` keys are unchanged: an ``int`` key still refuses ``nan`` with an
error, as it refuses any text that is not a whole number.

Counts: database variables
--------------------------

A key written with a lower-case letter is a template: with ``c: 6`` in
``database/variables.yaml``, ``CHTec`` is ``CHT11`` to ``CHT16``. The letters
and their counts are in that file (engines, cylinders, headset stations, ...).

An installation sets a count without editing ``variables.yaml``, with a
top-level ``variables:`` in ``preferences.yaml.custom``::

    variables:
      c: 4      # a four-cylinder engine
      h: 2      # two headset stations

Each entry replaces the file's count of the same name; a value that is not a
whole number of 0 or more is refused, logged, and the file's count stands.
This is where the configurator's config-pull writes the counts it manages.
Editing ``variables.yaml`` itself also works, but the gateway never updates an
edited shipped file again (it writes the new version beside it as
``variables.yaml.dist``), so later counts and new letters stop arriving.
