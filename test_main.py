import pytest
from fastapi.testclient import TestClient

import main
from store import Store


@pytest.fixture
def client(monkeypatch):
    # Give every test its own empty store so tests cannot affect each other.
    monkeypatch.setattr(main, "store", Store())
    return TestClient(main.app)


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
