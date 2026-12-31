import pytest

import fixgw.plugin as plugin_base
import fixgw.plugins.grand_rapids_eis as eis
from fixgw import airdata


class FakeSerial:
    def __init__(self, frames):
        self.frames = list(frames)
        self.closed = False

    def read_until(self, _terminator, size=0):
        return self.frames.pop(0)

    def close(self):
        self.closed = True


class FakeLog:
    pass


class FakeItem:
    """A database item whose set() is recorded as the write tuple it
    stands for, (value, annunciate, bad, fail); annunciate is left alone,
    so it is recorded False."""

    def __init__(self, parent, key):
        self.parent, self.key = parent, key

    def set(self, value, old=None, bad=None, fail=None):
        self.parent.db_write(self.key, (value, False, bool(bad), bool(fail)))


class FakeParent:
    def __init__(self, model):
        self.config = {"port": "/dev/eis", "model": model}
        self.log = FakeLog()
        self.writes = []

    def db_write(self, key, value):
        self.writes.append((key, value))

    def db_get_item(self, key):
        return FakeItem(self, key)

    def db_read(self, key):
        # BARO as the database reads it: the last value written, with its
        # flags when it was written as a tuple.
        for k, v in reversed(self.writes):
            if k == key:
                return as_read(v)
        raise KeyError(key)


def as_read(written):
    """A database read of a written value: a write tuple is (value,
    annunciate, bad, fail), a read is (value, annunciate, old, bad, fail,
    secfail)."""
    if isinstance(written, tuple):
        value, ann, bad, fail = written
        return (value, ann, False, bad, fail, False)
    return (written, False, False, False, False, False)


def put(frame, offset, value, size=2):
    frame[offset : offset + size] = int(value).to_bytes(size, "big")


def frame_2004(oat=90, baro=2992):
    frame = bytearray(48)
    put(frame, 0, 2500)
    put(frame, 2, 212)
    put(frame, 4, 230)
    put(frame, 6, 932)
    put(frame, 8, 950)
    put(frame, 12, 1234)
    put(frame, 14, 137)
    put(frame, 21, 194)
    put(frame, 23, 212)
    frame[20] = oat
    frame[25] = 55
    put(frame, 30, 123)
    put(frame, 32, 42)
    put(frame, 39, baro)
    return bytes(frame)


def frame_4000(oat=200, baro=3001):
    frame = bytearray(73)
    put(frame, 0, 2400)
    for offset in range(2, 14, 2):
        put(frame, offset, 212)
    for offset in range(14, 26, 2):
        put(frame, offset, 932)
    put(frame, 32, 4321)
    put(frame, 34, 128)
    frame[41] = oat
    put(frame, 42, 230)
    frame[44] = 66
    put(frame, 53, 194)
    put(frame, 55, 321)
    put(frame, 57, 24)
    put(frame, 64, baro)
    frame[69] = checksum_4000(frame)
    return bytes(frame)


def checksum_4000(frame):
    """The 4000/6000 checksum: the low byte of the sum of the 69 data bytes
    (the spare included), complemented."""
    return ~sum(frame[0:69]) & 0xFF


# EngineMonitor's 4000 test frame (eric-vickery/EngineMonitor
# EngineMonitor/EngineData.swift at 3449ec04), with its checksum 0x62 and
# the fe ff fe terminator the plugin reads up to.
ENGINEMONITOR_4000 = bytes.fromhex(
    "09d3017301900184018b004e004f053405ab0566055e004e005c0006000000000000"
    "008e007256ce007100c94a0009000c000f00f0003b010f000000181c000000000000"
    "6c62fefffe"
)


def test_main_thread_parses_2004_frames_and_bad_length(monkeypatch, capsys):
    """FIXGW-GRTEIS-001 | Main thread parses 2004 frames and bad length."""
    fake_serial = FakeSerial([b"bad", frame_2004()])
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: fake_serial)
    parent = FakeParent(2004)
    thread = eis.MainThread(parent)

    def stop_after_good_write(key, value):
        parent.writes.append((key, value))
        if key == "H2OT1":
            thread.getout = True

    parent.db_write = stop_after_good_write
    thread.run()
    thread.stop()

    output = capsys.readouterr().out
    assert "EIS model: 2004" in output
    assert "bad frame" in output
    assert ("TACH1", 2500) in parent.writes
    assert ("CHT11", 100) in parent.writes
    assert ("EGT12", 510) in parent.writes
    assert ("VOLT", 13.7) in parent.writes
    assert ("OAT", 32) in parent.writes
    assert fake_serial.closed is True


def test_main_thread_parses_4000_frames_negative_oat_and_unsupported_model(monkeypatch, capsys):
    fake_serial = FakeSerial([frame_4000()])
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: fake_serial)
    parent = FakeParent(4000)
    thread = eis.MainThread(parent)

    def stop_after_good_write(key, value):
        parent.writes.append((key, value))
        if key == "H2OT1":
            thread.getout = True

    parent.db_write = stop_after_good_write
    thread.run()

    assert ("TACH1", 2400) in parent.writes
    assert ("CHT16", 100) in parent.writes
    assert ("EGT16", 500) in parent.writes
    assert ("VOLT", 12.8) in parent.writes
    assert ("OAT", -48) in parent.writes
    alt = [v for k, v in parent.writes if k == "ALT"]
    assert alt == [(pytest.approx(4321), False, False, False)]

    eis.MainThread(FakeParent(1234))
    assert "Unsupported EIS model" in capsys.readouterr().out


def test_main_thread_2004_negative_oat_and_4000_bad_frame_normal_oat(monkeypatch, capsys):
    """FIXGW-GRTEIS-001 | Main thread 2004 negative oat and 4000 bad frame normal oat."""
    fake_serial = FakeSerial([frame_2004(oat=200)])
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: fake_serial)
    parent = FakeParent(2004)
    thread = eis.MainThread(parent)
    parent.db_write = lambda key, value: parent.writes.append((key, value)) or (
        setattr(thread, "getout", True) if key == "H2OT1" else None
    )
    thread.run()
    assert ("OAT", -48) in parent.writes

    fake_serial = FakeSerial([b"bad", frame_4000(oat=90)])
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: fake_serial)
    parent = FakeParent(6000)
    thread = eis.MainThread(parent)
    parent.db_write = lambda key, value: parent.writes.append((key, value)) or (
        setattr(thread, "getout", True) if key == "H2OT1" else None
    )
    thread.run()
    assert "bad frame" in capsys.readouterr().out
    assert ("OAT", 32) in parent.writes


def run_4000(monkeypatch, frames, model=4000):
    """Feed frames to a 4000/6000 thread; the writes, and what it printed."""
    frames = list(frames)
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: FakeSerial(frames))
    parent = FakeParent(model)
    thread = eis.MainThread(parent)

    def read_until(_terminator, size=0):
        frame = frames.pop(0)
        thread.getout = not frames
        return frame

    thread.ser.read_until = read_until
    thread.run()
    return parent.writes


@pytest.mark.parametrize("model", [4000, 6000])
def test_a_frame_with_a_wrong_checksum_writes_nothing(monkeypatch, capsys, model):
    # A corrupted byte (here CHT1, 212 F becoming 1236 F) must not reach the
    # bus: the 4000/6000 frame carries a checksum (GRT forum t=430).
    """FIXGW-GRTEIS-001 | A frame with a wrong checksum writes nothing."""
    bad = bytearray(frame_4000())
    bad[2] ^= 0x04
    writes = run_4000(monkeypatch, [bytes(bad)], model)

    assert writes == []
    assert "bad checksum" in capsys.readouterr().out


def test_a_frame_with_a_good_checksum_is_written(monkeypatch):
    """FIXGW-GRTEIS-001 | A frame with a good checksum is written."""
    writes = run_4000(monkeypatch, [frame_4000()])
    assert ("CHT11", 100) in writes


def test_the_checksum_rule_holds_on_a_published_frame(monkeypatch):
    # EngineMonitor's frame was written by a third party against a real EIS
    # 4000, so it checks the rule, not just this file's helper.
    """FIXGW-GRTEIS-001 | The checksum rule holds on a published frame."""
    assert len(ENGINEMONITOR_4000) == 73
    assert checksum_4000(ENGINEMONITOR_4000) == ENGINEMONITOR_4000[69] == 0x62
    writes = run_4000(monkeypatch, [ENGINEMONITOR_4000])
    assert ("TACH1", 0x09D3) in writes
    assert ("VOLT", 14.2) in writes


@pytest.mark.parametrize("model, frame", [(2004, frame_2004), (4000, frame_4000)])
def test_baro_field_is_hundredths_of_an_inhg(monkeypatch, model, frame):
    # BARO is in inHg; the EIS sends 29.92 as 2992 (EISBARO1).
    """FIXGW-GRTEIS-002 | Baro field is hundredths of an inhg."""
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: FakeSerial([frame(baro=2992)]))
    parent = FakeParent(model)
    thread = eis.MainThread(parent)

    def db_write(key, value):
        parent.writes.append((key, value))
        thread.getout = key == "H2OT1"

    parent.db_write = db_write
    thread.run()

    assert [value for key, value in parent.writes if key == "BARO"] == [29.92]


@pytest.mark.parametrize("model, frame", [(2004, frame_2004), (4000, frame_4000)])
def test_baro_set_on_the_panel_holds_until_the_eis_knob_moves(monkeypatch, model, frame):
    # The plugin sends nothing to the EIS: a panel setting must outlast an
    # unchanged EIS frame, and the EIS's knob still wins when it moves
    # (roadmap 9.1(b), ARCHG3c).
    """FIXGW-GRTEIS-002 | Baro set on the panel holds until the eis knob moves."""
    frames = [frame(baro=2992), frame(baro=2992), frame(baro=2995)]
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: FakeSerial(frames))
    parent = FakeParent(model)
    thread = eis.MainThread(parent)
    db, seen = {}, []

    def db_write(key, value):
        db[key] = value
        if key == "H2OT1":
            seen.append(db["BARO"])
            if len(seen) == 1:
                db["BARO"] = 30.10  # the pilot sets the panel's altimeter
            thread.getout = len(seen) == 3

    parent.db_write = db_write
    thread.run()

    assert seen == [29.92, 30.10, 29.95]


def test_plugin_lifecycle_status_and_failure(monkeypatch):
    class DummyThread:
        def __init__(self, _parent):
            self.started = False
            self.stopped = False
            self.alive = False

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

        def is_alive(self):
            return self.alive

        def join(self, timeout):
            self.joined = timeout

    monkeypatch.setattr(eis, "MainThread", DummyThread)
    plugin = eis.Plugin("eis", {"port": "/dev/eis", "model": 2004}, {})

    plugin.run()
    plugin.stop()

    assert plugin.thread.started is True
    assert plugin.thread.stopped is True
    assert plugin.get_status() == eis.OrderedDict()

    failing = eis.Plugin("eis", {"port": "/dev/eis", "model": 2004}, {})
    failing.thread.alive = True
    with pytest.raises(plugin_base.PluginFail):
        failing.stop()


def run_frames(monkeypatch, model, frames, on_frame):
    """Run the thread over frames; on_frame(db, n) runs after frame n's
    last write, with db the keys as written (BARO and ALT as tuples)."""
    monkeypatch.setattr(eis.serial, "Serial", lambda *_args, **_kwargs: FakeSerial(frames))
    parent = FakeParent(model)
    thread = eis.MainThread(parent)
    db, count = {}, [0]

    def db_write(key, value):
        parent.writes.append((key, value))
        db[key] = value
        if key == "H2OT1":
            count[0] += 1
            on_frame(db, count[0])
            thread.getout = count[0] == len(frames)

    def db_read(key):
        if key not in db:
            raise KeyError(key)
        return as_read(db[key])

    parent.db_write = db_write
    parent.db_read = db_read
    thread.run()
    return parent.writes


ALTITUDE_OFFSET = {2004: 12, 4000: 32}


@pytest.mark.parametrize("model, frame", [(2004, frame_2004), (4000, frame_4000)])
def test_alt_follows_baro(monkeypatch, model, frame):
    # The EIS reads its altitude at its own setting, sent in the same frame.
    # ALT is what the tape shows: while BARO is the EIS's setting it is the
    # EIS's reading; once the pilot sets the panel, ALT follows the panel
    # (ALTDATUM1, fix-gateway#875).
    """FIXGW-GRTEIS-003 | Alt follows baro."""

    def at(alt, baro):
        f = bytearray(frame(baro=baro))
        put(f, ALTITUDE_OFFSET[model], alt)
        if model == 4000:
            f[69] = checksum_4000(f)
        return bytes(f)

    seen = []

    def on_frame(db, n):
        seen.append(db["ALT"])
        if n == 1:
            db["BARO"] = 29.42  # the pilot sets the panel's altimeter

    run_frames(monkeypatch, model, [at(4500, 3012), at(4500, 3012), at(4500, 3012)], on_frame)

    assert seen[0] == (pytest.approx(4500), False, False, False)
    # 30.12 on the EIS, 29.42 on the panel: about 650 ft lower.
    expected = 4500 + airdata.baro_offset_ft(30.12) - airdata.baro_offset_ft(29.42)
    assert seen[1] == seen[2] == (pytest.approx(expected), False, False, False)
    assert 600 < 4500 - expected < 700


@pytest.mark.parametrize("model, frame", [(2004, frame_2004), (4000, frame_4000)])
def test_an_eis_with_no_setting_flags_alt_bad(monkeypatch, model, frame):
    # A baro field outside 25 to 33 inHg leaves the EIS's datum unknown: ALT
    # is written uncorrected and bad, and the next good frame clears it.
    """FIXGW-GRTEIS-003 | An eis with no setting flags alt bad."""
    seen = []
    run_frames(monkeypatch, model, [frame(baro=0), frame(baro=2992)],
               lambda db, n: seen.append(db["ALT"]))
    alt = 4321 if model == 4000 else 1234
    assert seen[0] == (alt, False, True, False)
    assert seen[1] == (pytest.approx(alt), False, False, False)


@pytest.mark.parametrize("model, frame", [(2004, frame_2004), (4000, frame_4000)])
def test_unusable_baro_flags_alt_bad(monkeypatch, model, frame):
    """FIXGW-GRTEIS-003 | Unusable baro flags alt bad."""
    seen = []

    def on_frame(db, n):
        seen.append(db["ALT"][2])
        if n == 5:
            return
        db["BARO"] = [
            (29.92, False, True, False),
            (29.92, False, False, True),
            (24.0, False, False, False),
            (29.92, False, False, False),
        ][n - 1]

    run_frames(monkeypatch, model, [frame(baro=2992)] * 5, on_frame)
    assert seen == [False, True, True, True, False]
