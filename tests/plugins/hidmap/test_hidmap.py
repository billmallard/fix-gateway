"""hidmap plugin tests: profile decoding and checks, the hidraw transport,
and the reconnect loop. No real HID device is used; the bench evidence uses
a Linux uhid virtual device (tools/hidmap_virtual_panel.py)."""

import importlib.util
import io
import os
import struct
import threading
import time

import pytest
import yaml

import fixgw.cfg as cfg
import fixgw.plugins.hidmap as hidmap
from fixgw.plugins.hidmap import dump
from fixgw.plugins.hidmap import profile as hp
from tests.waiting import wait_until

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SHIPPED = os.path.join(ROOT, "src", "fixgw", "config", "hidmap", "virtual_panel.yaml")

PANEL = """\
device:
  vendor_id: 0x1209
  product_id: 0x0001
reports:
  - size: 2
    entries:
      - encoder: ENC3
        byte: 0
      - button: BTN3
        byte: 1
        bit: 0
        long_press_key: BTN5
        long_press_time: 1.0
      - button: BTN4
        byte: 1
        bit: 1
      - selector: ANLG1
        byte: 1
        bit: 2
        bits: 3
        positions: {1: 0.0, 2: 0.5, 4: 1.0}
"""


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def decoder(text=PANEL):
    writes = []
    clock = Clock()
    d = hp.Decoder(hp.parse(text, "panel.yaml"), lambda k, v: writes.append((k, v)), clock)
    return d, writes, clock


def rep(dial=0, buttons=0, position=1):
    return struct.pack("<bB", dial, buttons | (1 << (position - 1)) << 2)


# --- decoding -----------------------------------------------------------


def test_encoder_writes_signed_steps_and_nothing_at_rest():
    d, writes, _ = decoder()
    d.feed(rep(position=1))
    writes.clear()
    for dial in (1, 0, 3, 0, -1, -128, 0):
        d.feed(rep(dial))
    assert writes == [("ENC3", 1), ("ENC3", 3), ("ENC3", -1), ("ENC3", -128)]


def test_encoder_scale_and_direction():
    text = PANEL.replace("      - encoder: ENC3\n        byte: 0\n",
                         "      - encoder: ENC3\n        byte: 0\n        scale: 10\n        direction: -1\n")
    d, writes, _ = decoder(text)
    d.feed(rep(2))
    assert ("ENC3", -20) in writes


def test_buttons_write_on_change_only():
    d, writes, _ = decoder()
    d.feed(rep())
    writes.clear()
    d.feed(rep(buttons=0b01))
    d.feed(rep(buttons=0b01))
    d.feed(rep(buttons=0b11))
    d.feed(rep(buttons=0b10))
    d.feed(rep(buttons=0b00))
    assert writes == [("BTN3", True), ("BTN4", True), ("BTN3", False), ("BTN4", False)]


def test_a_button_held_at_connect_writes_true():
    d, writes, _ = decoder()
    d.feed(rep(buttons=0b10))
    assert ("BTN4", True) in writes and ("BTN3", True) not in writes


def test_long_press_is_timed_press_to_release():
    d, writes, clock = decoder()
    d.feed(rep())
    writes.clear()
    d.feed(rep(buttons=1))
    clock.t += 0.4
    d.feed(rep())
    assert writes == [("BTN3", True), ("BTN3", False)]
    writes.clear()
    d.feed(rep(buttons=1))
    clock.t += 1.2
    d.feed(rep())
    assert writes == [("BTN3", True), ("BTN3", False), ("BTN5", True), ("BTN5", False)]


def test_selector_publishes_its_position_and_holds_between_detents():
    d, writes, _ = decoder()
    d.feed(rep(position=2))
    assert writes == [("ANLG1", 0.5)]
    writes.clear()
    d.feed(rep(position=2))
    # Between detents no position bit is set: field value 0, no write.
    d.feed(struct.pack("<bB", 0, 0))
    d.feed(rep(position=3))
    assert writes == [("ANLG1", 1.0)]


def test_fields_across_bytes_and_numbered_reports():
    text = """\
device: {vendor_id: 1, product_id: 2}
reports:
  - id: 3
    size: 3
    entries:
      - encoder: ENC1
        byte: 0
        bit: 4
        bits: 12
  - id: 4
    size: 1
    entries:
      - button: BTN1
        byte: 0
        bit: 7
"""
    d, writes, _ = decoder(text)
    # ENC1 is bits 4-15: 0xfff is -1 in 12 bits
    assert d.feed(bytes([3, 0xF0, 0xFF, 0x00]))
    assert d.feed(bytes([4, 0x80]))
    assert writes == [("ENC1", -1), ("BTN1", True)]


# --- malformed reports ----------------------------------------------------


def test_short_long_and_unknown_reports_are_dropped_and_counted():
    d, writes, _ = decoder()
    assert not d.feed(b"\x01")
    assert not d.feed(b"\x01\x00\x00")
    assert not d.feed(b"")
    assert d.dropped == 3 and d.reports == 0
    assert d.last_drop == "report 0 is 0 bytes, the profile says 2"
    assert writes == []
    numbered = """\
device: {vendor_id: 1, product_id: 2}
reports:
  - {id: 1, size: 1, entries: [{button: BTN1, byte: 0}]}
"""
    d, writes, _ = decoder(numbered)
    assert not d.feed(bytes([2, 1]))
    assert "report id 2 is not in the profile" == d.last_drop
    assert not d.feed(b"")
    assert d.feed(bytes([1, 1]))
    assert d.dropped == 2 and writes == [("BTN1", True)]


# --- unplug ---------------------------------------------------------------


def test_disconnect_releases_held_buttons_without_a_long_press():
    d, writes, clock = decoder()
    d.feed(rep(buttons=0b11, position=2))
    clock.t += 5.0
    writes.clear()
    d.disconnected()
    assert sorted(writes) == [("BTN3", False), ("BTN4", False)]
    # The next session starts fresh: the selector publishes again.
    writes.clear()
    d.feed(rep(position=2))
    assert writes == [("ANLG1", 0.5)]


# --- profile errors -------------------------------------------------------


def error(text):
    with pytest.raises(hp.ProfileError) as e:
        hp.parse(text, "panel.yaml")
    return str(e.value)


def test_a_field_outside_the_report_names_its_line():
    msg = error(PANEL.replace("        bit: 2\n        bits: 3\n", "        bit: 6\n        bits: 3\n"))
    assert msg.startswith("panel.yaml line 17:")
    assert "runs past the end of the 2-byte report" in msg
    assert "panel.yaml line 7:" in error(PANEL.replace("byte: 0\n", "byte: 2\n", 1))


def test_two_entries_writing_one_key_name_both_lines():
    msg = error(PANEL.replace("button: BTN4", "button: BTN3"))
    assert msg == (
        "panel.yaml line 14: BTN3 is already written by the entry on line 9; "
        "one key, one writer"
    )
    # A long-press key counts as a write too.
    assert "BTN5 is already written" in error(PANEL.replace("button: BTN4", "button: BTN5"))


def test_other_profile_mistakes_are_named():
    assert "device product_id is missing" in error(PANEL.replace("  product_id: 0x0001\n", ""))
    assert "line 9: button does not take scale" in error(
        PANEL.replace("        bit: 0\n        long", "        scale: 2\n        bit: 0\n        long")
    )
    assert "a button is one bit" in error(PANEL.replace("        bit: 1\n", "        bit: 1\n        bits: 2\n"))
    assert "position 8 cannot occur in a 3-bit field" in error(PANEL.replace("4: 1.0", "8: 1.0"))
    assert "exactly one of encoder, button or selector" in error(
        PANEL.replace("      - button: BTN4\n", "      - button: BTN4\n        encoder: ENC1\n")
    )
    assert "'byte' appears twice" in error(PANEL.replace("byte: 0\n", "byte: 0\n        byte: 1\n", 1))
    two = PANEL.replace("  - size: 2\n", "  - id: 1\n    size: 2\n") + (
        "  - id: 0\n    size: 1\n    entries: [{button: BTN1, byte: 0}]\n"
    )
    assert "report id 0 cannot sit beside numbered reports" in error(two)


def test_an_unknown_fix_key_names_its_line(database, tmp_path):
    path = tmp_path / "panel.yaml"
    path.write_text(PANEL.replace("button: BTN4", "button: NOSUCHKEY"))
    with pytest.raises(hp.ProfileError) as e:
        make_plugin_raw(path)
    assert str(e.value) == "{0} line 14: NOSUCHKEY is not a FIX key in this database".format(path)


def test_the_shipped_profile_loads_against_the_shipped_database(database):
    prof = hp.load(SHIPPED)
    prof.check_keys(lambda k: _exists(database, k))
    assert prof.keys() == ["ENC3", "BTN3", "BTN4", "ANLG1"]


def _exists(database, key):
    try:
        database.get_raw_item(key)
    except KeyError:
        return False
    return True


def test_the_virtual_panel_tool_matches_the_shipped_profile():
    spec = importlib.util.spec_from_file_location(
        "hidmap_virtual_panel", os.path.join(ROOT, "tools", "hidmap_virtual_panel.py")
    )
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    sent = []

    class Fake(tool.Panel):
        def __init__(self):
            self.buttons, self.position, self.live = 0, 1, True

        def send(self, data):
            assert len(data) == tool.EVENT_SIZE
            kind, size = struct.unpack_from("<IH", data)
            assert kind == tool.UHID_INPUT2
            sent.append(data[6 : 6 + size])

    prof = hp.load(SHIPPED)
    assert (prof.vendor_id, prof.product_id) == (tool.VENDOR, tool.PRODUCT)
    writes = []
    d = hp.Decoder(prof, lambda k, v: writes.append((k, v)))
    panel = Fake()
    panel.report(0)
    panel.turn(-1)
    panel.button(1, True)
    panel.button(2, True)
    panel.select(3)
    panel.button(1, False)
    for r in sent:
        assert d.feed(r)
    assert writes == [
        ("ANLG1", 0.0), ("ENC3", -1), ("BTN3", True), ("BTN4", True), ("ANLG1", 1.0), ("BTN3", False),
    ]
    assert len(tool.create_event()) == tool.EVENT_SIZE


# --- device discovery and the hidraw transport ----------------------------


def fake_sysfs(tmp_path, devices):
    """devices: (node name, HID_ID, serial, phys)."""
    sysfs = tmp_path / "sys"
    dev = tmp_path / "dev"
    dev.mkdir()
    for node, hid_id, serial, phys in devices:
        d = sysfs / node / "device"
        d.mkdir(parents=True)
        (d / "uevent").write_text(
            "DRIVER=hid-generic\nHID_ID={0}\nHID_NAME=Test\nHID_PHYS={1}\nHID_UNIQ={2}\n".format(hid_id, phys, serial)
        )
    return str(sysfs), str(dev)


def test_only_the_profiled_device_matches(tmp_path):
    sysfs, dev = fake_sysfs(tmp_path, [
        ("hidraw0", "0003:0000046D:0000C52B", "", "usb-1/input0"),   # a keyboard
        ("hidraw1", "0003:00001209:00000001", "AA", "usb-2/input0"),
        ("hidraw2", "0003:00001209:00000001", "BB", "usb-3/input1"),
    ])
    prof = hp.parse(PANEL)
    assert [d["path"] for d in hidmap.matching(prof, sysfs, dev)] == [dev + "/hidraw1", dev + "/hidraw2"]
    prof.serial = "BB"
    assert [d["path"] for d in hidmap.matching(prof, sysfs, dev)] == [dev + "/hidraw2"]
    prof.serial, prof.interface = None, 0
    assert [d["path"] for d in hidmap.matching(prof, sysfs, dev)] == [dev + "/hidraw1"]
    prof.interface = 3
    assert hidmap.open_device(prof, sysfs, dev) is None


def test_transport_reads_reports_and_reports_the_unplug(tmp_path):
    fifo = str(tmp_path / "hidraw9")
    os.mkfifo(fifo)
    t = hidmap.HidrawTransport(fifo)
    writer = os.open(fifo, os.O_WRONLY)
    try:
        assert t.read(0.05) is None
        os.write(writer, b"\x01\x02")
        assert t.read(1.0) == b"\x01\x02"
    finally:
        os.close(writer)
    with pytest.raises(hidmap.TransportError, match="unplugged"):
        t.read(1.0)
    t.close()


def test_a_root_only_node_names_the_udev_rule(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root can open a mode-000 file")
    node = tmp_path / "hidraw7"
    node.write_bytes(b"")
    node.chmod(0)
    with pytest.raises(hidmap.TransportError, match="70-hidmap.rules.example"):
        hidmap.HidrawTransport(str(node))


# --- the plugin: session, unplug and replug -------------------------------


class FakeDevice:
    """Hands out queued reports; raises TransportError (an unplug) when the
    queue holds UNPLUG."""

    UNPLUG = object()

    def __init__(self, reports, path="/dev/hidraw5"):
        self.queue = list(reports)
        self.path = path
        self.closed = False
        self.lock = threading.Lock()

    def read(self, timeout):
        with self.lock:
            item = self.queue.pop(0) if self.queue else None
        if item is self.UNPLUG:
            raise hidmap.TransportError(self.path + ": [Errno 19] No such device (it may have been unplugged)")
        if item is None:
            time.sleep(timeout)
        return item

    def close(self):
        self.closed = True


class Opener:
    def __init__(self, devices):
        self.devices = list(devices)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        dev = self.devices.pop(0) if self.devices else None
        return None if dev is None else (dev, [{"path": dev.path}])


def make_plugin_raw(path, extra=""):
    settings = {"load": True, "module": "fixgw.plugins.hidmap", "profile": str(path),
                "reconnect_interval": 0.05, "read_timeout": 0.01}
    settings.update(yaml.safe_load(extra) or {})
    return hidmap.Plugin("hidmap", cfg.from_yaml(yaml.safe_dump(settings)), None)


@pytest.fixture
def make_plugin(database, tmp_path):
    plugins = []
    path = tmp_path / "panel.yaml"
    path.write_text(PANEL)

    def make(opener, extra=""):
        pl = make_plugin_raw(path, extra)
        pl.opener = opener
        writes = []
        for key in ("ENC3", "BTN3", "BTN4", "BTN5", "ANLG1"):
            database.callback_add("test", key, lambda k, v, u: writes.append((k, v[0])), None)
        plugins.append(pl)
        return pl, writes

    yield make
    for pl in plugins:
        pl.stop()


def test_reports_drive_the_fix_database(make_plugin, database):
    dev = FakeDevice([rep(position=2)] + [rep(d, b, 2) for d, b in ((1, 0), (0, 0), (1, 0), (0, 1), (0, 0))] + [b"\x00"])
    pl, writes = make_plugin(Opener([dev]))
    pl.start()
    wait_until(lambda: pl.get_status()["Dropped reports"] == 1)
    status = pl.get_status()
    assert status["Connected"] and status["Device"] == "/dev/hidraw5"
    assert status["Reports"] == 6
    assert "1 bytes, the profile says 2" in status["Last drop"]
    assert writes.count(("ENC3", 1)) == 2
    assert database.read("ANLG1")[0] == 0.5
    assert database.read("BTN3")[0] is False
    assert "hidmap" in database.get_raw_item("ENC3").writers


def test_unplug_with_a_button_held_releases_it_and_replug_recovers(make_plugin, database):
    first = FakeDevice([rep(buttons=0b10), FakeDevice.UNPLUG])
    second = FakeDevice([rep(position=3), rep(-1, 0, 3)])
    opener = Opener([None, first, None, None, second])
    pl, writes = make_plugin(opener)
    pl.start()
    wait_until(lambda: pl.get_status()["Connections"] == 2 and pl.get_status()["Reports"] == 3)
    assert first.closed
    assert "unplugged" in pl.get_status()["Last error"]
    assert writes[:3] == [("BTN4", True), ("ANLG1", 0.0), ("BTN4", False)]
    assert database.read("BTN4")[0] is False
    assert ("ENC3", -1) in writes and database.read("ANLG1")[0] == 1.0


def test_a_permission_error_is_reported_and_retried(make_plugin):
    calls = []

    def opener():
        calls.append(1)
        if len(calls) < 3:
            raise hidmap.TransportError("permission denied opening /dev/hidraw5")
        return FakeDevice([]), [{"path": "/dev/hidraw5"}]

    pl, _ = make_plugin(opener)
    pl.start()
    wait_until(lambda: pl.get_status()["Connected"])
    assert "permission denied" in pl.get_status()["Last error"]


def test_stop_is_prompt_and_releases_a_held_button(make_plugin, database):
    dev = FakeDevice([rep(buttons=1)])
    pl, writes = make_plugin(Opener([dev]), "reconnect_interval: 30\n")
    pl.start()
    wait_until(lambda: ("BTN3", True) in writes)
    t0 = time.time()
    pl.stop()
    assert time.time() - t0 < 1.0
    assert not pl.thread.is_alive()
    assert dev.closed and database.read("BTN3")[0] is False


def test_a_plugin_without_a_profile_is_a_clear_error(database):
    with pytest.raises(ValueError, match="profile"):
        hidmap.Plugin("hidmap", cfg.from_yaml("load: true\n"), None)


# --- fixgw-hidmap -----------------------------------------------------------


def test_dump_shows_the_bits_that_changed():
    previous = {}
    assert dump.describe(b"\x00\x04", False, previous).endswith("first report")
    line = dump.describe(b"\x01\x05", False, previous)
    assert line == "2 bytes: 01 05  | byte 0 bit 0 0->1; byte 1 bit 0 0->1"
    assert dump.describe(bytes([2, 9]), True, {}).startswith("id 2 1 bytes: 09")


def test_list_prints_every_hidraw_device(tmp_path):
    sysfs, _ = fake_sysfs(tmp_path, [("hidraw1", "0003:00001209:00000001", "AA", "usb-2/input0")])
    out = io.StringIO()
    assert dump.main(["list"], out=out, sysfs=sysfs) == 0
    assert out.getvalue() == "/dev/hidraw1  1209:0001  interface 0  serial 'AA'  Test\n"
