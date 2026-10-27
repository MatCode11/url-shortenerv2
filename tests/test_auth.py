from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import User
from tests.constants import PASSWORD, SHORT_PASSWORD, WRONG_PASSWORD


def test_register_and_login(client):
    r = client.post("/auth/register", json={"email": "A@Example.com", "password": PASSWORD})
    assert r.status_code == 201
    assert r.json()["email"] == "a@example.com"

    r = client.post("/auth/login", data={"username": "a@example.com", "password": PASSWORD})
    assert r.status_code == 200
    token = r.json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "a@example.com"


def test_password_is_hashed(client):
    client.post("/auth/register", json={"email": "a@example.com", "password": PASSWORD})
    with SessionLocal() as db:
        user = db.scalar(select(User))
    assert user.password_hash.startswith("$argon2")
    assert PASSWORD not in user.password_hash


def test_duplicate_email_conflicts(client):
    body = {"email": "a@example.com", "password": PASSWORD}
    assert client.post("/auth/register", json=body).status_code == 201
    assert client.post("/auth/register", json={**body, "email": "A@EXAMPLE.COM"}).status_code == 409


def test_register_validation(client):
    assert client.post("/auth/register", json={"email": "nope", "password": PASSWORD}).status_code == 422
    assert client.post("/auth/register", json={"email": "a@example.com", "password": SHORT_PASSWORD}).status_code == 422


def test_login_failures_look_identical(client):
    client.post("/auth/register", json={"email": "a@example.com", "password": PASSWORD})
    wrong_pw = client.post("/auth/login", data={"username": "a@example.com", "password": WRONG_PASSWORD})
    no_user = client.post("/auth/login", data={"username": "ghost@example.com", "password": WRONG_PASSWORD})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


def test_protected_routes_need_auth(client):
    assert client.get("/links").status_code == 401
    assert client.post("/links", json={"long_url": "https://example.com"}).status_code == 401
    assert client.get("/links", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_expired_token_rejected(client, make_user):
    make_user()
    expired = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        settings.secret_key,
        algorithm="HS256",
    )
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_api_key_lifecycle(client, make_user, make_link):
    headers = make_user()
    created = client.post("/api-keys", json={"name": "ci"}, headers=headers).json()
    key = created["key"]
    assert key.startswith("sk_")

    # Only a hash is stored, never the key itself.
    listed = client.get("/api-keys", headers=headers).json()
    assert len(listed) == 1 and "key" not in listed[0]

    resp = client.post("/links", json={"long_url": "https://example.com"}, headers={"X-API-Key": key})
    assert resp.status_code == 201

    assert client.delete(f"/api-keys/{created['id']}", headers=headers).status_code == 204
    resp = client.post("/links", json={"long_url": "https://example.com"}, headers={"X-API-Key": key})
    assert resp.status_code == 401


def test_cannot_revoke_someone_elses_key(client, make_user):
    a = make_user("a@example.com")
    b = make_user("b@example.com")
    key_id = client.post("/api-keys", json={"name": "k"}, headers=a).json()["id"]
    assert client.delete(f"/api-keys/{key_id}", headers=b).status_code == 404
