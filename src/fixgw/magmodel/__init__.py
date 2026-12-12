#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Magnetic variation from position: the World Magnetic Model (BRF49,
#  fix-gateway#466).
#
#  The coefficients are NOAA/NGA's WMM2025, a public-domain work, carried
#  unchanged as WMM2025.COF (NCEI, WMM2025COF.zip, released 2024-12-17; header
#  "2025.0 WMM-2025 11/13/2024").  The model is valid from its epoch to five
#  years after it, 2025.0 to 2030.0, and is replaced on that cycle: a new
#  model is a new .COF file here and a new MODEL_FILE.
#
#  The synthesis is the one in the WMM technical report (NOAA Technical
#  Report NESDIS/NCEI, "The US/UK World Magnetic Model for 2025-2030",
#  section 1.2): geodetic to geocentric, Schmidt semi-normalised Legendre
#  functions, the field in spherical components, rotated back to geodetic.
#  tests/test_magmodel.py holds it to every row of NCEI's WMM2025 test
#  values.
#
#  Sign: declination is positive EAST, the model's convention.  The FIX key
#  MAGVAR is positive WEST (MAG = TRUE + MAGVAR), so MAGVAR = -declination.
#
#  A data pack can deliver a newer model (MAGVAR2, AER-7889): the `magmodel`
#  pack kind, an `mp-magmodel/1` JSON document holding a .COF verbatim.
#  load_pack() checks it and select() picks it over the shipped model only
#  when it is newer; anything wrong with it leaves the shipped model in use.

import hashlib
import json
import math
import os
import re

MODEL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "WMM2025.COF")

# The model's validity, years after its epoch.
VALID_YEARS = 5.0

# The WMM's own reliability zones, by the horizontal field strength H (WMM2025
# report, "Blackout Zones"): below 2000 nT the compass is unreliable and the
# declination is not to be used; 2000 to 6000 nT is the caution zone.
BLACKOUT_NT = 2000.0
CAUTION_NT = 6000.0

# WGS-84, and the model's reference radius (km).
_A = 6378.137
_F = 1.0 / 298.257223563
_E2 = _F * (2.0 - _F)
_RE = 6371.2

FT_TO_KM = 0.0003048


class Model(object):
    """One coefficient file.  `epoch` and `name` come from its header.

    `text` is the file's contents, for a model that is not on disk (a pack).
    `source` says where it came from: "built-in" or "pack"."""

    def __init__(self, path=MODEL_FILE, text=None, source="built-in"):
        if text is None:
            with open(path) as f:
                text = f.read()
        lines = text.splitlines()
        head = lines[0].split()
        self.epoch = float(head[0])
        self.name = head[1]
        self.version = version_key(self.name)
        self.valid_until = self.epoch + VALID_YEARS
        self.source = source
        self.path = path
        self.nmax = 0
        rows = []
        for line in lines[1:]:
            parts = line.split()
            if len(parts) != 6:
                break  # the 9999... trailer
            n, m = int(parts[0]), int(parts[1])
            rows.append((n, m) + tuple(float(p) for p in parts[2:]))
            self.nmax = max(self.nmax, n)
        # Every (n, m) for 1 <= n <= nmax, once: a truncated file is not a
        # smaller model, it is a broken one.
        if sorted((r[0], r[1]) for r in rows) != [
            (n, m) for n in range(1, self.nmax + 1) for m in range(n + 1)
        ]:
            raise ValueError("coefficients missing or repeated")
        size = self.nmax + 1
        self._g = [[0.0] * size for _ in range(size)]
        self._h = [[0.0] * size for _ in range(size)]
        self._gdot = [[0.0] * size for _ in range(size)]
        self._hdot = [[0.0] * size for _ in range(size)]
        for n, m, g, h, gdot, hdot in rows:
            self._g[n][m], self._h[n][m] = g, h
            self._gdot[n][m], self._hdot[n][m] = gdot, hdot
        # Schmidt semi-normalisation factors for the Gauss-normalised
        # functions computed in field().
        s = [[0.0] * size for _ in range(size)]
        s[0][0] = 1.0
        for n in range(1, size):
            s[n][0] = s[n - 1][0] * (2 * n - 1) / n
            for m in range(1, n + 1):
                s[n][m] = s[n][m - 1] * math.sqrt((n - m + 1) * (2 if m == 1 else 1) / (n + m))
        self._schmidt = s

    def valid(self, year):
        return self.epoch <= year < self.valid_until

    def label(self):
        """The model's name as NCEI writes it, without the hyphen of the
        .COF header: WMM2025, WMM2025v2."""
        return self.name.replace("-", "")

    def field(self, lat, lon, alt_km, year):
        """(declination deg east, horizontal intensity H nT) at geodetic
        `lat`, `lon` (deg), height `alt_km` above the ellipsoid, decimal
        `year`.  Outside the model's validity the secular variation is
        extrapolated; the caller decides what that is worth (valid())."""
        # Clear of the poles, where the east component's 1/sin(theta) is 0/0.
        lat = max(-89.999, min(89.999, lat))
        phi = math.radians(lat)
        lam = math.radians(lon)
        sinphi = math.sin(phi)
        cosphi = math.cos(phi)
        rc = _A / math.sqrt(1.0 - _E2 * sinphi * sinphi)
        p = (rc + alt_km) * cosphi
        z = (rc * (1.0 - _E2) + alt_km) * sinphi
        r = math.hypot(p, z)
        phic = math.asin(z / r)  # geocentric latitude

        # Legendre functions in the colatitude theta: ct = cos, st = sin.
        ct = math.sin(phic)
        st = math.cos(phic)
        size = self.nmax + 1
        P = [[0.0] * size for _ in range(size)]
        dP = [[0.0] * size for _ in range(size)]
        P[0][0] = 1.0
        for n in range(1, size):
            for m in range(n + 1):
                if n == m:
                    P[n][m] = st * P[n - 1][m - 1]
                    dP[n][m] = st * dP[n - 1][m - 1] + ct * P[n - 1][m - 1]
                else:
                    k = 0.0
                    p2 = dp2 = 0.0
                    if n > 1 and m <= n - 2:
                        k = ((n - 1) ** 2 - m * m) / ((2 * n - 1) * (2 * n - 3))
                        p2, dp2 = P[n - 2][m], dP[n - 2][m]
                    P[n][m] = ct * P[n - 1][m] - k * p2
                    dP[n][m] = ct * dP[n - 1][m] - st * P[n - 1][m] - k * dp2

        dt = year - self.epoch
        ratio = _RE / r
        br = bt = bp = 0.0
        aor = ratio * ratio
        for n in range(1, size):
            aor *= ratio  # (a/r)^(n+2)
            for m in range(n + 1):
                s = self._schmidt[n][m]
                g = (self._g[n][m] + dt * self._gdot[n][m]) * s
                h = (self._h[n][m] + dt * self._hdot[n][m]) * s
                cm = math.cos(m * lam)
                sm = math.sin(m * lam)
                gh = g * cm + h * sm
                br += (n + 1) * aor * gh * P[n][m]
                bt -= aor * gh * dP[n][m]
                bp += aor * m * (g * sm - h * cm) * P[n][m]
        bp /= st

        # Spherical (north, east, down) to geodetic.
        x_s = -bt
        y = bp
        z_s = -br
        d = phic - phi
        x = x_s * math.cos(d) - z_s * math.sin(d)
        return math.degrees(math.atan2(y, x)), math.hypot(x, y)


_VERSION = re.compile(r"^WMM-?(\d{4})(?:v(\d+))?$")


def version_key(name):
    """A sortable version for a WMM name: WMM-2025 or WMM2025 is (2025, 1),
    WMM2025v2 (an out-of-cycle release, like WMM2015v2 in 2019) is (2025, 2).
    Anything else raises ValueError."""
    m = _VERSION.match(name)
    if m is None:
        raise ValueError("not a WMM model name: {!r}".format(name))
    return (int(m.group(1)), int(m.group(2) or 1))


PACK_SCHEMA = "mp-magmodel/1"

# A pack's own check values must agree with its model to NCEI's printed
# precision (declination to 0.01 deg), and there must be enough of them to
# mean something.
CHECK_TOLERANCE = 0.006
MIN_CHECKS = 10


class PackError(ValueError):
    """A magmodel pack that is not used, and why."""


def load_pack(path):
    """The model in an `mp-magmodel/1` pack, or PackError.

    The device's updater installs a pack only after its manifest signature
    and sha256 check, so a file here has passed both.  This checks what can
    still go wrong after that: a file damaged or edited on disk, or a pack
    whose contents disagree with themselves.  The .COF's sha256 must match,
    its header must name the pack's version and epoch, and the model must
    reproduce every one of the pack's check values (NCEI's test values)."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise PackError("unreadable: {}".format(e))
    if not isinstance(doc, dict) or doc.get("schema") != PACK_SCHEMA:
        raise PackError("schema is not {}".format(PACK_SCHEMA))
    try:
        cof = doc["cof"]
        if hashlib.sha256(cof.encode("utf-8")).hexdigest() != doc["cof_sha256"]:
            raise PackError("cof_sha256 does not match the coefficients")
        try:
            model = Model(path=path, text=cof, source="pack")
        except (ValueError, IndexError) as e:
            raise PackError("coefficients do not parse: {}".format(e))
        if version_key(doc["version"]) != model.version:
            raise PackError("version {} but the coefficients are {}".format(doc["version"], model.name))
        if float(doc["epoch"]) != model.epoch:
            raise PackError("epoch {} but the coefficients say {}".format(doc["epoch"], model.epoch))
        until = float(doc["valid_until"])
        if not model.epoch < until <= model.epoch + 2 * VALID_YEARS:
            raise PackError("valid_until {} is not after the epoch".format(until))
        model.valid_until = until
        checks = doc["checks"]
        if len(checks) < MIN_CHECKS:
            raise PackError("{} check values, fewer than {}".format(len(checks), MIN_CHECKS))
        for c in checks:
            d, _h = model.field(float(c["lat"]), float(c["lon"]), float(c["alt_km"]), float(c["year"]))
            if abs(d - float(c["decl"])) > CHECK_TOLERANCE:
                raise PackError("check value at {}, {} is {:.2f}, the model gives {:.3f}".format(
                    c["lat"], c["lon"], float(c["decl"]), d))
    except PackError:
        raise
    except (KeyError, TypeError, ValueError) as e:
        raise PackError("malformed: {!r}".format(e))
    return model


def select(builtin, pack_path, year):
    """(model, note): the model to use, and a one-line reason when a pack was
    there and is not the one used (None otherwise).

    The pack's model wins only when it loads, is newer than `builtin` (a later
    epoch, or an out-of-cycle release of the same one), and its epoch has
    begun.  Anything else keeps `builtin`: a bad pack never costs MAGVAR."""
    if not pack_path or not os.path.exists(pack_path):
        return builtin, None
    try:
        pack = load_pack(pack_path)
    except PackError as e:
        return builtin, "refused ({})".format(e)
    if pack.version <= builtin.version:
        return builtin, "{} is not newer than the built-in {}".format(pack.label(), builtin.label())
    if year < pack.epoch:
        return builtin, "{} starts at {}".format(pack.label(), pack.epoch)
    return pack, None


_model = None


def model():
    """The shipped model, loaded once."""
    global _model
    if _model is None:
        _model = Model()
    return _model


def decimal_year(t):
    """A POSIX time as a decimal year, UTC."""
    import datetime

    when = datetime.datetime.fromtimestamp(t, tz=datetime.timezone.utc)
    start = datetime.datetime(when.year, 1, 1, tzinfo=datetime.timezone.utc)
    end = datetime.datetime(when.year + 1, 1, 1, tzinfo=datetime.timezone.utc)
    return when.year + (when - start).total_seconds() / (end - start).total_seconds()
