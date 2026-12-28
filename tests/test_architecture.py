"""Reglas de dependencia entre capas.

Cada capa solo puede importar las capas listadas aquí (más los módulos base). Si una prueba falla,
o se corrige el import, o se decide el cambio de arquitectura y se actualiza este mapa y
`docs/architecture.md` en el mismo commit.
"""

import ast
from pathlib import Path

import pytest

PACKAGE = "ops_platform"
SRC = Path(__file__).resolve().parents[1] / "src" / PACKAGE

# Módulos base: cualquier capa puede importarlos.
BASE = {"settings", "errors", "logging_config", "retry", "languages"}

ALLOWED: dict[str, set[str]] = {
    "infra": set(),
    "observability": set(),
    "llm": set(),
    "rag": {"llm"},
    "tools": {"rag"},
    "agents": {"llm", "tools"},
    "graph": {"agents", "tools", "llm"},
    "auth": {"infra"},
    "worker": {"graph", "infra", "observability", "llm", "rag"},
    # La API no ejecuta agentes: encola tareas y lee su estado.
    "api": {"auth", "infra", "observability"},
}


def internal_imports(path: Path) -> set[str]:
    """Primer componente de cada `import ops_platform.X...` de un archivo."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for name in names:
            parts = name.split(".")
            if parts[0] == PACKAGE and len(parts) > 1:
                found.add(parts[1])
    return found


def test_every_layer_directory_is_declared():
    layers = {p.name for p in SRC.iterdir() if p.is_dir() and not p.name.startswith("__")}
    assert layers == set(ALLOWED), (
        "Una capa nueva debe declararse en ALLOWED y en docs/architecture.md"
    )


@pytest.mark.parametrize("layer", sorted(ALLOWED))
def test_layer_only_imports_allowed_layers(layer: str):
    allowed = ALLOWED[layer] | BASE | {layer}
    for path in (SRC / layer).rglob("*.py"):
        forbidden = internal_imports(path) - allowed
        assert not forbidden, (
            f"{path.relative_to(SRC)} importa {sorted(forbidden)} (permitido: {sorted(allowed)})"
        )


def test_base_modules_do_not_depend_on_layers():
    for name in BASE:
        forbidden = internal_imports(SRC / f"{name}.py") - BASE
        assert not forbidden, f"{name}.py importa capas: {sorted(forbidden)}"
