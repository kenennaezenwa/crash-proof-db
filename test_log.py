import os

import pytest

from log import Entry, Log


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
