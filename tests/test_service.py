"""Jobs, API y worker sobre fakeredis, con un grafo falso: sin Redis ni LLM reales."""

import asyncio

import fakeredis
import httpx
import pytest

from conftest import make_settings
from ops_platform.api.app import create_app
from ops_platform.auth import seed_demo_users
from ops_platform.infra import JobStore, QueueMessage, Status
from ops_platform.worker.runner import run_job, worker_loop

SETTINGS = make_settings(job_timeout_seconds=1, worker_concurrency=2)
AUTH = make_settings(
    jwt_secret="x" * 40,
    demo_admin_email="admin@demo.local",
    demo_admin_password="admin-pass-1",
    demo_user_email="user@demo.local",
    demo_user_password="user-pass-1",
)


class FakeGraph:
    def __init__(self, result=None, error=None, delay=0.0, interrupt=None):
        self.result = result if result is not None else {"final_answer": "respuesta"}
        self.error, self.delay, self.interrupt = error, delay, interrupt
        self.inputs = []

    async def ainvoke(self, graph_input, config):
        self.inputs.append((graph_input, config))
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        if self.interrupt:
            return {"__interrupt__": [type("I", (), {"value": self.interrupt})()]}
        return self.result


def bearer(response) -> str:
    return "Bearer " + response.json()["access_token"]


@pytest.fixture
def store():
    return JobStore(fakeredis.FakeAsyncRedis(decode_responses=True), lease_seconds=1)


@pytest.fixture
async def client(store):
    app = create_app(store, AUTH)
    await seed_demo_users(app.state.users, AUTH)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.post(
            "/auth/login", json={"email": "user@demo.local", "password": "user-pass-1"}
        )
        c.headers["Authorization"] = bearer(r)
        yield c


@pytest.fixture
async def admin(client):
    r = await client.post(
        "/auth/login", json={"email": "admin@demo.local", "password": "admin-pass-1"}
    )
    headers = {"Authorization": bearer(r)}
    async with httpx.AsyncClient(
        transport=client._transport, base_url="http://test", headers=headers
    ) as c:
        yield c


async def test_create_task_enqueues_a_pending_job(client, store):
    response = await client.post("/tasks", json={"query": "¿Cómo van las ventas?"})
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    assert (await client.get(f"/tasks/{job_id}")).json()["status"] == "PENDING"
    assert (await store.dequeue(1)).job_id == job_id


@pytest.mark.parametrize("body", [{}, {"query": "ab"}, {"query": "x" * 2001}, {"query": 5}])
async def test_invalid_input_is_rejected_with_422(client, body):
    assert (await client.post("/tasks", json=body)).status_code == 422


async def test_unknown_job_is_404_and_health_reports_the_queue(client):
    assert (await client.get("/tasks/nope")).status_code == 404
    await client.post("/tasks", json={"query": "consulta uno"})
    assert (await client.get("/health")).json() == {"status": "ok", "queue_length": 1}


async def test_worker_completes_a_job(store):
    await store.create("j1", "consulta")
    graph = FakeGraph()
    await run_job(QueueMessage(job_id="j1"), graph, store, SETTINGS)
    job = await store.get("j1")
    assert job.status == Status.DONE and job.result == "respuesta"
    assert graph.inputs[0][1] == {"configurable": {"thread_id": "j1"}}


async def test_worker_marks_errors_and_timeouts_as_failed(store):
    await store.create("e1", "consulta")
    await run_job(QueueMessage(job_id="e1"), FakeGraph(error=RuntimeError("boom")), store, SETTINGS)
    job = await store.get("e1")
    assert job.status == Status.FAILED and "boom" in job.error

    await store.create("t1", "consulta")
    await run_job(QueueMessage(job_id="t1"), FakeGraph(delay=5), store, SETTINGS)
    assert "Tiempo excedido" in (await store.get("t1")).error


async def test_interrupt_pauses_the_job_and_approval_resumes_it(client, admin, store):
    job_id = (await client.post("/tasks", json={"query": "genera la orden"})).json()["job_id"]
    await run_job(
        await store.dequeue(1), FakeGraph(interrupt={"type": "approval_required"}), store, SETTINGS
    )
    assert (await admin.get(f"/tasks/{job_id}")).json()["status"] == "WAITING_APPROVAL"

    assert (
        await client.post(f"/tasks/{job_id}/approve", json={"approved": True})
    ).status_code == 403
    response = await admin.post(f"/tasks/{job_id}/approve", json={"approved": True})
    assert response.status_code == 202
    again = await admin.post(f"/tasks/{job_id}/approve", json={"approved": True})
    assert again.status_code == 409  # una segunda aprobación no reanuda dos veces

    message = await store.dequeue(1)
    assert message.kind == "resume" and message.decision["approved"] is True
    graph = FakeGraph(result={"final_answer": "ok", "approval": {"approved": False, "comment": ""}})
    await run_job(message, graph, store, SETTINGS)
    assert (await store.get(job_id)).status == Status.REJECTED


async def test_job_with_dead_worker_is_reported_failed(store):
    await store.create("z", "consulta")
    await store.transition("z", {Status.PENDING}, Status.RUNNING)
    await asyncio.sleep(1.2)  # vence el período de gracia y no hay latido
    job = await store.get("z")
    assert job.status == Status.FAILED and "worker" in job.error


async def test_worker_loop_processes_jobs_concurrently(store):
    for n in range(4):
        await store.create(f"c{n}", "consulta")
        await store.enqueue(QueueMessage(job_id=f"c{n}"))
    stop = asyncio.Event()
    task = asyncio.create_task(worker_loop(FakeGraph(delay=0.2), store, SETTINGS, stop))
    await asyncio.sleep(0.9)
    stop.set()
    await task
    assert [(await store.get(f"c{n}")).status for n in range(4)] == [Status.DONE] * 4


async def test_jobs_are_listed_newest_first_per_owner(store):
    await store.create("a", "q1", owner_id="u1")
    await store.create("b", "q2", owner_id="u2")
    await store.create("c", "q3", owner_id="u1")
    assert [j.job_id for j in await store.list_jobs("u1")] == ["c", "a"]
    assert {j.job_id for j in await store.list_jobs()} == {"a", "b", "c"}
