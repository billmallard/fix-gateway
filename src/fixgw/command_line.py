"""The ``"<seq> VERB [arg ...]"`` command line, parsed in one place (BRF40).

A head asks a plugin for something by writing one line to a command key:
FPLCMD (flightplan), AUDCMD (audio), COMCMDd (xplane COM) and NAVCMDd (xplane
NAV, sdr_vor).  The line is a whole-number seq, a verb and the verb's
arguments, separated by white space, and the verb is read in any case.  What
the seq means is the channel's: flightplan acks it on FPLCMDACK, the others
only check that it is a number.  Which verbs a channel takes, and what their
arguments mean, is the plugin's; the line itself is this module's, so a new
command channel imports it rather than writing a fifth parser
(architecture_audit.md 7.18 NR1).
"""


class Refused(Exception):
    """A request refused: ``cause`` is what the plugin logs once, ``text``
    the line it logs."""

    def __init__(self, cause, text):
        super().__init__(text)
        self.cause = cause
        self.text = text


def parse(line):
    """``(seq, VERB, args)`` for one command line: seq an int, the verb
    upper-cased, ``args`` the remaining words as written.  Raises Refused,
    cause ``("parse", "short")`` for a line with no verb and ``("parse",
    "seq")`` for a seq that is not a whole number."""
    parts = ("" if line is None else str(line)).split()
    if len(parts) < 2:
        raise Refused(("parse", "short"), "%r is not \"<seq> VERB args\"" % (line,))
    try:
        seq = int(parts[0])
    except ValueError:
        raise Refused(("parse", "seq"), "seq %r is not a whole number" % (parts[0],))
    return seq, parts[1].upper(), parts[2:]


def verb(line):
    """The verb of a command line, or None when the line does not parse (no
    seq, or no verb)."""
    try:
        return parse(line)[1]
    except Refused:
        return None
