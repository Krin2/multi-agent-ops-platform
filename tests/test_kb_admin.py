"""Gestión de la base de conocimiento: solo admin, reindexado por la cola y estado publicado."""

import fakeredis
import httpx
import pytest

from conftest import make_settings
from ops_platform.api.app import create_app
from ops_platform.auth import seed_demo_users
from ops_platform.infra import JobStore, KnowledgeStatus, Status
from ops_platform.worker.runner import run_job

SETTINGS = make_settings(
    jwt_secret="k" * 40,
    demo_admin_email="admin@demo.local",
    demo_admin_password="admin-pass-1",
    demo_user_email="user@demo.local",
    demo_user_password="user-pass-1",
)


@pytest.fixture
async def env():
    store = JobStore(fakeredis.FakeAsyncRedis(decode_responses=True))
    app = create_app(store, SETTINGS)
    await seed_demo_users(app.state.users, SETTINGS)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {}
        for role, email, pwd in (
            ("admin", "admin@demo.local", "admin-pass-1"),
            ("user", "user@demo.local", "user-pass-1"),
        ):
            r = await client.post("/auth/login", json={"email": email, "password": pwd})
            headers[role] = {"Authorization": "Bearer " + r.json()["access_token"]}
        yield client, store, headers


async def test_regular_users_cannot_see_or_reindex_the_knowledge_base(env):
    client, _, h = env
    assert (await client.get("/kb/status", headers=h["user"])).status_code == 403
    assert (await client.post("/kb/reindex", json={}, headers=h["user"])).status_code == 403
    assert (await client.get("/kb/status")).status_code == 401


async def test_status_is_empty_until_an_ingest_publishes_it(env):
    client, store, h = env
    assert (await client.get("/kb/status", headers=h["admin"])).json()["chunks"] == 0
    await store.set_kb_status(KnowledgeStatus(version="abc", chunks=33, documents=14))
    body = (await client.get("/kb/status", headers=h["admin"])).json()
    assert body["version"] == "abc" and body["chunks"] == 33 and body["updated_at"]


async def test_reindex_runs_through_the_queue_and_updates_the_status(env):
    client, store, h = env
    r = await client.post("/kb/reindex", json={"force": True}, headers=h["admin"])
    assert r.status_code == 202
    job_id = r.json()["job_id"]

    calls = []

    async def reindex(force):
        calls.append(force)
        return KnowledgeStatus(
            version="v2",
            documents=14,
            chunks=33,
            stores={"pinecone": {"ok": True, "count": 33}, "chroma": {"ok": False, "error": "x"}},
        )

    await run_job(await store.dequeue(1), None, store, SETTINGS, reindex)
    job = await store.get(job_id)
    assert calls == [True] and job.status == Status.DONE
    assert "33 fragmentos" in job.result and "chroma" in job.result
    status = (await client.get("/kb/status", headers=h["admin"])).json()
    assert status["version"] == "v2" and status["last_job_id"] == job_id


async def test_reindex_failure_leaves_the_job_failed(env):
    client, store, h = env
    job_id = (await client.post("/kb/reindex", json={}, headers=h["admin"])).json()["job_id"]

    async def broken(force):
        raise RuntimeError("Pinecone caído")

    await run_job(await store.dequeue(1), None, store, SETTINGS, broken)
    job = await store.get(job_id)
    assert job.status == Status.FAILED and "Pinecone caído" in job.error
