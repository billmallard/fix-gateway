#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The ctypes binding of our own inner loop's core (ILOOP2): the C in the
#  repository's top-level ilcore/ directory, which the gateway never loads.

"""Load and step the C core (``ilcore/ilcore.h``) from Python.

``build()`` compiles ``ilcore/ilcore.c`` into a shared library with the
flags CI uses (``-std=c99 -Wall -Wextra -Werror -pedantic``), into a cache
directory keyed on the source, and raises ``BuildError`` when there is no
compiler: the core is never skipped. ``Core`` holds one state and its
parameters and steps it. The structures here mirror the header field for
field, and ``Core`` refuses a library whose struct sizes differ.
"""

import ctypes
import hashlib
import os
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "..", "ilcore"))
CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2")

PITCH_SENSOR_LOST, AIR_DATA_LOST, NO_AIRSPEED = 1, 2, 3

F_RECOVERY = 0x0001
F_PITCH_CLIP = 0x0002
F_BANK_CLIP = 0x0004
F_ELEV_LIMIT = 0x0008
F_AIRSPEED_LOST = 0x0010
F_AOA_LOST = 0x0020
F_AOA_LIMIT = 0x0040
F_ELEV_SAT = 0x0080
F_AIL_SAT = 0x0100
F_OVERRIDE = 0x0200
F_PITCH_SLEW = 0x0400
F_BANK_SLEW = 0x0800


def _fields(names, ctype=ctypes.c_float):
    return [(n, ctype) for n in names.split()]


class Params(ctypes.Structure):
    _fields_ = _fields(
        "k_t k_q k_ti k_turn k_phi k_p k_pi v_ref_kias s_min s_max de_max de_rate da_max da_rate "
        "elev_limit_s pitch_min pitch_max bank_max roll_rate dn_normal dn_rec_up dn_rec_down "
        "rec_pitch_min rec_pitch_max rec_bank rec_exit_pitch_min rec_exit_pitch_max rec_exit_bank "
        "rec_exit_s rec_unload_bank aoa_max aoa_deg_per_unit sensor_timeout_s rc_pitch_deg "
        "rc_window_s rc_lag_s rc_fraction pitch_step")


class Inputs(ctypes.Structure):
    _fields_ = (_fields("dt") + _fields("engage", ctypes.c_int)
                + _fields("pitch_cmd bank_cmd theta phi att_age q p rate_age ias_kt tas_kt "
                          "airspeed_age alt_ft vs_fpm air_age aoa aoa_age")
                + _fields("aoa_agrees", ctypes.c_int) + _fields("de_now da_now")
                + _fields("override", ctypes.c_int))


class Outputs(ctypes.Structure):
    _fields_ = (_fields("engaged", ctypes.c_int)
                + _fields("de da pitch_flown bank_flown peff de_i s")
                + _fields("flags", ctypes.c_uint) + _fields("reason", ctypes.c_int))


RC_N = 32


class State(ctypes.Structure):
    _fields_ = (_fields("engaged", ctypes.c_int)
                + _fields("theta_c phi_c de_i da_i de da ias_good tas_good")
                + _fields("ias_heard recovery", ctypes.c_int)
                + _fields("rec_ok_s elev_at_limit_s")
                + [("rc_theta", ctypes.c_float * RC_N), ("rc_vs", ctypes.c_float * RC_N)]
                + _fields("rc_count rc_next", ctypes.c_int) + _fields("rc_since track_p")
                + _fields("lead_ok", ctypes.c_int))


class BuildError(RuntimeError):
    """No compiler, or the core does not compile cleanly."""


def _digest(src):
    h = hashlib.sha256()
    for name in ("ilcore.c", "ilcore.h"):
        with open(os.path.join(src, name), "rb") as f:
            h.update(f.read())
    h.update(" ".join(CFLAGS).encode())
    return h.hexdigest()[:16]


def compiler():
    cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        raise BuildError("no C compiler (set CC): the inner-loop core cannot be built")
    return cc


def build(src=SOURCE_DIR, cache=None):
    """The path of the core's shared library, built if it is not cached."""
    cache = cache or os.environ.get("ILCORE_CACHE") or os.path.join(tempfile.gettempdir(), "ilcore")
    os.makedirs(cache, exist_ok=True)
    lib = os.path.join(cache, "libilcore-%s.so" % _digest(src))
    if os.path.exists(lib):
        return lib
    tmp = lib + ".%d.tmp" % os.getpid()
    cmd = [compiler(), *CFLAGS, "-fPIC", "-shared", "-o", tmp, os.path.join(src, "ilcore.c"), "-lm"]
    run = subprocess.run(cmd, capture_output=True, text=True)
    if run.returncode != 0:
        raise BuildError("the core did not build: %s\n%s" % (" ".join(cmd), run.stdout + run.stderr))
    os.replace(tmp, lib)
    return lib


def load(path=None):
    dll = ctypes.CDLL(path or build())
    dll.ilc_default_params.argtypes = [ctypes.POINTER(Params)]
    dll.ilc_reset.argtypes = [ctypes.POINTER(State)]
    dll.ilc_step.argtypes = [ctypes.POINTER(State), ctypes.POINTER(Inputs),
                             ctypes.POINTER(Params), ctypes.POINTER(Outputs)]
    dll.ilc_reason_text.argtypes = [ctypes.c_int]
    dll.ilc_reason_text.restype = ctypes.c_char_p
    dll.ilc_sizes.argtypes = [ctypes.c_uint]
    dll.ilc_sizes.restype = ctypes.c_uint
    for i, cls in enumerate((Params, Inputs, Outputs, State)):
        if dll.ilc_sizes(i) != ctypes.sizeof(cls):
            raise BuildError("ilcore.h and %s disagree on %s (%d bytes against %d)"
                             % (__name__, cls.__name__, dll.ilc_sizes(i), ctypes.sizeof(cls)))
    return dll


class Core:
    """One core: its state, its parameters (``params``, defaults from the
    C, override any field by keyword), and ``step(**inputs)``, which returns
    the ``Outputs``. A field not given keeps its last value."""

    def __init__(self, dll=None, **params):
        self.dll = dll or load()
        self.params = Params()
        self.dll.ilc_default_params(ctypes.byref(self.params))
        for k, v in params.items():
            if not hasattr(self.params, k):
                raise AttributeError("no core parameter %s" % k)
            setattr(self.params, k, v)
        self.state = State()
        self.dll.ilc_reset(ctypes.byref(self.state))
        self.inputs = Inputs(aoa_age=-1.0)
        self.out = Outputs()

    def reset(self):
        self.dll.ilc_reset(ctypes.byref(self.state))

    def step(self, **inputs):
        for k, v in inputs.items():
            setattr(self.inputs, k, v)
        self.dll.ilc_step(ctypes.byref(self.state), ctypes.byref(self.inputs),
                          ctypes.byref(self.params), ctypes.byref(self.out))
        return self.out

    def reason_text(self, reason=None):
        r = self.out.reason if reason is None else reason
        return self.dll.ilc_reason_text(r).decode()
