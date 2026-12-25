import pytest
from fastapi.testclient import TestClient

from main import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "test.log"))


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


def test_values_survive_a_restart(tmp_path):
    before = TestClient(create_app(tmp_path / "test.log"))
    before.put("/keys/name", json={"value": "Ada"})
    before.put("/keys/name", json={"value": "Grace"})

    after = TestClient(create_app(tmp_path / "test.log"))
    assert after.get("/keys/name").json()["value"] == "Grace"
