"""Integration tests for /api/auth/* routes.

Requires the Docker Compose stack (db + api) to be running.
Run with: docker compose exec api python -m pytest -q tests/test_auth.py

Each test runs against an isolated schema so the demo database accumulates no test users.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

pytestmark = pytest.mark.integration

# Production cookie settings: a Secure cookie is only ever sent back over HTTPS, so the
# auth_client speaks https too and debug stays off, exactly like the deployed app.
BASE_URL = "https://testserver"


@pytest.fixture()
def auth_client(migrated_database: tuple) -> TestClient:
    """TestClient backed by an isolated schema; never touches the demo database."""
    _, environment = migrated_database
    app = create_app(Settings(database_url=environment["DATABASE_URL"], debug=False))
    return TestClient(app, base_url=BASE_URL, raise_server_exceptions=True)


def _email() -> str:
    return f"test_{uuid.uuid4().hex[:8]}@example.com"


def _register(auth_client: TestClient, email: str, password: str) -> None:
    response = auth_client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201


def _login(auth_client: TestClient, email: str, password: str) -> None:
    response = auth_client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# Register
# ---------------------------------------------------------------------------


def test_register_new_email_succeeds(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/api/auth/register",
        json={"email": _email(), "password": "s3cr3t!"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "@" in body["email"]
    assert "id" in body


def test_register_duplicate_email_returns_409(auth_client: TestClient) -> None:
    email = _email()
    payload = {"email": email, "password": "pass123"}
    assert auth_client.post("/api/auth/register", json=payload).status_code == 201
    resp = auth_client.post("/api/auth/register", json=payload)
    assert resp.status_code == 409
    assert "Email already registered" in resp.json()["detail"]


def test_register_short_password_returns_422(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/api/auth/register",
        json={"email": _email(), "password": "abc"},
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


def test_login_success_sets_cookie(auth_client: TestClient) -> None:
    email = _email()
    password = "correct_horse"
    _register(auth_client, email, password)

    resp = auth_client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == email
    assert "id" in body
    assert "session_id" in resp.cookies


def test_login_cookie_is_httponly_samesite_lax_and_secure(auth_client: TestClient) -> None:
    email = _email()
    password = "cookie_flags"
    _register(auth_client, email, password)
    resp = auth_client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    cookie = resp.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Secure" in cookie


def test_login_wrong_password_returns_401(auth_client: TestClient) -> None:
    email = _email()
    _register(auth_client, email, "rightpass")
    resp = auth_client.post("/api/auth/login", json={"email": email, "password": "wrongpass"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Incorrect password"


def test_login_unknown_email_returns_404(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/api/auth/login",
        json={"email": _email(), "password": "doesntmatter"},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Account not found"


# ---------------------------------------------------------------------------
# Me
# ---------------------------------------------------------------------------


def test_me_returns_user_when_authenticated(auth_client: TestClient) -> None:
    email = _email()
    password = "mypassword"
    _register(auth_client, email, password)
    _login(auth_client, email, password)

    resp = auth_client.get("/api/auth/me")
    assert resp.status_code == 200
    assert resp.json()["email"] == email


def test_me_returns_401_when_not_authenticated(auth_client: TestClient) -> None:
    fresh = auth_client
    assert fresh.get("/api/auth/me").status_code == 401


def test_me_returns_401_with_malformed_cookie(auth_client: TestClient) -> None:
    auth_client.cookies.set("session_id", "not-a-uuid")
    assert auth_client.get("/api/auth/me").status_code == 401


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


def test_logout_clears_session(auth_client: TestClient) -> None:
    email = _email()
    password = "logoutpass"
    _register(auth_client, email, password)
    _login(auth_client, email, password)
    assert auth_client.get("/api/auth/me").status_code == 200

    assert auth_client.post("/api/auth/logout").status_code == 200
    assert auth_client.get("/api/auth/me").status_code == 401


# ---------------------------------------------------------------------------
# Protected endpoints
# ---------------------------------------------------------------------------


def test_unauthenticated_request_to_protected_endpoint_returns_401(auth_client: TestClient) -> None:
    fresh = auth_client
    assert fresh.get("/api/auth/me").status_code == 401
    assert fresh.post("/api/tasks").status_code == 401


# ---------------------------------------------------------------------------
# OAuth stubs
# ---------------------------------------------------------------------------


def test_oauth_stubs_return_501(auth_client: TestClient) -> None:
    for path in (
        "/api/auth/google",
        "/api/auth/google/callback",
        "/api/auth/github",
        "/api/auth/github/callback",
    ):
        resp = auth_client.get(path)
        assert resp.status_code == 501, f"{path} expected 501, got {resp.status_code}"
