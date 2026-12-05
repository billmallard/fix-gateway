"""A pyavtools-style database over netfix, enough for pyEfis's FixBridge
(from AER-4464's v27_follow.py)."""
from collections import defaultdict


class NfxItem:
    class _Sig:
        def connect(self, *_):
            pass

    def __init__(self, c, key, dtype):
        self.c, self.key, self.dtype = c, key, dtype
        self.valueWrite = defaultdict(NfxItem._Sig)
        self._v = None

    @property
    def value(self):
        if self._v is None:
            raw = self.c.read(self.key)[0]
            if raw.startswith("ERR"):
                raise KeyError(self.key)
            self._v = {"int": lambda s: int(float(s or 0)), "float": lambda s: float(s or 0)}.get(
                self.dtype, str)(raw)
        return self._v

    @value.setter
    def value(self, v):
        self._v = v

    def output_value(self):
        r = self.c.write(self.key, self._v)
        if not str(r).startswith("@w"):
            raise RuntimeError("write %s=%r: %s" % (self.key, self._v, r))


class NfxDb:
    def __init__(self, c, specs):
        self.c, self.specs, self.items = c, specs, {}

    def get_item(self, key):
        if key not in self.items:
            self.items[key] = NfxItem(self.c, key, self.specs.get(key, "str"))
        return self.items[key]
