# The Net-FIX wire codec, and the fixgw.netfix client, against the spec
# vectors in tests/fixtures/netfix_spec_vectors.yaml (NFX2, AER-6932). The
# server runs the same table in tests/plugins/netfix/test_spec_vectors.py.
import os

import pytest
import yaml

import fixgw.netfix as netfix
from fixgw.netfix import wire

with open(os.path.join(os.path.dirname(__file__), "fixtures", "netfix_spec_vectors.yaml")) as f:
    VECTORS = yaml.safe_load(f)

S2C = VECTORS["server_to_client"]
C2S = VECTORS["client_to_server"]
CANONICAL = [v for v in C2S if v["canonical"]]


def ids(vectors):
    return [v["sentence"] for v in vectors]


# A database read for the vector: the value, then a o b f s.
def db_tuple(v):
    return (v["value"],) + tuple(c in v["flags"] for c in "aobfs")


@pytest.mark.parametrize("v", S2C, ids=ids(S2C))
def test_codec_server_to_client(v):
    """FIXGW-NET-009 | Codec server to client."""
    assert wire.server_sentence(v["key"], db_tuple(v)) == v["sentence"] + "\n"
    key, value, field = wire.split_data(v["sentence"])
    assert (key, value) == (v["key"], v["value"])
    assert wire.flag_letters(field, wire.SERVER_FLAGS) == v["flags"]


@pytest.mark.parametrize("v", C2S, ids=ids(C2S))
def test_codec_client_to_server(v):
    """FIXGW-NET-009 | Codec client to server."""
    x = wire.split_data(v["sentence"])
    assert x[0] == v["key"]
    assert wire.client_flags(x[2] if len(x) > 2 else "") == tuple(
        c in v["flags"] for c in "abfs"
    )


@pytest.mark.parametrize("v", CANONICAL, ids=ids(CANONICAL))
def test_codec_encodes_the_canonical_client_sentence(v):
    """FIXGW-NET-009 | Codec encodes the canonical client sentence."""
    value = v["sentence"].split(";")[1]
    assert wire.client_sentence(v["key"], value, v["flags"]) == v["sentence"] + "\n"


@pytest.mark.parametrize("sentence", VECTORS["ignored"])
def test_codec_refuses_a_sentence_the_spec_ignores(sentence):
    """FIXGW-NET-009 | Codec refuses a sentence the spec ignores."""
    with pytest.raises(ValueError):
        wire.split_data(sentence)


def test_client_flags_other_characters_leave_the_flag_as_it_is():
    assert wire.client_flags("1x0") == (True, None, False, False)


@pytest.mark.parametrize("v", S2C, ids=ids(S2C))
def test_client_decodes_server_sentences(v):
    """FIXGW-NET-009 | Client decodes server sentences."""
    assert netfix.decodeDataString(v["sentence"]) == (v["key"], v["value"], v["flags"])
    assert netfix.decodeDataString("@r" + v["sentence"])[1:] == (v["value"], v["flags"])

    thread = netfix.ClientThread("example.test", 3490)
    data = []
    thread.dataCallback = data.append
    thread.handle_request(v["sentence"])
    assert data == [[v["key"], v["value"], v["flags"]]]


class SentSocket:
    def __init__(self):
        self.sent = []

    def send(self, data):
        self.sent.append(data)


@pytest.mark.parametrize("v", CANONICAL, ids=ids(CANONICAL))
def test_client_writes_the_canonical_sentence(v):
    client = netfix.Client("example.test", 3490)
    client.cthread.connectedState(True)
    client.cthread.s = SentSocket()
    value = v["sentence"].split(";")[1]

    client.write(v["key"], value, v["flags"])

    assert client.cthread.s.sent == [(v["sentence"] + "\n").encode()]


# Framing.


def test_line_reader_joins_a_character_split_across_two_reads():
    """FIXGW-NET-009 | Line reader joins a character split across two reads."""
    reader = wire.LineReader()
    raw = "ACID;café;0000\n".encode()
    cut = raw.index(b"\xc3") + 1  # between the two bytes of the e-acute
    assert reader.feed(raw[:cut]) == []
    assert reader.feed(raw[cut:]) == ["ACID;café;0000"]


def test_line_reader_one_byte_at_a_time():
    """FIXGW-NET-009 | Line reader one byte at a time."""
    reader = wire.LineReader()
    raw = "TIMEZ;12:00 °Z\nBARO;29.92\n\nACID;N1".encode()
    out = []
    for i in range(len(raw)):
        out += reader.feed(raw[i : i + 1])
    assert out == ["TIMEZ;12:00 °Z", "BARO;29.92", ""]
    assert reader.feed(b"\n") == ["ACID;N1"]


def test_line_reader_drops_only_the_sentence_that_is_not_utf8():
    """FIXGW-NET-009 | Line reader drops only the sentence that is not utf8."""
    bad = []
    reader = wire.LineReader(bad.append)
    assert reader.feed(b"BARO;29.92\nACID;\xff\nENC1;3\n") == ["BARO;29.92", "ENC1;3"]
    assert bad == [b"ACID;\xff"]


def test_client_thread_split_character_arrives_once(monkeypatch):
    raw = "ACID;café;00000\n".encode()
    cut = raw.index(b"\xc3") + 1

    class Sock:
        reads = [raw[:cut], raw[cut:], b""]

        def setsockopt(self, *a):
            pass

        def settimeout(self, t):
            pass

        def connect(self, addr):
            pass

        def recv(self, size):
            return self.reads.pop(0)

        def close(self):
            pass

    class Done(Exception):
        pass

    def stop(_seconds):
        raise Done()

    thread = netfix.ClientThread("example.test", 3490)
    data = []
    thread.dataCallback = data.append
    monkeypatch.setattr(netfix.socket, "socket", lambda *_a: Sock())
    monkeypatch.setattr(netfix.time, "sleep", stop)

    with pytest.raises(Done):
        thread.run()

    assert data == [["ACID", "café", ""]]
