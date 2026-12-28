"""Auditoría de async: nada bloquea el event loop.

Tres capas: reglas estáticas sobre todo `src/`, una medición del retraso del loop bajo carga y una
prueba de concurrencia de la API. Complementa a las reglas ASYNC de ruff.
"""

import ast
import asyncio
import time
from pathlib import Path

import fakeredis
import httpx
import pytest

from conftest import make_settings
from ops_platform.api.app import create_app
from ops_platform.auth import seed_demo_users
from ops_platform.infra import JobStore

SRC = Path(__file__).resolve().parents[1] / "src" / "ops_platform"
FILES = sorted(SRC.rglob("*.py"))

FORBIDDEN_MODULES = {"requests", "urllib.request", "http.client", "psycopg2", "sqlite3"}
BLOCKING_METHODS = {"read_text", "write_text", "read_bytes", "write_bytes", "mkdir", "unlink"}
SYNC_LANGCHAIN = {
    "invoke",
    "batch",
}  # se exige ainvoke / abatch (`.stream` existe también en SDK async)


def parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def imported_modules(tree: ast.AST) -> set[str]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


def own_calls(function: ast.AsyncFunctionDef):
    """Llamadas del cuerpo de una función async, sin entrar en funciones o lambdas anidadas
    (esas pueden ser síncronas a propósito y ejecutarse con `asyncio.to_thread`)."""
    stack = list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.Lambda | ast.ClassDef):
            continue
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(SRC)))
def test_no_blocking_libraries_or_sync_clients(path):
    tree = parse(path)
    modules = imported_modules(tree)
    assert not {m for m in modules if m.split(".")[0] in {"requests"}} | (
        modules & FORBIDDEN_MODULES
    )
    # Redis solo en su variante asíncrona (o sus excepciones).
    sync_redis = {
        m for m in modules if m == "redis" or (m.startswith("redis.") and "asyncio" not in m)
    }
    assert all(m.startswith("redis.exceptions") for m in sync_redis), sync_redis
    assert "redis.Redis" not in modules


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(SRC)))
def test_async_functions_do_not_call_blocking_apis(path):
    problems = []
    for node in ast.walk(parse(path)):
        if not isinstance(node, ast.AsyncFunctionDef):
            continue
        for call in own_calls(node):
            func = call.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            owner = (
                func.value.id
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                else ""
            )
            if name in {"open", "input"} and isinstance(func, ast.Name):
                problems.append(f"{node.name}: {name}()")
            if name in BLOCKING_METHODS:
                problems.append(f"{node.name}: .{name}()")
            if owner == "time" and name == "sleep":
                problems.append(f"{node.name}: time.sleep()")
            if isinstance(func, ast.Attribute) and name in SYNC_LANGCHAIN:
                problems.append(f"{node.name}: .{name}() (usar la variante async)")
    assert not problems, problems


def test_langchain_is_never_invoked_synchronously_anywhere():
    for path in FILES:
        for node in ast.walk(parse(path)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in SYNC_LANGCHAIN
            ):
                # Las herramientas de cálculo son funciones puras sin E/S; el resto va con async.
                assert path.name == "compute.py", f"{path.name}: .{node.func.attr}()"


AUTH = make_settings(
    jwt_secret="l" * 40,
    demo_admin_email="admin@demo.local",
    demo_admin_password="admin-pass-1",
    demo_user_email="user@demo.local",
    demo_user_password="user-pass-1",
)


async def lag_during(work) -> float:
    """Mayor retraso (s) de un temporizador de 10 ms mientras corre `work`."""
    worst, stop = 0.0, asyncio.Event()

    async def ticker():
        nonlocal worst
        while not stop.is_set():
            before = time.perf_counter()
            await asyncio.sleep(0.01)
            worst = max(worst, time.perf_counter() - before - 0.01)

    task = asyncio.create_task(ticker())
    await work()
    stop.set()
    await task
    return worst


@pytest.fixture
async def api():
    store = JobStore(fakeredis.FakeAsyncRedis(decode_responses=True))
    app = create_app(store, AUTH)
    await seed_demo_users(app.state.users, AUTH)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=30
    ) as client:
        yield client


async def test_password_hashing_does_not_block_the_event_loop(api):
    """Argon2 tarda decenas de ms por intento: en el loop, 8 logins lo congelarían."""

    async def eight_logins():
        body = {"email": "user@demo.local", "password": "user-pass-1"}
        results = await asyncio.gather(*(api.post("/auth/login", json=body) for _ in range(8)))
        assert all(r.status_code == 200 for r in results)

    assert await lag_during(eight_logins) < 0.15


async def test_api_handles_many_concurrent_requests(api):
    login = await api.post(
        "/auth/login", json={"email": "user@demo.local", "password": "user-pass-1"}
    )
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}

    async def burst():
        creates = await asyncio.gather(
            *(
                api.post("/tasks", json={"query": f"consulta {n}"}, headers=headers)
                for n in range(200)
            )
        )
        assert {r.status_code for r in creates} == {202}
        ids = {r.json()["job_id"] for r in creates}
        assert len(ids) == 200  # sin colisiones
        reads = await asyncio.gather(*(api.get(f"/tasks/{i}", headers=headers) for i in ids))
        assert {r.status_code for r in reads} == {200}
        assert len((await api.get("/tasks?limit=200", headers=headers)).json()) == 200
        assert (await api.get("/health")).json()["queue_length"] == 200

    started = time.perf_counter()
    lag = await lag_during(burst)
    assert time.perf_counter() - started < 15
    # 200 peticiones en un solo proceso ocupan CPU; lo que importa es que no haya bloqueos largos.
    assert lag < 1.5
