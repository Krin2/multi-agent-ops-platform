"""Conversaciones (un hilo del checkpointer por conversación) y consumo/costo por tarea."""

import fakeredis
import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

import scenarios
from conftest import make_settings
from fakes import FakeRetriever, scripted
from ops_platform.agents.base import conversation_context
from ops_platform.agents.state import accumulate, initial_state
from ops_platform.api.app import create_app
from ops_platform.auth import seed_demo_users
from ops_platform.graph import AgentModels, build_graph
from ops_platform.infra import JobStore, QueueMessage, Status
from ops_platform.worker.runner import run_job
from ops_platform.worker.usage import merge, summarize

SETTINGS = make_settings()
AUTH = make_settings(
    jwt_secret="x" * 40,
    demo_admin_email="admin@demo.local",
    demo_admin_password="admin-pass-1",
    demo_user_email="user@demo.local",
    demo_user_password="user-pass-1",
)


def test_accumulate_adds_within_a_query_and_resets_on_a_new_one():
    assert accumulate([1], [2]) == [1, 2]
    assert accumulate(["a", "b"], ["__reset__", "c"]) == ["c"]
    assert accumulate([{"agent": "research"}], [{"agent": "__reset__"}]) == []


def test_initial_state_resets_what_the_previous_query_accumulated():
    state = initial_state("otra pregunta")
    assert accumulate([{"agent": "research"}], state["contributions"]) == []
    assert accumulate(["viejo"], state["warnings"]) == []


def test_conversation_context_lists_earlier_turns_only():
    state = initial_state("¿y si pido 200?")
    assert conversation_context(state) == ""
    state["messages"] = [
        *initial_state("¿Cuánto vendió la Aroma X?")["messages"],
        AIMessage("Vendió 486 unidades."),
        *state["messages"],
    ]
    context = conversation_context(state)
    assert "Usuario: ¿Cuánto vendió la Aroma X?" in context
    assert "Respuesta: Vendió 486 unidades." in context
    assert "200" not in context


async def test_a_second_query_in_the_same_thread_sees_the_first_and_starts_clean():
    """Mismo `thread_id`: el checkpointer conserva los mensajes pero no los aportes viejos."""
    model = scripted(
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "76 unidades más."),
        scenarios.decide("synthesize"),
        AIMessage("Las ventas subieron 76 unidades [VEN-AROMA]."),
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "76 unidades más."),
        scenarios.decide("synthesize"),
        AIMessage("Siguen subiendo, 76 unidades [VEN-AROMA]."),
    )
    graph = build_graph(
        AgentModels(model, retry_delay=0), FakeRetriever(), SETTINGS, checkpointer=InMemorySaver()
    )
    thread = {"configurable": {"thread_id": "conv"}}

    first = await graph.ainvoke(initial_state("¿Cuánto crecieron las ventas?"), thread)
    second = await graph.ainvoke(initial_state("¿Y la tendencia?"), thread)

    assert len(first["contributions"]) == len(second["contributions"])  # no acumuló la anterior
    assert second["step_count"] == first["step_count"]
    texts = [m.text for m in second["messages"]]
    assert "¿Cuánto crecieron las ventas?" in texts and "¿Y la tendencia?" in texts


@pytest.fixture
def store():
    return JobStore(fakeredis.FakeAsyncRedis(decode_responses=True), lease_seconds=1)


async def login(app, email, password):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.post("/auth/login", json={"email": email, "password": password})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture
async def app(store):
    app = create_app(store, AUTH)
    await seed_demo_users(app.state.users, AUTH)
    return app


@pytest.fixture
async def user(app):
    headers = await login(app, "user@demo.local", "user-pass-1")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
    ) as c:
        yield c


@pytest.fixture
async def admin(app):
    headers = await login(app, "admin@demo.local", "admin-pass-1")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
    ) as c:
        yield c


async def finish(store, job_id):
    await store.update(job_id, status=Status.DONE)


async def test_a_new_task_opens_a_conversation_and_a_followup_reuses_it(user, store):
    first = (await user.post("/tasks", json={"query": "¿Cómo van las ventas?"})).json()
    conversation = first["conversation_id"]
    assert conversation == first["job_id"]

    await finish(store, first["job_id"])
    second = await user.post(
        "/tasks", json={"query": "¿Y el stock?", "conversation_id": conversation}
    )
    assert second.status_code == 202
    assert second.json()["conversation_id"] == conversation
    job = (await user.get(f"/tasks/{second.json()['job_id']}")).json()
    assert job["conversation_id"] == conversation


async def test_a_conversation_with_a_running_query_is_busy(user, store):
    first = (await user.post("/tasks", json={"query": "¿Cómo van las ventas?"})).json()
    busy = await user.post(
        "/tasks", json={"query": "¿Y el stock?", "conversation_id": first["conversation_id"]}
    )
    assert busy.status_code == 409


async def test_a_conversation_cannot_be_used_by_someone_else(user, admin, store):
    first = (await user.post("/tasks", json={"query": "¿Cómo van las ventas?"})).json()
    await finish(store, first["job_id"])
    other = await admin.post(
        "/tasks", json={"query": "¿Y el stock?", "conversation_id": first["conversation_id"]}
    )
    assert other.status_code == 404


@pytest.mark.parametrize("bad", ["abc", "../etc", "g" * 32, "A" * 32])
async def test_a_malformed_conversation_id_is_rejected(user, bad):
    response = await user.post("/tasks", json={"query": "¿Y el stock?", "conversation_id": bad})
    assert response.status_code == 422


async def test_an_unknown_conversation_is_not_found(user):
    response = await user.post(
        "/tasks", json={"query": "¿Y el stock?", "conversation_id": "a" * 32}
    )
    assert response.status_code == 404


class RecordingGraph:
    def __init__(self):
        self.configs = []

    async def ainvoke(self, graph_input, config):
        self.configs.append(config)
        return {"final_answer": "ok"}


async def test_the_worker_uses_the_conversation_as_the_checkpoint_thread(store):
    await store.create("j2", "¿Y el stock?", conversation_id="c" * 32)
    await store.create("j3", "nueva")
    graph = RecordingGraph()
    await run_job(QueueMessage(job_id="j2"), graph, store, SETTINGS)
    await run_job(QueueMessage(job_id="j3"), graph, store, SETTINGS)
    assert graph.configs[0]["configurable"]["thread_id"] == "c" * 32
    assert graph.configs[1]["configurable"]["thread_id"] == "j3"


# --- consumo y costo ---


def test_cost_is_computed_from_configured_prices_only():
    usage = {
        "modelo-a": {"input_tokens": 2_000_000, "output_tokens": 500_000},
        "modelo-b": {"input_tokens": 1_000, "output_tokens": 1_000},
    }
    result = summarize(usage, {"modelo-a": (2.0, 8.0)})
    assert result["input_tokens"] == 2_001_000 and result["output_tokens"] == 501_000
    assert result["cost_usd"] == 8.0  # 2 M × 2 + 0,5 M × 8; el modelo sin precio no suma
    assert result["unpriced_models"] == ["modelo-b"]


def test_without_prices_tokens_are_reported_but_cost_is_not_invented():
    result = summarize({"m": {"input_tokens": 10, "output_tokens": 5}}, {})
    assert result["total_tokens"] == 15 and result["cost_usd"] is None


def test_a_resumed_job_adds_to_its_previous_usage():
    first = summarize({"m": {"input_tokens": 1_000_000, "output_tokens": 0}}, {"m": (1.0, 1.0)})
    second = summarize({"m": {"input_tokens": 0, "output_tokens": 1_000_000}}, {"m": (1.0, 2.0)})
    total = merge(first, second)
    assert total["total_tokens"] == 2_000_000 and total["cost_usd"] == 3.0
    assert merge(None, second) == second


async def test_the_worker_stores_usage_on_the_job(store):
    await store.create("j4", "consulta")
    await run_job(QueueMessage(job_id="j4"), RecordingGraph(), store, SETTINGS)
    usage = (await store.get("j4")).usage
    assert usage["total_tokens"] == 0 and usage["cost_usd"] is None
