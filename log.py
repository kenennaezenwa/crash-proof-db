import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Entry:
    index: int  # 1 for the first save, 2 for the second, and so on
    key: str
    value: str


class Log:
    """An append-only file with one save per line, oldest first."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a+b")
        self._failed = False
        self.entries = self._load()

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

    def _load(self) -> list[Entry]:
        self._file.seek(0)
        return [decode(line) for line in self._file]


def encode(entry: Entry) -> bytes:
    # json.dumps writes a newline inside a value as \n, so one entry is one line.
    return json.dumps(asdict(entry)).encode() + b"\n"


def decode(line: bytes) -> Entry:
    return Entry(**json.loads(line))
