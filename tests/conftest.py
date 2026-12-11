import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "cfg", tmp_path / "db", tmp_path / "public", background=False)


@pytest.fixture
def client(app):
    with TestClient(app, headers={"X-Console-Request": "1"}) as conn:
        yield conn


@pytest.fixture
def admin(client):
    assert client.post(
        "/api/setup", json={"username": "tester", "password": "test-local-123456"}
    ).is_success
    return client
