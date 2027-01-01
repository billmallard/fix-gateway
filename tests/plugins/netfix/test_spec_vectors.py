# The Net-FIX server against the spec vectors in
# tests/fixtures/netfix_spec_vectors.yaml, over a real socket (NFX2,
# AER-6932). The codec and the fixgw.netfix client run the same table in
# tests/test_netfix_wire.py.
#
# Each test serves on a free port rather than the suite's fixed 34901, which
# other suites on a shared host also bind.
import os
import socket
import time

import pytest
import yaml

import fixgw.plugins.netfix
from fixgw import cfg
from tests.waiting import wait_until

VECTORS_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "fixtures", "netfix_spec_vectors.yaml"
)
with open(VECTORS_FILE) as f:
    VECTORS = yaml.safe_load(f)

FLAG_NAMES = {"a": "annunciate", "o": "old", "b": "bad", "f": "fail", "s": "secfail"}


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_server(config):
    conf, meta = cfg.from_yaml(config, metadata=True)
    pl = fixgw.plugins.netfix.Plugin("netfix", conf, meta)
    pl.start()
    return pl


def connect(port):
    def _connect():
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=1.0)
        except OSError:
            return None

    sock = wait_until(_connect, message="netfix server listening on port {}".format(port))
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def read_line(sock):
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = sock.recv(1)
        if not chunk:
            raise ConnectionError("server closed the connection")
        buf += chunk
    return buf.decode("utf-8")


@pytest.fixture
def server(database):
    port = free_port()
    pl = start_server("type: server\nhost: 127.0.0.1\nport: {}\n".format(port))
    sock = connect(port)
    yield sock, database
    sock.close()
    pl.stop()


def sync(sock):
    """Wait until the server has handled everything sent before this."""
    sock.sendall(b"@rACID\n")
    while not read_line(sock).startswith("@rACID"):
        pass


def set_item(database, key, value, flags):
    database.write(key, value)  # the text, as a client would send it
    item = database.get_raw_item(key)
    for letter, name in FLAG_NAMES.items():
        setattr(item, name, letter in flags)


def test_server_sends_the_spec_sentences(server):
    """FIXGW-NET-002 | Server sends the spec sentences."""
    sock, database = server
    for v in VECTORS["server_to_client"]:
        set_item(database, v["key"], v["value"], v["flags"])
        sock.sendall("@r{}\n".format(v["key"]).encode())
        assert read_line(sock) == "@r" + v["sentence"] + "\n", v["sentence"]


def test_server_subscription_sends_the_spec_sentences(server):
    """FIXGW-NET-001 | Server subscription sends the spec sentences."""
    sock, database = server
    for v in VECTORS["server_to_client"]:
        sock.sendall("@s{}\n".format(v["key"]).encode())
        read_line(sock)
        set_item(database, v["key"], v["value"], v["flags"])
        sock.sendall("@u{}\n".format(v["key"]).encode())
        lines = []
        while True:
            line = read_line(sock)
            if line.startswith("@u"):
                break
            lines.append(line)
        assert lines and lines[-1] == v["sentence"] + "\n", (v["sentence"], lines)


OTHER = {"BARO": 1.0, "ENC1": 1, "ACID": "X"}


def test_server_reads_the_spec_sentences(server):
    """FIXGW-NET-003 | Server reads the spec sentences."""
    sock, database = server
    for v in VECTORS["client_to_server"]:
        # Another value, and every flag set, first: the sentence writes its
        # value, and clears each flag it does not carry.
        other = (not v["value"]) if v["key"] == "BTN1" else OTHER[v["key"]]
        set_item(database, v["key"], other, "abfs")
        sock.sendall((v["sentence"] + "\n").encode())
        sync(sock)
        item = database.get_raw_item(v["key"])
        assert database.read(v["key"])[0] == v["value"], v["sentence"]
        assert "".join(c for c in "abfs" if getattr(item, FLAG_NAMES[c])) == v["flags"], v["sentence"]


def test_server_ignores_the_spec_ignored_sentences(server):
    """FIXGW-NET-004 | Server ignores the spec ignored sentences."""
    sock, database = server
    for sentence in VECTORS["ignored"]:
        database.write("BARO", 30.12)
        sock.sendall((sentence + "\n").encode())
        sync(sock)
        assert database.read("BARO")[0] == 30.12, sentence


# audit 7.2 CS3: the server decoded each recv() on its own. A character split
# across two reads failed to decode, and the server handled the previous
# read's sentences again: a stale BARO from this client overwrote a newer one
# from another writer, and the string itself was lost.
def test_split_character_writes_the_string_once_and_replays_nothing(server):
    """FIXGW-NET-009 | Split character writes the string once and replays nothing."""
    sock, database = server
    # No sync here: the read before the split one has to be this sentence.
    sock.sendall(b"BARO;29.00\n")
    wait_until(lambda: database.read("BARO")[0] == 29.00)
    database.write("BARO", 30.12)  # another writer

    writes = []
    database.callback_add("netfix-test", "ACID", lambda k, v, u: writes.append(v[0]), None)
    raw = "ACID;café;0000\n".encode()
    cut = raw.index(b"\xc3") + 1
    sock.sendall(raw[:cut])
    # Behaviour under test: the split must reach the server in two recv()s.
    # Nothing observable says the first recv() has returned, so give it time.
    time.sleep(0.2)  # its own recv()
    sock.sendall(raw[cut:])
    sync(sock)

    assert database.read("BARO")[0] == 30.12
    assert database.read("ACID")[0] == "café"
    assert writes == ["café"]


# audit BC4: the port was read only when `host` was set.
def test_empty_host_listens_on_the_configured_port(database):
    port = free_port()
    pl = start_server('type: server\nhost: ""\nport: {}\n'.format(port))
    try:
        sock = connect(port)
        sock.sendall(b"@rACID\n")
        assert read_line(sock).startswith("@rACID;")
        sock.close()
    finally:
        pl.stop()
