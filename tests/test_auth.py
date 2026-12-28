"""Autenticación, roles y aislamiento de tareas entre usuarios."""

import time

import fakeredis
import httpx
import jwt
import pytest

from conftest import make_settings
from ops_platform.api.app import create_app
from ops_platform.auth import Role, UserStore, create_token, decode_token, seed_demo_users
from ops_platform.auth.security import hash_password, verify_password
from ops_platform.errors import AuthenticationError, ConfigurationError
from ops_platform.infra import JobStore

SIGNING_KEY = "s" * 40
SETTINGS = make_settings(
    jwt_secret=SIGNING_KEY,
    demo_admin_email="Admin@Demo.local",
    demo_admin_password="admin-pass-1",
    demo_user_email="user@demo.local",
    demo_user_password="user-pass-1",
)


@pytest.fixture
async def api():
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    app = create_app(JobStore(redis), SETTINGS)
    await seed_demo_users(app.state.users, SETTINGS)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, app


async def token(client, email, password) -> dict:
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_password_hash_is_salted_and_verifiable():
    h1, h2 = hash_password("clave"), hash_password("clave")
    assert h1 != h2 and h1.startswith("$argon2")
    assert verify_password("clave", h1) and not verify_password("otra", h1)
    assert not verify_password("clave", None)


async def test_token_round_trip_carries_id_and_role_but_not_the_email(api):
    _, app = api
    user = await app.state.users.get("user@demo.local")
    raw, expires_in = create_token(user, SETTINGS)
    principal = decode_token(raw, SETTINGS)
    assert (principal.id, principal.role) == (user.id, Role.USER) and expires_in == 3600
    assert "demo.local" not in str(jwt.decode(raw, options={"verify_signature": False}))


def test_tampered_expired_and_foreign_tokens_are_rejected():
    now = int(time.time())
    good = {"sub": "u", "role": "user", "exp": now + 60}
    for bad in (
        jwt.encode(good, "otra-clave-" * 5, algorithm="HS256"),
        jwt.encode({**good, "exp": now - 5}, SIGNING_KEY, algorithm="HS256"),
        jwt.encode({"sub": "u", "exp": now + 60}, SIGNING_KEY, algorithm="HS256"),
        jwt.encode({**good, "role": "root"}, SIGNING_KEY, algorithm="HS256"),
        jwt.encode(good, None, algorithm="none"),
        "basura",
    ):
        with pytest.raises(AuthenticationError):
            decode_token(bad, SETTINGS)


def test_missing_or_short_secret():
    with pytest.raises(ConfigurationError):
        decode_token("x", make_settings())
    with pytest.raises(ValueError):
        make_settings(jwt_secret="corta")


async def test_login_rejects_wrong_credentials_with_the_same_message(api):
    client, _ = api
    wrong_pass = await client.post(
        "/auth/login", json={"email": "user@demo.local", "password": "mala"}
    )
    no_user = await client.post("/auth/login", json={"email": "nadie@x.com", "password": "mala"})
    assert wrong_pass.status_code == no_user.status_code == 401
    assert wrong_pass.json() == no_user.json()


async def test_email_is_case_insensitive_and_seeding_is_idempotent(api):
    client, app = api
    first = await app.state.users.get("admin@demo.local")
    await seed_demo_users(app.state.users, SETTINGS)
    assert (await app.state.users.get("ADMIN@demo.LOCAL")).id == first.id
    await token(client, "ADMIN@DEMO.LOCAL", "admin-pass-1")


async def test_endpoints_require_a_token(api):
    client, _ = api
    assert (await client.get("/tasks")).status_code == 401
    assert (await client.post("/tasks", json={"query": "consulta"})).status_code == 401
    assert (await client.get("/tasks", headers={"Authorization": "Bearer x"})).status_code == 401
    assert (await client.get("/health")).status_code == 200


async def test_users_only_see_their_own_tasks_and_admin_sees_all(api):
    client, app = api
    await app.state.users.create("otra@demo.local", "otra-pass-1", Role.USER)
    mine = await token(client, "user@demo.local", "user-pass-1")
    other = await token(client, "otra@demo.local", "otra-pass-1")
    admin = await token(client, "admin@demo.local", "admin-pass-1")

    job_id = (await client.post("/tasks", json={"query": "mi consulta"}, headers=mine)).json()[
        "job_id"
    ]
    await client.post("/tasks", json={"query": "consulta ajena"}, headers=other)

    assert len((await client.get("/tasks", headers=mine)).json()) == 1
    assert len((await client.get("/tasks", headers=admin)).json()) == 2
    assert (await client.get(f"/tasks/{job_id}", headers=mine)).status_code == 200
    assert (await client.get(f"/tasks/{job_id}", headers=admin)).status_code == 200
    # Para otro usuario el job "no existe": no se revela su presencia.
    assert (await client.get(f"/tasks/{job_id}", headers=other)).status_code == 404


async def test_only_admin_can_approve(api):
    client, _ = api
    user = await token(client, "user@demo.local", "user-pass-1")
    admin = await token(client, "admin@demo.local", "admin-pass-1")
    job_id = (await client.post("/tasks", json={"query": "orden"}, headers=user)).json()["job_id"]
    body = {"approved": True}
    assert (
        await client.post(f"/tasks/{job_id}/approve", json=body, headers=user)
    ).status_code == 403
    # El admin pasa la autorización; el job aún no espera aprobación.
    assert (
        await client.post(f"/tasks/{job_id}/approve", json=body, headers=admin)
    ).status_code == 409


async def test_demo_accounts_endpoint_and_oauth_form(api):
    client, _ = api
    accounts = (await client.get("/auth/demo-accounts")).json()
    assert {a["role"] for a in accounts} == {"admin", "user"}
    form = await client.post(
        "/auth/token", data={"username": "user@demo.local", "password": "user-pass-1"}
    )
    assert form.status_code == 200 and form.json()["role"] == "user"


async def test_no_demo_accounts_when_not_configured():
    app = create_app(
        JobStore(fakeredis.FakeAsyncRedis(decode_responses=True)),
        make_settings(jwt_secret=SIGNING_KEY),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/auth/demo-accounts")).json() == []


async def test_users_store_keeps_roles(api):
    _, app = api
    users: UserStore = app.state.users
    assert (await users.get("admin@demo.local")).role is Role.ADMIN
    assert (await users.get("user@demo.local")).role is Role.USER
