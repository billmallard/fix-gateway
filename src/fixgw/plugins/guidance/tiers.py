#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The monitoring tiers (ILMON1, fix-gateway#820): doc/flight_guidance.md
#  section 9.13.

"""What each monitoring tier asks of the inner loop, and what is short.

The tier is a property of the installation, set once in the guidance
plugin's config (``monitoring_tier``), never switched in flight: the system
does not know the weather. It sets how low the autopilot is used (the
heights of section 9.13), not how low an approach is flown, and it changes
no protection: the guidance computer runs the same monitors in every tier.

At engage the guidance computer holds what the inner loop declares on
``ILMON`` (``fixgw.inner_loop.MON``) against the tier and says what is short,
once, on ``APMSG`` ("engage and say so", Bill's default, 2026-12-28), in
the pilot's words: the servo controller, a backup computer, its limits; no
"inner loop", "lane" or "tier" on the message line (Bill, 2026-12-29). A
provider that declares nothing brings nothing. Two cases are refused instead,
in ``Guidance._contract_refusal`` and not here (Bill, 2026-12-28, AER-9300):
an attitude-level axis on a provider without bounds and limits, or without an
attitude of its own, unless the provider is a simulator's.

- **Sim**: nothing is asked. A provider that does not declare ``SIM`` is
  said ("AP on: config says simulator, servo controller is real").
- **Soft IFR**: on an axis flown at attitude level, 9.11's bounds and limits
  (``BOUNDS``, ``LIMITS``). Its own attitude, air data and inertial check
  are recommended: logged and on the status, not said.
- **Hard IFR**: Soft IFR's, and its own attitude, air data and inertial
  check (``OWNATT``, ``OWNADC``, ``INERTIALV``), and a second gateway lane.
  The guidance computer reads no lane state (CERT13b to CERT13e build the
  lanes), so the lane is always short until a lane key exists.
"""

from fixgw.inner_loop import BOUNDS, INERTIAL_V, LIMITS, OWN_ADC, OWN_ATT, OWN_STATIC, SIM

SIM_TIER, SOFT_IFR, HARD_IFR = "sim", "soft_ifr", "hard_ifr"
NAMES = {SIM_TIER: "Sim", SOFT_IFR: "Soft IFR", HARD_IFR: "Hard IFR"}
DEFAULT = SOFT_IFR      # one gateway, as every installation is today
LANE = "LANE"           # not an ILMON word: the installation's, not the provider's

# What the pilot reads for each, in the order said: the lane first, since
# no Hard IFR installation has one yet.
# The pilot's words (Bill, 2026-12-29, AER-9326: plain words, no
# architecture names on the message line): the box is the servo controller,
# the second lane a backup computer, BOUNDS and LIMITS together its limits.
SAID = ((LANE, "backup computer"), (BOUNDS, "servo limits"), (LIMITS, "servo limits"),
        (OWN_ATT, "own attitude sensor"), (OWN_ADC, "own air data"),
        (INERTIAL_V, "air data cross-check"), (OWN_STATIC, "own static port"))
MSG_MAX = 64            # APMSG's
NO_LIMITS = "servo controller has no limits of its own"
NO_ATTITUDE = "servo controller has no attitude sensor of its own"
NOT_SIM = "AP on: config says simulator, servo controller is real"


def tier(config_value):
    """The tier a config value names; None or "" is the default. Anything
    else is a config error, raised at start, never guessed."""
    if config_value in (None, ""):
        return DEFAULT
    value = str(config_value).strip().lower().replace(" ", "_")
    if value not in NAMES:
        raise ValueError("monitoring_tier %r is not one of %s"
                         % (config_value, ", ".join(sorted(NAMES))))
    return value


def asked(name, levels):
    """(required, recommended): the words ``name`` asks of a provider
    flying ``levels`` (``fixgw.inner_loop.Levels``)."""
    if name == SIM_TIER:
        return frozenset(), frozenset()
    required = {BOUNDS, LIMITS} if levels is not None and levels.attitude else set()
    own = {OWN_ATT, OWN_ADC, INERTIAL_V}
    if name == SOFT_IFR:
        return frozenset(required), frozenset(own)
    return frozenset(required | own | {LANE}), frozenset({OWN_STATIC})


def short(name, words, levels):
    """(required missing, recommended missing), each in ``SAID`` order."""
    required, recommended = asked(name, levels)
    order = [w for w, _ in SAID]
    return ([w for w in order if w in required and w not in words],
            [w for w in order if w in recommended and w not in words])


def message(name, words, levels):
    """What ``APMSG`` says at engage, or "" when the tier is met. The list
    ends ", +N" where APMSG has no room for the rest; the status has it
    all."""
    if name == SIM_TIER:
        return "" if SIM in words else NOT_SIM
    missing = short(name, words, levels)[0]
    if not missing:
        return ""
    if name == SOFT_IFR:
        # Only BOUNDS and LIMITS are asked, and only a simulator's box gets
        # here without them: the others are refused (computer.py).
        return "AP on: " + NO_LIMITS
    labels = _labels(missing)
    head = "AP on, not Hard IFR equipped: no "
    for n in range(len(labels), 0, -1):
        text = head + ", ".join(labels[:n])
        if n < len(labels):
            text += ", +%d" % (len(labels) - n)
        if len(text) <= MSG_MAX:
            return text
    return (head + "%d items" % len(labels))[:MSG_MAX]


def _labels(words):
    """The pilot's words for ``words``, in order, each once (BOUNDS and
    LIMITS are both "servo limits")."""
    said, out = dict(SAID), []
    for w in words:
        if said[w] not in out:
            out.append(said[w])
    return out


def status(name, words, levels):
    """The status line: the tier, met or what is short, and what the
    provider declared."""
    missing, recommended = short(name, words, levels)
    if name == SIM_TIER:
        verdict = "met" if SIM in words else "the servo controller is not a simulator's"
    elif missing:
        verdict = "not met: no " + ", ".join(_labels(missing))
    else:
        verdict = "met"
    text = "%s: %s; declared %s" % (NAMES[name], verdict,
                                  ",".join(sorted(words)) or "nothing")
    if recommended and name != SIM_TIER:
        text += "; recommended, not brought: " + ", ".join(_labels(recommended))
    return text
