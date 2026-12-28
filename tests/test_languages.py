"""Idioma de salida: lo que lee el usuario sale en el idioma que eligió (es / en)."""

import fakeredis
import httpx
import pytest
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import scenarios
from conftest import make_settings
from fakes import FakeRetriever, call, scripted
from ops_platform.agents.hitl import requests_action
from ops_platform.agents.supervisor import apply_guards
from ops_platform.api.app import create_app
from ops_platform.auth import seed_demo_users
from ops_platform.graph import AgentModels, build_graph, initial_state
from ops_platform.infra import JobStore, QueueMessage
from ops_platform.languages import LANGUAGES, MESSAGES, language_instruction, msg, normalize
from ops_platform.worker.runner import run_job

SETTINGS = make_settings()
AUTH = make_settings(
    jwt_secret="x" * 40,
    demo_admin_email="admin@demo.local",
    demo_admin_password="admin-pass-1",
    demo_user_email="user@demo.local",
    demo_user_password="user-pass-1",
)
THREAD = {"configurable": {"thread_id": "lang"}}
ORDER_EN = "Analyze Aroma X sales and create a restock order for 100 units."


def test_every_message_is_translated_into_every_language():
    for key, options in MESSAGES.items():
        assert set(options) >= set(LANGUAGES), f"a '{key}' le falta un idioma"


def test_unknown_language_falls_back_to_spanish():
    assert normalize("fr") == "es" and normalize(None) == "es"
    assert msg("order_question", "fr") == MESSAGES["order_question"]["es"]
    assert msg("steps_limit", "en", n=8) == "The limit of 8 steps was reached."


def test_language_instruction_names_the_language():
    assert "English" in language_instruction("en")
    assert "español" in language_instruction("es")


@pytest.mark.parametrize(
    "query",
    [
        ORDER_EN,
        "Please place an order with the supplier for the Aroma X",
        "Generate a purchase for 50 units",
    ],
)
def test_order_requests_are_detected_in_english(query):
    assert requests_action(query)


@pytest.mark.parametrize(
    "query",
    [
        "What is the returns and warranty policy?",
        "Should we increase the stock of the Aroma X?",
        "How much did Aroma X sales grow?",
    ],
)
def test_plain_questions_in_english_do_not_request_an_order(query):
    assert not requests_action(query)


def test_guard_warnings_follow_the_language():
    _, english = apply_guards([], "synthesize", SETTINGS.max_steps, SETTINGS, language="en")
    _, spanish = apply_guards([], "synthesize", SETTINGS.max_steps, SETTINGS)
    assert english == msg("steps_limit", "en", n=SETTINGS.max_steps)
    assert spanish == msg("steps_limit", "es", n=SETTINGS.max_steps)
    assert english != spanish


def order_model():
    return scripted(
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "76 more units were sold."),
        scenarios.decide("synthesize"),
        AIMessage("Sales rose by 76 units [VEN-AROMA]."),
        call("OrderProposal", product="Cafetera Aroma X", quantity=100, rationale="Sales grow."),
    )


def graph_for(model):
    return build_graph(
        AgentModels(model, retry_delay=0), FakeRetriever(), SETTINGS, checkpointer=InMemorySaver()
    )


async def test_english_flow_pauses_and_writes_system_texts_in_english():
    graph = graph_for(order_model())

    paused = await graph.ainvoke(initial_state(ORDER_EN, "en"), THREAD)

    (interruption,) = paused["__interrupt__"]
    assert interruption.value["question"] == "Do you approve issuing this restock order?"
    assert "Purchase from the supplier" in interruption.value["reason"]

    done = await graph.ainvoke(Command(resume={"approved": True, "comment": ""}), THREAD)
    assert "issued" in done["final_answer"] and "(approved)" in done["final_answer"]
    assert "emitida" not in done["final_answer"]


async def test_english_rejection_note_is_in_english():
    graph = graph_for(order_model())
    await graph.ainvoke(initial_state(ORDER_EN, "en"), THREAD)

    done = await graph.ainvoke(Command(resume={"approved": False, "comment": "Budget"}), THREAD)

    assert "rejected by the approver" in done["final_answer"]
    assert "Reason: Budget" in done["final_answer"]


async def test_the_synthesizer_is_told_the_output_language():
    seen = []

    class Spy:
        def __init__(self, inner):
            self.inner = inner

        async def ainvoke(self, messages, *args, **kwargs):
            seen.extend(m.content for m in messages if isinstance(m, SystemMessage))
            return await self.inner.ainvoke(messages, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self.inner, name)

    model = order_model()
    models = AgentModels(model, retry_delay=0)
    real_text = models.text

    models.text = lambda: Spy(real_text())  # type: ignore[method-assign]
    graph = build_graph(models, FakeRetriever(), SETTINGS, checkpointer=InMemorySaver())
    await graph.ainvoke(initial_state(ORDER_EN, "en"), THREAD)

    assert any("English" in prompt for prompt in seen)


def test_initial_state_defaults_to_spanish_and_ignores_unknown_codes():
    assert initial_state("hola")["language"] == "es"
    assert initial_state("hola", "xx")["language"] == "es"
    assert initial_state("hello", "en")["language"] == "en"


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
        c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        yield c


async def test_the_api_stores_the_language_and_defaults_to_spanish(client):
    english = await client.post("/tasks", json={"query": "How are sales?", "language": "en"})
    default = await client.post("/tasks", json={"query": "¿Cómo van las ventas?"})
    assert (await client.get(f"/tasks/{english.json()['job_id']}")).json()["language"] == "en"
    assert (await client.get(f"/tasks/{default.json()['job_id']}")).json()["language"] == "es"


async def test_the_api_rejects_an_unsupported_language(client):
    response = await client.post("/tasks", json={"query": "Bonjour tout", "language": "fr"})
    assert response.status_code == 422


class RecordingGraph:
    def __init__(self, error=None):
        self.inputs, self.error = [], error

    async def ainvoke(self, graph_input, config):
        self.inputs.append(graph_input)
        if self.error:
            raise self.error
        return {"final_answer": "ok"}


async def test_the_worker_passes_the_job_language_to_the_graph(store):
    await store.create("j1", "How are sales?", language="en")
    graph = RecordingGraph()
    await run_job(QueueMessage(job_id="j1"), graph, store, SETTINGS)
    assert graph.inputs[0]["language"] == "en"


async def test_the_worker_timeout_message_follows_the_job_language(store):
    await store.create("j2", "How are sales?", language="en")
    await run_job(QueueMessage(job_id="j2"), RecordingGraph(error=TimeoutError()), store, SETTINGS)
    assert (await store.get("j2")).error.startswith("Timed out")
