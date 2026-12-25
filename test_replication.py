import time

import pytest

import leader as leader_module
from follower import Follower, MissingEntriesError
from leader import Leader, NotConfirmedError, NotReadyError
from log import Entry, Log


class FakeNetwork:
    """Two real followers, called directly, that can be switched off."""

    def __init__(self, folder):
        self.logs = {name: Log(folder / f"{name}.log") for name in ("b", "c")}
        self.followers = {name: Follower(log) for name, log in self.logs.items()}
        self.down = set()
        self.lose_replies = set()

    def senders(self):
        return {name: self._sender(name) for name in self.followers}

    def _sender(self, name):
        def send(entries):
            if name in self.down:
                raise ConnectionError(f"{name} is down")
            last_index = self.followers[name].receive(entries)
            if name in self.lose_replies:
                raise ConnectionError(f"reply from {name} was lost")
            return last_index

        return send


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(leader_module, "SAVE_TIMEOUT", 0.3)
    monkeypatch.setattr(leader_module, "RETRY_DELAY", 0.02)
    monkeypatch.setattr(leader_module, "CHECK_INTERVAL", 0.05)


@pytest.fixture
def network(tmp_path):
    return FakeNetwork(tmp_path)


@pytest.fixture
def start_leader(tmp_path, network):
    started = []

    def start(filename="a.log"):
        leader = Leader(Log(tmp_path / filename), network.senders())
        leader.start()
        started.append(leader)
        return leader

    yield start
    for leader in started:
        leader.stop()


def eventually(check):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.01)
    pytest.fail("Condition was not met within 5 seconds")


def is_ready(leader):
    try:
        leader.read("any key")
    except NotReadyError:
        return False
    except KeyError:
        pass
    return True


def test_save_reaches_every_server(network, start_leader):
    leader = start_leader()
    eventually(lambda: is_ready(leader))
    leader.save("name", "Ada")

    assert leader.read("name") == "Ada"
    expected = [Entry(1, "name", "Ada")]
    eventually(lambda: all(log.entries == expected for log in network.logs.values()))


def test_save_works_with_one_follower_down(network, start_leader):
    network.down = {"c"}
    leader = start_leader()
    eventually(lambda: is_ready(leader))
    leader.save("name", "Ada")
    assert network.logs["b"].last_index == 1
    assert network.logs["c"].last_index == 0


def test_save_is_not_confirmed_by_the_leader_alone(network, start_leader):
    leader = start_leader()
    eventually(lambda: is_ready(leader))
    leader.save("name", "Ada")

    network.down = {"b", "c"}
    with pytest.raises(NotConfirmedError):
        leader.save("name", "Grace")
    assert leader.read("name") == "Ada"  # the unconfirmed save is not visible

    network.down = set()
    eventually(lambda: leader.read("name") == "Grace")  # it is confirmed later


def test_returning_follower_catches_up(network, start_leader):
    network.down = {"c"}
    leader = start_leader()
    eventually(lambda: is_ready(leader))
    for number in range(250):  # more than two batches
        leader.save("count", str(number))

    network.down = set()
    eventually(lambda: network.logs["c"].entries == network.logs["b"].entries)


def test_lost_replies_do_not_cause_duplicates(network, start_leader):
    leader = start_leader()
    eventually(lambda: is_ready(leader))

    network.lose_replies = {"b", "c"}
    with pytest.raises(NotConfirmedError):
        leader.save("name", "Ada")

    network.lose_replies = set()
    eventually(lambda: leader._confirmed_index == 1)
    assert leader.read("name") == "Ada"
    assert network.logs["b"].entries == [Entry(1, "name", "Ada")]


def test_follower_skips_entries_it_already_has(network):
    first = Entry(1, "name", "Ada")
    second = Entry(2, "name", "Grace")
    network.followers["b"].receive([first])
    assert network.followers["b"].receive([first, second]) == 2
    assert network.logs["b"].entries == [first, second]


def test_follower_refuses_a_gap(network):
    with pytest.raises(MissingEntriesError):
        network.followers["b"].receive([Entry(2, "name", "Ada")])
    assert network.logs["b"].entries == []


def test_restarted_leader_waits_for_a_follower(network, start_leader):
    first = start_leader()
    eventually(lambda: is_ready(first))
    first.save("name", "Ada")
    first.stop()

    network.down = {"b", "c"}
    second = start_leader()
    with pytest.raises(NotReadyError):
        second.read("name")
    with pytest.raises(NotReadyError):
        second.save("name", "Grace")

    network.down = {"c"}
    eventually(lambda: is_ready(second))
    assert second.read("name") == "Ada"


def test_leader_that_lost_its_log_refuses_requests(network, start_leader):
    first = start_leader()
    eventually(lambda: is_ready(first))
    first.save("name", "Ada")
    first.stop()

    network.down = {"b", "c"}
    second = start_leader("empty.log")
    network.down = set()
    eventually(lambda: second._follower_ahead)
    with pytest.raises(NotReadyError):
        second.read("name")


def test_only_what_two_servers_have_is_confirmed(tmp_path):
    log = Log(tmp_path / "a.log")
    log.append([Entry(index, "count", str(index)) for index in range(1, 8)])
    leader = Leader(log, {"b": None, "c": None})  # not started, so nothing is sent

    def report(name, last_index):
        with leader._changed:
            leader._record_position(name, last_index)

    # The leader has 7 entries. A follower that replies but is behind must not
    # cause the rest to be confirmed.
    report("b", 0)
    assert leader._confirmed_index == 0
    report("b", 2)
    assert leader._confirmed_index == 2
    report("c", 5)
    assert leader._confirmed_index == 5
    assert leader._store.get("count") == "5"

    # A follower going backwards never unconfirms a save.
    report("c", 0)
    assert leader._confirmed_index == 5
