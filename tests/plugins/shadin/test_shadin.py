from types import SimpleNamespace

import fixgw.plugins.shadin as shadin


class FakeLog:
    def __init__(self):
        self.debugs = []
        self.errors = []

    def debug(self, message):
        self.debugs.append(message)

    def error(self, message):
        self.errors.append(message)


class FakeParent:
    def __init__(self):
        self.config = {"port": "/dev/null", "baud": 9600}
        self.log = FakeLog()
        self.keys = ["FUELF1", "FUELF2", "FUELQT"]
        self.writes = []

    def db_list(self):
        return self.keys

    def db_write(self, key, value):
        self.writes.append((key, value))


def shadin_for(parent):
    """The plugin, with its config, log and database calls from parent."""
    p = shadin.Plugin("shadin", parent.config, {})
    p.log = parent.log
    p.db_list = lambda: parent.db_list()
    p.db_write = lambda key, value: parent.db_write(key, value)
    return p


def test_parse_ignores_empty_incomplete_and_missing_start():
    parent = FakeParent()
    thread = shadin_for(parent)

    thread._parse(b"")
    thread._parse(b"ZO123")
    thread._parse(b"noise\n")

    assert parent.log.debugs == [
        "Incomplete message received",
        "Beginning of message was not found",
    ]
    assert parent.writes == []


def test_parse_writes_fuel_messages_and_handles_optional_second_engine():
    parent = FakeParent()
    thread = shadin_for(parent)

    thread._parse(b"noiseZO0131\r\n")
    thread._parse(b"ZM0123\r\n")
    thread._parse(b"ZR12.5\n")
    parent.keys.remove("FUELF2")
    thread._parse(b"ZM0099\n")

    assert parent.writes == [
        ("FUELF1", 13.1),
        ("FUELF2", 12.3),
        ("FUELQT", 12.5),
    ]


def test_fuel_flow_is_tenths_of_a_gallon_per_hour():
    # Shadin "Z" format: ZO and ZM are dddd, "Fuel Flow in tenths of
    # gallons/hour" (Garmin GNS 480 Installation Manual 560-0982-01 Rev L,
    # Table B-4, p. B-6).  9.9 gal/hr and 99.9 gal/hr, inside FUELF1's
    # 0-100 range; the old x10 read them 99 and 999 (clamped to 100).
    parent = FakeParent()
    thread = shadin_for(parent)

    thread._parse(b"ZO0099\r\n")
    thread._parse(b"ZM0999\r\n")

    assert parent.writes == [("FUELF1", 9.9), ("FUELF2", 99.9)]


def test_parse_logs_bad_numeric_data():
    parent = FakeParent()
    thread = shadin_for(parent)

    thread._parse(b"ZOabc\n")
    thread._parse(b"ZMabc\n")
    thread._parse(b"ZRabc\n")

    assert parent.log.errors == [
        "Bad data received: ZOabc\n",
        "Bad data received: ZMabc\n",
        "Bad data received: ZRabc\n",
    ]


def test_run_handles_open_and_read_errors(monkeypatch):
    parent = FakeParent()
    thread = shadin_for(parent)

    monkeypatch.setattr(
        shadin.serial,
        "Serial",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(shadin.serial.serialutil.SerialException()),
    )
    thread._work()
    assert parent.log.errors == ["Could not open port: /dev/null"]

    class FakeSerial:
        def __init__(self):
            self.calls = 0

        def read_until(self):
            self.calls += 1
            if self.calls == 1:
                return b"ZO0010\n"
            thread.stopping.set()
            raise shadin.serial.SerialException()

    parent = FakeParent()
    thread = shadin_for(parent)
    fake_serial = FakeSerial()
    monkeypatch.setattr(shadin.serial, "Serial", lambda *_args, **_kwargs: fake_serial)
    thread._work()

    assert ("FUELF1", 1.0) in parent.writes
    assert "Serial port error" in parent.log.errors
