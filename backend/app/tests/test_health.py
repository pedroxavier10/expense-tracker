"""Smoke tests for meta endpoints."""

import re

from fastapi.testclient import TestClient

from app.core.version import UNKNOWN_VERSION, get_app_version

SEMVER = re.compile(r"^\d+\.\d+\.\d+")


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert SEMVER.match(body["version"])
    assert body["commit"]


def test_health_reports_same_version_as_openapi(client: TestClient) -> None:
    health = client.get("/health").json()
    openapi = client.get("/api/v1/openapi.json").json()
    assert health["version"] == openapi["info"]["version"]


def test_get_app_version_falls_back_when_not_installed(monkeypatch) -> None:
    from importlib.metadata import PackageNotFoundError

    def _missing(_name: str) -> str:
        raise PackageNotFoundError

    monkeypatch.setattr("app.core.version.version", _missing)
    assert get_app_version() == UNKNOWN_VERSION


def test_openapi_available(client: TestClient) -> None:
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["title"]
