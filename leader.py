import logging
from collections.abc import Callable
from threading import Condition, Event, Thread

from log import Entry, Log
from store import Store

logger = logging.getLogger("uvicorn.error")

SAVE_TIMEOUT = 3.0  # how long a save waits for a second server
RETRY_DELAY = 0.5  # pause before trying an unreachable follower again
CHECK_INTERVAL = 1.0  # how often to check on a follower when nothing is happening
BATCH_SIZE = 100  # most entries sent in one request

# Sends entries to one follower and returns the last index it has on disk.
Send = Callable[[list[Entry]], int]


class NotReadyError(Exception):
    """The leader does not yet know which saves are confirmed."""


class NotConfirmedError(Exception):
    """The save did not reach two servers in time. It may still do so later."""


class Leader:
    def __init__(self, log: Log, followers: dict[str, Send]) -> None:
        self._log = log
        self._store = Store()  # holds confirmed saves only
        self._followers = followers
        # Last index each follower has on disk. None means we don't know.
        self._positions: dict[str, int | None] = {name: None for name in followers}
        self._confirmed_index = 0
        self._startup_index = log.last_index
        self._heard_from_follower = False
        self._follower_ahead = False
        self._changed = Condition()  # a lock that threads can also wait on
        self._stop = Event()
        self._threads = [
            Thread(target=self._update_follower, args=(name,), daemon=True)
            for name in followers
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._changed:
            self._changed.notify_all()
        for thread in self._threads:
            thread.join()

    def save(self, key: str, value: str) -> None:
        """Return only once two of the three servers have the save on disk."""
        with self._changed:
            self._check_ready()
            entry = Entry(self._log.last_index + 1, key, value)
            self._log.append([entry])
            self._changed.notify_all()  # wake the follower threads

            confirmed = self._changed.wait_for(
                lambda: self._confirmed_index >= entry.index, timeout=SAVE_TIMEOUT
            )
            if not confirmed:
                raise NotConfirmedError

    def read(self, key: str) -> str:
        with self._changed:
            self._check_ready()
            return self._store.get(key)

    def _check_ready(self) -> None:
        if self._follower_ahead:
            raise NotReadyError("A follower has saves that this leader has lost")
        # After a restart, our log may hold saves that were never confirmed.
        # Wait until a follower has them too before answering anyone.
        if not self._heard_from_follower or self._confirmed_index < self._startup_index:
            raise NotReadyError("Waiting for a follower")

    def _update_follower(self, name: str) -> None:
        """Runs in its own thread, sending one follower whatever it is missing."""
        while not self._stop.is_set():
            with self._changed:
                self._changed.wait_for(
                    lambda: self._stop.is_set() or self._is_behind(name),
                    timeout=CHECK_INTERVAL,
                )
                position = self._positions[name]
                # If we don't know its position, send nothing and just ask.
                entries = []
                if position is not None:
                    entries = self._log.entries[position : position + BATCH_SIZE]
            if self._stop.is_set():
                return

            try:
                # The lock is not held here, so a slow follower blocks nobody.
                last_index = self._followers[name](entries)
            except Exception as error:
                with self._changed:
                    if self._positions[name] is not None:
                        logger.warning("Lost contact with %s: %r", name, error)
                    self._positions[name] = None
                self._stop.wait(RETRY_DELAY)
            else:
                with self._changed:
                    self._record_position(name, last_index)

    def _is_behind(self, name: str) -> bool:
        position = self._positions[name]
        return position is None or position < self._log.last_index

    def _record_position(self, name: str, last_index: int) -> None:
        if last_index > self._log.last_index:
            # We always write to our own disk first, so our log has gone missing.
            logger.error("%s is ahead of the leader. Refusing requests.", name)
            self._follower_ahead = True
            return

        self._positions[name] = last_index
        self._heard_from_follower = True

        # The two-of-three rule. Sort how far each server has got, highest first.
        # The second one is the furthest point that two servers have reached.
        positions = [self._log.last_index]
        positions += [position or 0 for position in self._positions.values()]
        positions.sort(reverse=True)
        majority_index = positions[len(positions) // 2]

        # Confirmed saves go into memory in log order, and never get unconfirmed.
        while self._confirmed_index < majority_index:
            entry = self._log.entries[self._confirmed_index]
            self._store.set(entry.key, entry.value)
            self._confirmed_index += 1
        self._changed.notify_all()
