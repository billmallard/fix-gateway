#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The Net-FIX ASCII wire format (doc/appendix/netfixascii.rst): the sentence
#  framing and the quality-flag field, both ways.
#
#  A data sentence is `ID;value;flags\n`. From the server the flag field is
#  five digits in the order `aobfs`; from a client it is `abfs`, with no old
#  flag, and digits a client leaves off are 0. Each of these used to be built
#  or parsed by hand where it was needed, ten times in fix-gateway (audit 7.2
#  CS4), and a hand copy that drifted a place is how a pyEfis `bad` landed as
#  `fail` (NFX1) and data_playback shifted every flag (fix-gateway#46).
#
#  Used by the Net-FIX server plugin and the fixgw.netfix client, the way
#  fixgw/nmea_fix.py is the one NMEA codec (NFX2, AER-6932).

# The flag letters in the order each side sends them.
SERVER_FLAGS = "aobfs"
CLIENT_FLAGS = "abfs"


def flags_field(letters, order):
    """The flag field for the set *letters*, in *order*: ``flags_field("ab",
    SERVER_FLAGS)`` is ``"10100"``."""
    return "".join("1" if c in letters else "0" for c in order)


def flag_letters(field, order):
    """The letters set in the flag *field*, in *order*: ``flag_letters(
    "10100", SERVER_FLAGS)`` is ``"ab"``. A digit that is not there is 0."""
    return "".join(c for c, bit in zip(order, field) if bit == "1")


def client_flags(field):
    """A client's flag *field* as a tuple of (annunciate, bad, fail, secfail):
    True for a 1, False for a 0 or a digit left off, None for any other
    character, which leaves that flag as it is."""
    field = field.ljust(len(CLIENT_FLAGS), "0")[: len(CLIENT_FLAGS)]
    return tuple({"1": True, "0": False}.get(c) for c in field)


def db_flag_letters(value):
    """The letters set in a fixgw database read, the tuple (value, annunciate,
    old, bad, fail, secfail)."""
    return "".join(c for c, bit in zip(SERVER_FLAGS, value[1:6]) if bit)


def server_sentence(key, value, prefix=""):
    """The server's sentence for *key*: ``KEY;value;aobfs`` for a database
    read, ``KEY;value`` for an aux value, which carries no flags. *prefix* is
    the command a reply answers (``@r``, ``@w``)."""
    if type(value) is tuple:
        field = flags_field(db_flag_letters(value), SERVER_FLAGS)
        return "{}{};{};{}\n".format(prefix, key, value[0], field)
    return "{}{};{}\n".format(prefix, key, value)


def client_sentence(key, value, letters=""):
    """A client's data sentence: ``KEY;value;abfs``."""
    return "{};{};{}\n".format(key, value, flags_field(letters, CLIENT_FLAGS))


def split_data(sentence):
    """A data sentence as [key, value] or [key, value, flags]. Raises
    ValueError for any other number of fields: the spec ignores a sentence
    with only an ID, or with more than three fields."""
    x = sentence.strip().split(";")
    if len(x) not in (2, 3):
        raise ValueError("Bad Frame {}".format(sentence.strip()))
    return x


class LineReader:
    """Split a Net-FIX byte stream into sentences.

    Feed it each recv() as it arrives; it returns the complete sentences, as
    str without the newline, and keeps the rest for the next read. It splits
    on the newline byte before decoding: 0x0A never occurs inside a UTF-8
    multi-byte character, so a character split across two reads is joined
    before it is decoded. Decoding each recv() on its own failed on that
    split, and the server then handled the previous read's sentences a second
    time (audit 7.2 CS3). A sentence that is not UTF-8 is dropped and handed
    to *on_error*, if given; the sentences around it are kept.
    """

    def __init__(self, on_error=None):
        self.on_error = on_error
        self._buff = b""

    def feed(self, data):
        lines = (self._buff + data).split(b"\n")
        self._buff = lines.pop()
        out = []
        for raw in lines:
            try:
                out.append(raw.decode("utf-8"))
            except UnicodeDecodeError:
                if self.on_error is not None:
                    self.on_error(raw)
        return out
