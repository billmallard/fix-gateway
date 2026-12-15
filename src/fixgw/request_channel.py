"""The request keys a plugin listens on: one call per value write.

A request key is one a head writes to ask a plugin for something: a command
line (COMCMDd, NAVCMDd, FPLCMD) or a setting (COMSTDFREQSETd, ...).  The
database fires an item's callbacks on every value write and again on every
flag change, and Net-FIX's flag sentence drives the flag setters.  A plugin
that acted on every callback ran the last request again on each flag change:
one "1 SWAP" on COMCMD1, then bad on and off, sent the flip-flop three times,
and a toggle sent an even number of times is no swap at all (CMDREPLAY1,
AER-7728).

A flag change leaves the item's timestamp alone and a write stamps it, so
(timestamp, value) names one write.  This is the AUDCMD dedupe in
plugins/audio, shared.  The command keys and their writers are granted in
tools/check_key_writers.py (COMMAND_KEYS).
"""


class RequestChannel:
    """The request callbacks of one plugin, so it can drop them all on close.

    ``plugin`` is the fixgw plugin (``db_get_item``, ``db_callback_add``,
    ``db_callback_del``).
    """

    def __init__(self, plugin):
        self.plugin = plugin
        self.callbacks = []

    def listen(self, key, func):
        """Call ``func(value)`` once per value write to ``key``, on the
        writer's thread, with the bare value.  A callback for a flag change
        alone is dropped.  A write the same as the one before still counts:
        a pilot may ask for the same frequency twice."""
        item = self.plugin.db_get_item(key)
        # What is on the key now was written before we listened: not ours.
        last = [(item.timestamp, item.value[0])]

        def callback(_key, value, _udata):
            value = value[0] if isinstance(value, tuple) else value
            stamp = (item.timestamp, value)
            if stamp == last[0]:
                return
            last[0] = stamp
            func(value)

        self.plugin.db_callback_add(key, callback)
        self.callbacks.append((key, callback))

    def close(self):
        for key, cb in self.callbacks:
            try:
                self.plugin.db_callback_del(key, cb)
            except Exception:
                pass
        self.callbacks = []
