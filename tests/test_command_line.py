"""The "<seq> VERB [arg ...]" grammar (BRF40, AER-7827): the line rules in
fixgw.command_line, and every command channel's verb set read through them.

The channels are FPLCMD (flightplan), AUDCMD (audio), COMCMDd (xplane COM)
and NAVCMDn (xplane NAV, sdr_vor).  Each plugin's own tests cover what its
verbs do; this file covers that each channel reads the line the same way."""

import pytest

from fixgw import command_line
from fixgw.command_line import Refused, parse, verb
from fixgw.plugins.audio import panel as audio_panel
from fixgw.plugins.flightplan import engine as fpl_engine
from fixgw.plugins.xplane import com as xp_com
from fixgw.plugins.xplane import nav as xp_nav
import fixgw.plugins.sdr_vor as sdr_vor


CHANNELS = {
    "FPLCMD": fpl_engine.VERBS,
    "AUDCMD": audio_panel.VERBS,
    "COMCMD": xp_com.VERBS,
    "NAVCMD xplane": xp_nav.VERBS,
    "NAVCMD sdr_vor": sdr_vor.VERBS,
}
EVERY_VERB = sorted({(ch, v) for ch, verbs in CHANNELS.items() for v in verbs})

# Lines that are not "<seq> VERB ...": no verb, or a seq that is no number.
SHORT = [None, "", "   ", "7", "SWAP", " 12 "]
BAD_SEQ = ["X SWAP", "1.5 SWAP", "SWAP 1", "- SWAP", "0x1 SWAP"]


# ---- the line ---------------------------------------------------------------

def test_a_line_is_seq_verb_and_args_as_written():
    assert parse("12 ACT 3") == (12, "ACT", ["3"])
    assert parse("12 DTO") == (12, "DTO", [])
    assert parse("4 listen 3 nav1 on") == (4, "LISTEN", ["3", "nav1", "on"])


def test_white_space_of_any_run_separates_words():
    assert parse("  5\tvol   2\t-12  ") == (5, "VOL", ["2", "-12"])


def test_the_seq_is_any_whole_number():
    assert parse("-3 SWAP")[0] == -3
    assert parse("+3 SWAP")[0] == 3
    assert parse("0 SWAP")[0] == 0


@pytest.mark.parametrize("line", SHORT)
def test_a_line_without_a_verb_is_refused_short(line):
    with pytest.raises(Refused) as r:
        parse(line)
    assert r.value.cause == ("parse", "short")
    assert verb(line) is None


@pytest.mark.parametrize("line", BAD_SEQ)
def test_a_seq_that_is_not_a_whole_number_is_refused(line):
    with pytest.raises(Refused) as r:
        parse(line)
    assert r.value.cause == ("parse", "seq")
    assert verb(line) is None


def test_refused_carries_cause_and_text():
    r = Refused(("MIC", "I3"), "station 3 is a passenger")
    assert r.cause == ("MIC", "I3")
    assert r.text == str(r) == "station 3 is a passenger"


# ---- every channel's verbs ----------------------------------------------------

@pytest.mark.parametrize("channel,v", EVERY_VERB)
def test_every_verb_is_one_upper_case_word(channel, v):
    assert v == v.upper() and v.split() == [v]


@pytest.mark.parametrize("channel,v", EVERY_VERB)
def test_every_verb_reads_in_any_case(channel, v):
    for spelt in (v, v.lower(), v.capitalize()):
        assert verb("9 " + spelt) == v
        assert parse("9 %s 1 2" % spelt) == (9, v, ["1", "2"])


def test_the_xplane_and_sdr_vor_channels_use_the_shared_grammar():
    # No private copy of the verb parser is left in these modules.
    for module in (xp_com, xp_nav, sdr_vor):
        assert module.command_line is command_line
        assert not hasattr(module, "_verb")
        assert not hasattr(module, "command_verb")
    assert audio_panel.Refused is Refused


# FPLCMD: each verb, with an argument it takes, gets past the grammar to its
# own handler (its refusal, if any, is never PARSE: flightplan also answers
# PARSE for a bad argument); anything else is PARSE, acked -seq, and a line
# that does not parse is acked -1.
NO_FIX = (0.0, 0.0, False)
FPL_ARG = {"ACT": "1", "DTO": "", "DTOX": "", "SUSP": "", "RESUME": "",
           "SCALE": "AUTO", "OBS": "90", "RAIM": "", "RULES": "IFR", "ALTN": "KSBP 35.2 -120.6"}


def test_fplcmd_arg_table_names_every_verb():
    assert set(FPL_ARG) == set(fpl_engine.VERBS)


@pytest.mark.parametrize("v", fpl_engine.VERBS)
def test_fplcmd_dispatches_every_verb(v):
    for spelt in (v, v.lower()):
        line = "3 %s %s" % (spelt, FPL_ARG[v])
        ack, msg = fpl_engine.Engine().handle_command(line, NO_FIX)
        assert abs(ack) == 3 and msg != "PARSE", (line, ack, msg)


def test_fplcmd_refuses_an_unknown_verb_and_an_unparsed_line():
    e = fpl_engine.Engine()
    assert e.handle_command("3 SWAP", NO_FIX) == (-3, "PARSE")
    for line in SHORT + BAD_SEQ:
        assert e.handle_command(line, NO_FIX) == (-1, "PARSE"), line


# AUDCMD: each verb gets past the grammar to its own handler, which refuses
# the bare verb for its arguments; anything else is refused as a verb, and a
# line that does not parse is refused as the grammar refuses it.
def test_audcmd_verbs_are_the_panels_handlers():
    handlers = {n[3:] for n in dir(audio_panel.Panel) if n.startswith("_v_")}
    assert handlers == set(audio_panel.VERBS)


@pytest.mark.parametrize("v", audio_panel.VERBS)
def test_audcmd_dispatches_every_verb(v):
    with pytest.raises(Refused) as r:
        audio_panel.Panel(4).apply("3 %s" % v.lower())
    assert r.value.cause == (v, "args")


def test_audcmd_refuses_an_unknown_verb_and_an_unparsed_line():
    p = audio_panel.Panel(4)
    with pytest.raises(Refused) as r:
        p.apply("3 swap")
    assert r.value.cause == ("verb", "SWAP")
    for line in SHORT + BAD_SEQ:
        with pytest.raises(Refused) as r:
            p.apply(line)
        assert r.value.cause[0] == "parse", line
