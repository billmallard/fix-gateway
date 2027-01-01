"""Callback isolation on the bus core (BRF34, fix-gateway#451).

A raising callback is logged and the rest still run, for a value write and
for an aux write, and nothing raises into the writer.  callback_add and
callback_del change an item's list under its lock, and the callbacks are
called from a copy, so a Net-FIX client disconnecting on another thread --
callback_del("*", ...) -- cannot shift the list under a send_callbacks loop
and skip a callback.
"""

import threading
import time



def _raiser(*_args):
    raise RuntimeError("boom")


def test_raising_aux_callback_does_not_stop_the_next_or_raise_into_the_writer(database):
    """FIXGW-DB-013 | Raising aux callback does not stop the next or raise into the writer."""
    item = database.db_item("TEST", "float")
    item.init_aux(["Min"])
    item.min = 0
    item.max = 10
    got = []
    item.callbacks.append(("bad", _raiser, None))
    item.callbacks.append(("good", lambda *a: got.append(a), "udata"))

    item.set_aux_value("Min", 3)  # must not raise

    assert got == [("TEST.Min", 3.0, "udata")]


def test_aux_callback_gets_a_none_aux_value_not_the_item_value(database):
    item = database.db_item("TEST", "float")
    item.init_aux(["Min"])
    item.min = 0
    item.max = 10
    got = []
    item.callbacks.append(("good", lambda *a: got.append(a), None))

    item.set_aux_value("Min", "None")

    assert got == [("TEST.Min", None, None)]


def test_raising_value_callback_does_not_stop_the_next(database):
    """FIXGW-DB-013 | Raising value callback does not stop the next."""
    item = database.db_item("TEST", "float")
    item.min = 0
    item.max = 10
    got = []
    item.callbacks.append(("bad", _raiser, None))
    item.callbacks.append(("good", lambda k, v, u: got.append((k, v[0])), None))

    item.value = 4

    assert got == [("TEST", 4.0)]


def test_callback_error_log_names_udata_and_function_correctly(database, caplog):
    """FIXGW-DB-013 | Callback error log names udata and function correctly."""
    item = database.db_item("TEST", "float")
    item.callbacks.append(("bad", _raiser, "the-udata"))

    with caplog.at_level("ERROR", logger="database"):
        item.send_callbacks()

    msg = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(msg) == 1
    assert "udata: the-udata" in msg[0]
    assert "function: <function _raiser" in msg[0]
    assert "exception: boom" in msg[0]


def test_disconnect_during_send_callbacks_skips_no_callback(database):
    """FIXGW-DB-013 | A Net-FIX client disconnects while another thread is mid-loop.

    The subscriber's handler sits first in the list.  While callback A runs,
    a second thread removes the handler from every key, as netfix does on a
    disconnect.  Iterating the live list, the removal shifts B into the slot
    the loop has already passed, and B is never called.
    """
    item = database.get_raw_item("PITCH")
    item.tol = 0  # no expiry firing the callbacks from the update thread
    calls = []

    def handler(key, value, udata):
        calls.append("handler")

    def a(key, value, udata):
        calls.append("A")
        t = threading.Thread(
            target=database.callback_del, args=("netfix", "*", handler, None)
        )
        t.start()
        t.join(5)
        assert not t.is_alive(), "callback_del deadlocked against the loop"

    def b(key, value, udata):
        calls.append("B")

    database.callback_add("netfix", "PITCH", handler, None)
    database.callback_add("a", "PITCH", a, None)
    database.callback_add("b", "PITCH", b, None)

    item.send_callbacks()

    assert calls == ["handler", "A", "B"]
    assert [c[0] for c in item.callbacks] == ["a", "b"]


def test_disconnect_churn_never_skips_a_callback(database):
    """FIXGW-DB-013 | Stress: clients disconnect, one after another, while the writer fires.

    Many subscribers' handlers sit ahead of two standing callbacks on PITCH.
    One thread disconnects them one by one -- callback_del("*", ...), as
    netfix does -- while this thread fires PITCH's callbacks.  A yields the
    GIL, as a callback doing I/O does, so disconnects land mid-loop.  Every
    pass must reach both standing callbacks.

    The overlap is gated, not left to the scheduler: the disconnecting
    thread starts only when the first pass reaches A, and A holds that pass
    until the first handler ahead of it is gone.  So the first pass always
    has a disconnect land mid-loop, and the loop always runs (AER-7774: on a
    fast runner the thread finished before the first pass, passes == 0).
    """
    item = database.get_raw_item("PITCH")
    item.tol = 0  # no expiry firing the callbacks from the update thread
    counts = {"A": 0, "B": 0}
    in_pass = threading.Event()
    first_gone = threading.Event()

    def subscriber():
        return lambda key, value, udata: None

    handlers = [subscriber() for _ in range(300)]
    for h in handlers:
        database.callback_add("netfix", "PITCH", h, None)

    def a(key, value, udata):
        counts["A"] += 1
        if not in_pass.is_set():
            in_pass.set()
            assert first_gone.wait(10)
        time.sleep(0)

    def b(key, value, udata):
        counts["B"] += 1

    database.callback_add("a", "PITCH", a, None)
    database.callback_add("b", "PITCH", b, None)

    def disconnect_all():
        assert in_pass.wait(10)
        for h in handlers:
            database.callback_del("netfix", "*", h, None)
            first_gone.set()

    t = threading.Thread(target=disconnect_all, daemon=True)
    t.start()
    passes = 0
    while True:
        item.send_callbacks()
        passes += 1
        if not t.is_alive():
            break
    t.join()

    assert [c[0] for c in item.callbacks] == ["a", "b"]
    assert passes > 0
    assert counts == {"A": passes, "B": passes}
