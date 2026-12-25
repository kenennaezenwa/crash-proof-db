from threading import Lock

from log import Entry, Log


class MissingEntriesError(Exception):
    """The leader sent entries that would leave a gap in our log."""


class Follower:
    """Keeps a copy of the leader's log."""

    def __init__(self, log: Log) -> None:
        self._log = log
        self._lock = Lock()

    def receive(self, entries: list[Entry]) -> int:
        """Save new entries to disk and return the last index we hold."""
        with self._lock:
            # The leader resends when a reply gets lost, so skip what we have.
            new = [entry for entry in entries if entry.index > self._log.last_index]
            if new and new[0].index != self._log.last_index + 1:
                raise MissingEntriesError
            if new:
                self._log.append(new)
            return self._log.last_index
