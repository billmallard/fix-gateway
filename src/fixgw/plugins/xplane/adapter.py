#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  What the xplane plugin's loop calls on each of its adapters, declared once
#  (BRF39).

"""The shape of an xplane adapter, and the list the plugin runs.

An adapter is one job the plugin does beside its data rows: the autopilot, the
ADF, the COM and NAV radios, the audio panel, the crossfill. The plugin builds
one for each enabled entry in ``ADAPTERS`` (``fixgw.plugins.xplane``) and walks
the list at every step, so adding an adapter is one entry there and no edit to
the loop.

At each step the loop calls, in list order:

- at start, ``start()``;
- on subscribe and every re-subscribe, ``subscriptions()``: (index, dataref)
  pairs for RREF, cancelled the same way at stop;
- for each RREF (index, value) received, ``feed(index, value)``, until one
  adapter returns True; after the packet, ``publish()`` on each that took one;
- every pass, ``poll()``;
- at stop, ``stop()``, and after the thread has joined, ``close()``.

``claimed_keys()`` are keys the adapter keeps in step with the sim both ways,
so the plain ``datarefs`` and ``dataref_writes`` entries for them are dropped.
``written_keys()`` are the keys it writes that another source may share (the
``sdr_vor`` NAV slot check).  ``masks(dref)`` says the sim's value of a
``datarefs`` entry is not to be trusted right now (the GPS steering's echo):
the plugin holds that key old instead of writing it.
"""


class XplaneAdapter:
    """Every step a no-op, so an adapter defines only the ones it uses. A
    subclass sets ``enabled``; the plugin drops one that is not."""

    enabled = True

    def claimed_keys(self):
        return ()

    def written_keys(self):
        return ()

    def subscriptions(self):
        return []

    def masks(self, dref):
        return False

    def feed(self, index, value):
        return False

    def publish(self):
        pass

    def poll(self):
        pass

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


class OwnThread(XplaneAdapter):
    """An adapter with a transport and a thread of its own (the crossfill's
    TCP link): the loop starts, stops and closes it, and hands it the RREF
    values it asks for (``rref_subscriptions``, ``rref_feed``), if any."""

    def __init__(self, inner):
        self.inner = inner
        self.enabled = inner.enabled

    def subscriptions(self):
        sub = getattr(self.inner, "rref_subscriptions", None)
        return sub() if sub else []

    def feed(self, index, value):
        feed = getattr(self.inner, "rref_feed", None)
        return feed(index, value) if feed else False

    def start(self):
        self.inner.start()

    def stop(self):
        self.inner.stop()

    def close(self):
        self.inner.close()


class Entry:
    """One adapter the plugin may run. ``name`` is its config block;
    ``make(thread, block)`` builds it; ``wanted(block)`` says whether the
    block asks for it (default: ``enabled: true``)."""

    def __init__(self, name, make, wanted=None):
        self.name = name
        self.make = make
        self.wanted = wanted or _enabled

    def build(self, thread, cfg):
        """The adapter, or None when the config does not ask for it or it
        stays off."""
        block = cfg.get(self.name) or {}
        if not self.wanted(block):
            return None
        adapter = self.make(thread, block)
        return adapter if adapter.enabled else None


def udp(cls):
    """``make`` for an adapter that talks to the sim over the plugin's UDP
    socket: ``cls(parent, send, block)``."""
    def make(thread, block):
        return cls(thread.parent, thread._send_packet, block)
    return make


def _enabled(block):
    return block.get("enabled", False) is True
