import json
import os
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Entry:
    index: int  # 1 for the first save, 2 for the second, and so on
    key: str
    value: str


class CorruptLogError(Exception):
    """The log is damaged in a way a crash cannot explain."""


class Log:
    """An append-only file with one save per line, oldest first."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a+b")
        self._failed = False
        self.entries = self._recover()

    @property
    def last_index(self) -> int:
        return len(self.entries)

    def append(self, new_entries: list[Entry]) -> None:
        """Return only once the entries are on disk."""
        if self._failed:
            raise OSError("An earlier write failed. Restart the server to recover.")
        try:
            for entry in new_entries:
                self._file.write(encode(entry))
            self._file.flush()  # Python's buffer -> operating system
            os.fsync(self._file.fileno())  # operating system -> disk
        except OSError:
            # We no longer know what is on disk, so accept no more writes.
            self._failed = True
            raise
        self.entries.extend(new_entries)

    def close(self) -> None:
        self._file.close()

    def _recover(self) -> list[Entry]:
        """Read the file, removing a half-written last line left by a crash."""
        self._file.seek(0)
        lines = self._file.readlines()

        # Every full line ends in a newline. A last line without one was cut off
        # mid-write, so it was never confirmed and is safe to remove.
        if lines and not lines[-1].endswith(b"\n"):
            lines.pop()
            self._file.truncate(sum(len(line) for line in lines))

        entries = []
        for index, line in enumerate(lines, start=1):
            entry = decode(line)
            if entry.index != index:
                raise CorruptLogError(f"Expected entry {index}, found {entry.index}")
            entries.append(entry)

        # The old process may have died before its last fsync, so do one now.
        os.fsync(self._file.fileno())
        return entries


def encode(entry: Entry) -> bytes:
    # json.dumps writes a newline inside a value as \n, so one entry is one line.
    data = json.dumps(asdict(entry)).encode()
    return b"%08x %s\n" % (zlib.crc32(data), data)


def decode(line: bytes) -> Entry:
    checksum, _, data = line.rstrip(b"\n").partition(b" ")
    if checksum != b"%08x" % zlib.crc32(data):
        raise CorruptLogError(f"Checksum does not match: {line[:80]!r}")
    return Entry(**json.loads(data))
