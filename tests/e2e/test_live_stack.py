"""Cinco recorridos de punta a punta contra la pila real (API, worker, Redis, RAG, LLM, Phoenix).

    docker compose up -d --build
    $env:E2E_BASE_URL = "http://localhost:8000"; pytest -m e2e tests/e2e

Usan las cuentas demo (DEMO_* en el entorno o los valores de .env.example) y llaman a los
proveedores reales: cuestan unos centavos y tardan minutos. Si `E2E_REPORT` apunta a un archivo,
guardan allí cada job (id, estado, respuesta, duración) para generar la evidencia con trazas.
"""

import asyncio
import json
import os
import time

import httpx
import pytest

BASE = os.environ.get("E2E_BASE_URL")
REPORT = os.environ.get("E2E_REPORT")
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not BASE, reason="E2E_BASE_URL no definida"),
]
TERMINAL = {"DONE", "FAILED", "REJECTED"}
RESULTS: list[dict] = []


def account(role: str) -> dict:
    defaults = {
        "admin": ("admin@demo.local", "demo-admin-2026"),
        "user": ("user@demo.local", "demo-user-2026"),
    }
    email, password = defaults[role]
    return {
        "email": os.environ.get(f"DEMO_{role.upper()}_EMAIL", email),
        "password": os.environ.get(f"DEMO_{role.upper()}_PASSWORD", password),
    }


@pytest.fixture
async def clients():
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as http:
        headers = {}
        for role in ("user", "admin"):
            r = await http.post("/auth/login", json=account(role))
            assert r.status_code == 200, "las cuentas demo no están configuradas"
            headers[role] = {"Authorization": "Bearer " + r.json()["access_token"]}
        yield http, headers


async def submit(http, headers, query: str) -> str:
    r = await http.post("/tasks", json={"query": query}, headers=headers)
    assert r.status_code == 202
    return r.json()["job_id"]


async def wait_for(http, headers, job_id: str, states: set[str], limit: int = 300) -> dict:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        job = (await http.get(f"/tasks/{job_id}", headers=headers)).json()
        if job["status"] in states:
            return job
        await asyncio.sleep(2)
    raise AssertionError(f"el job {job_id} no llegó a {states}: {job['status']}")


def record(name: str, query: str, job: dict, started: float) -> None:
    RESULTS.append(
        {
            "scenario": name,
            "query": query,
            "job_id": job["job_id"],
            "status": job["status"],
            "seconds": round(time.monotonic() - started, 1),
            "result": job.get("result"),
            "order": job.get("order"),
            "approval": job.get("approval"),
        }
    )
    if REPORT:
        with open(REPORT, "w", encoding="utf-8") as f:  # noqa: ASYNC230 - al final de cada prueba
            json.dump(RESULTS, f, ensure_ascii=False, indent=2)


async def test_1_sales_growth_with_recommendation(clients):
    http, h = clients
    query = "¿Cuánto crecieron las ventas de la cafetera Aroma X y conviene ampliar el stock?"
    started = time.monotonic()
    job = await wait_for(http, h["user"], await submit(http, h["user"], query), TERMINAL)
    record("Crecimiento de ventas y recomendación de stock", query, job, started)
    assert job["status"] == "DONE"
    assert "VEN-AROMA" in job["result"] and "18" in job["result"]
    assert "POL-STOCK" in job["result"]  # aplicó la política, no solo calculó


async def test_2_policy_question_answered_from_the_knowledge_base(clients):
    http, h = clients
    query = "¿Cuál es la política de devoluciones y garantía?"
    started = time.monotonic()
    job = await wait_for(http, h["user"], await submit(http, h["user"], query), TERMINAL)
    record("Consulta de política (solo RAG)", query, job, started)
    assert job["status"] == "DONE"
    assert "policies/devoluciones-y-garantia" in job["result"] and "30" in job["result"]


async def test_3_order_waits_for_admin_and_is_issued_once_approved(clients):
    http, h = clients
    query = "Analiza las ventas de la Aroma X y genera una orden de reposición de 100 unidades."
    started = time.monotonic()
    job_id = await submit(http, h["user"], query)
    waiting = await wait_for(http, h["user"], job_id, {"WAITING_APPROVAL", "FAILED", "DONE"})
    assert waiting["status"] == "WAITING_APPROVAL" and not waiting["order"]
    assert waiting["pending_approval"]["proposal"]["total_cost_usd"] == 6800.0

    body = {"approved": True, "comment": "Aprobada en la prueba e2e"}
    denied = await http.post(f"/tasks/{job_id}/approve", json=body, headers=h["user"])
    assert denied.status_code == 403  # un usuario no puede aprobar su propia orden
    assert (
        await http.post(f"/tasks/{job_id}/approve", json=body, headers=h["admin"])
    ).status_code == 202

    job = await wait_for(http, h["user"], job_id, TERMINAL)
    record("Orden de reposición aprobada por un administrador", query, job, started)
    assert job["status"] == "DONE" and job["order"]["status"] == "EMITIDA"
    assert job["order"]["order_id"] in job["result"]


async def test_4_rejected_order_executes_nothing(clients):
    http, h = clients
    query = "Crea una orden de reposición de 50 unidades de la cafetera Aroma X."
    started = time.monotonic()
    job_id = await submit(http, h["user"], query)
    await wait_for(http, h["user"], job_id, {"WAITING_APPROVAL", "FAILED", "DONE"})
    body = {"approved": False, "comment": "Sin presupuesto este mes"}
    assert (
        await http.post(f"/tasks/{job_id}/approve", json=body, headers=h["admin"])
    ).status_code == 202

    job = await wait_for(http, h["user"], job_id, TERMINAL)
    record("Orden rechazada por un administrador", query, job, started)
    assert job["status"] == "REJECTED" and not job["order"]
    assert "Sin presupuesto este mes" in job["result"]


async def test_5_review_sentiment_with_analyst_tools(clients):
    http, h = clients
    query = "¿Qué porcentaje de las reseñas de la cafetera Aroma X son positivas?"
    started = time.monotonic()
    job = await wait_for(http, h["user"], await submit(http, h["user"], query), TERMINAL)
    record("Análisis de sentimiento de reseñas", query, job, started)
    assert job["status"] == "DONE"
    assert "RES-AROMA" in job["result"] and "%" in job["result"]
