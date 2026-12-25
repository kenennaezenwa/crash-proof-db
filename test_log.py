import os

import pytest

from log import CorruptLogError, Entry, Log, encode


def test_entries_survive_reopening(tmp_path):
    entries = [Entry(1, "name", "Ada"), Entry(2, "name", "two\nlines, é")]
    log = Log(tmp_path / "test.log")
    log.append(entries)
    log.close()

    assert Log(tmp_path / "test.log").entries == entries


def test_append_forces_data_to_disk(tmp_path, monkeypatch):
    synced = []
    monkeypatch.setattr(os, "fsync", synced.append)
    log = Log(tmp_path / "test.log")
    synced.clear()

    log.append([Entry(1, "name", "Ada")])
    assert len(synced) == 1


def test_no_more_writes_after_a_disk_failure(tmp_path, monkeypatch):
    log = Log(tmp_path / "test.log")

    def broken_fsync(_):
        raise OSError("disk error")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", broken_fsync)
        with pytest.raises(OSError):
            log.append([Entry(1, "name", "Ada")])

    assert log.last_index == 0
    with pytest.raises(OSError):
        log.append([Entry(1, "name", "Grace")])


FIRST = Entry(1, "name", "Ada")
SECOND = Entry(2, "name", "Grace")


def test_recovery_from_a_crash_at_every_byte_of_the_last_line(tmp_path):
    path = tmp_path / "test.log"
    whole = encode(FIRST) + encode(SECOND)

    for size in range(len(encode(FIRST)), len(whole)):
        path.write_bytes(whole[:size])
        log = Log(path)
        assert log.entries == [FIRST]

        # The log must still be usable after the repair.
        log.append([SECOND])
        log.close()
        assert path.read_bytes() == whole


def test_damaged_line_is_refused_and_left_alone(tmp_path):
    path = tmp_path / "test.log"
    damaged = encode(FIRST).replace(b"Ada", b"Bob") + encode(SECOND)
    path.write_bytes(damaged)

    with pytest.raises(CorruptLogError):
        Log(path)
    assert path.read_bytes() == damaged


def test_missing_line_is_refused(tmp_path):
    path = tmp_path / "test.log"
    path.write_bytes(encode(SECOND))
    with pytest.raises(CorruptLogError):
        Log(path)
