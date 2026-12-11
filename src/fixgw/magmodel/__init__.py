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

import math
import os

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
    """One coefficient file.  `epoch` and `name` come from its header."""

    def __init__(self, path=MODEL_FILE):
        with open(path) as f:
            lines = f.read().splitlines()
        head = lines[0].split()
        self.epoch = float(head[0])
        self.name = head[1]
        self.valid_until = self.epoch + VALID_YEARS
        self.nmax = 0
        rows = []
        for line in lines[1:]:
            parts = line.split()
            if len(parts) != 6:
                break  # the 9999... trailer
            n, m = int(parts[0]), int(parts[1])
            rows.append((n, m) + tuple(float(p) for p in parts[2:]))
            self.nmax = max(self.nmax, n)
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
