import pytest
from fastapi.testclient import TestClient

from leader import NotConfirmedError, NotReadyError
from log import Log
from follower import Follower
from main import create_follower_app, create_leader_app
from store import Store


class FakeLeader:
    """Stands in for the real leader so these tests cover only the routes."""

    def __init__(self):
        self.store = Store()
        self.error = None

    def start(self):
        pass

    def stop(self):
        pass

    def save(self, key, value):
        if self.error:
            raise self.error
        self.store.set(key, value)

    def read(self, key):
        if self.error:
            raise self.error
        return self.store.get(key)


@pytest.fixture
def leader():
    return FakeLeader()


@pytest.fixture
def client(leader):
    return TestClient(create_leader_app(leader))


def test_save_then_read(client):
    saved = client.put("/keys/name", json={"value": "Ada"})
    assert saved.status_code == 200

    response = client.get("/keys/name")
    assert response.status_code == 200
    assert response.json() == {"key": "name", "value": "Ada"}


def test_missing_key_returns_404(client):
    assert client.get("/keys/missing").status_code == 404


def test_empty_string_returns_200(client):
    client.put("/keys/name", json={"value": ""})

    response = client.get("/keys/name")
    assert response.status_code == 200
    assert response.json()["value"] == ""


def test_save_without_value_is_rejected(client):
    assert client.put("/keys/name", json={}).status_code == 422


def test_too_large_value_is_rejected(client):
    response = client.put("/keys/name", json={"value": "x" * 65_537})
    assert response.status_code == 422


def test_unconfirmed_save_returns_503(client, leader):
    leader.error = NotConfirmedError()
    assert client.put("/keys/name", json={"value": "Ada"}).status_code == 503


def test_leader_that_is_not_ready_returns_503(client, leader):
    leader.error = NotReadyError("Waiting for a follower")
    assert client.put("/keys/name", json={"value": "Ada"}).status_code == 503
    assert client.get("/keys/name").status_code == 503


def test_follower_saves_entries_and_refuses_gaps(tmp_path):
    client = TestClient(create_follower_app(Follower(Log(tmp_path / "b.log"))))
    first = {"index": 1, "key": "name", "value": "Ada"}
    third = {"index": 3, "key": "name", "value": "Grace"}

    response = client.post("/replicate", json={"entries": [first]})
    assert response.json() == {"last_index": 1}
    assert client.post("/replicate", json={"entries": [third]}).status_code == 409
