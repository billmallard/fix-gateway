# FUELC3 (AER-8045): the shared state-file helper, src/fixgw/statefile.py.
import json
import os
import threading

import pytest

from fixgw import statefile


def test_a_write_reads_back(tmp_path):
    path = str(tmp_path / "state.json")
    statefile.write(path, {"used": 1.5, "load": None})
    assert statefile.read(path) == {"used": 1.5, "load": None}
    assert os.listdir(tmp_path) == ["state.json"]


def test_no_file_reads_as_none(tmp_path):
    assert statefile.read(str(tmp_path / "missing.json")) is None


def test_a_file_that_is_not_json_raises(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{half")
    with pytest.raises(ValueError):
        statefile.read(str(path))


def test_a_failed_write_leaves_the_old_file_and_no_temporary(tmp_path):
    path = str(tmp_path / "state.json")
    statefile.write(path, {"n": 1})
    with pytest.raises(TypeError):
        statefile.write(path, {"n": object()})
    assert statefile.read(path) == {"n": 1}
    assert os.listdir(tmp_path) == ["state.json"]


def test_a_replace_that_fails_leaves_the_old_file(tmp_path, monkeypatch):
    path = str(tmp_path / "state.json")
    statefile.write(path, {"n": 1})

    def boom(src, dst):
        raise OSError("disk gone")
    monkeypatch.setattr(statefile.os, "replace", boom)
    with pytest.raises(OSError):
        statefile.write(path, {"n": 2})
    assert json.loads(open(path).read()) == {"n": 1}
    assert os.listdir(tmp_path) == ["state.json"]


# fix-gateway#169: two writers sharing one ".tmp" took each other's file.
def test_two_threads_writing_at_once_never_fail(tmp_path):
    path = str(tmp_path / "state.json")
    errors = []

    def writer(n):
        try:
            for i in range(200):
                statefile.write(path, {"writer": n, "i": i})
        except Exception as e:     # noqa: BLE001 - any failure is the bug
            errors.append(e)
    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert statefile.read(path)["i"] == 199
    assert os.listdir(tmp_path) == ["state.json"]
