"""Topología, guardas del Supervisor y validación de la respuesta."""

from pathlib import Path

import pytest

from conftest import make_settings
from fakes import FakeRetriever, scripted
from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import initial_state
from ops_platform.agents.supervisor import apply_guards
from ops_platform.agents.validator import check_answer, unsupported_numbers
from ops_platform.graph import build_graph, mermaid

SETTINGS = make_settings()


def compiled():
    return build_graph(AgentModels(scripted(), retry_delay=0), FakeRetriever(), SETTINGS)


def made(agent: str, status: str = "ok", results: tuple = ("x",)) -> dict:
    return {"agent": agent, "status": status, "tool_results": list(results)}


def test_topology():
    edges = {(e.source, e.target) for e in compiled().get_graph().edges}
    assert edges == {
        ("__start__", "supervisor"),
        ("supervisor", "research"),
        ("supervisor", "analyst"),
        ("supervisor", "synthesizer"),
        ("research", "supervisor"),
        ("analyst", "supervisor"),
        ("synthesizer", "validator"),
        ("validator", "supervisor"),
        ("validator", "propose_action"),
        ("validator", "__end__"),
        ("propose_action", "approval"),
        ("propose_action", "__end__"),
        ("approval", "execute_action"),
        ("execute_action", "__end__"),
    }


def test_readme_diagram_matches_the_graph():
    readme = Path(__file__).parent.parent.joinpath("README.md").read_text(encoding="utf-8")
    if "```mermaid" not in readme:
        pytest.skip("el README todavía no incluye el diagrama")
    assert mermaid(compiled()) in readme


@pytest.mark.parametrize(
    ("contributions", "proposal", "expected"),
    [
        ([], "synthesize", "research"),
        ([made("research")], "synthesize", "analyst"),
        ([made("research", "error", ())], "analyst", "research"),
        ([made("research"), made("analyst", "needs_data")], "synthesize", "research"),
        ([made("research"), made("analyst"), made("research")], "synthesize", "analyst"),
        ([made("research"), made("analyst")], "synthesize", "synthesize"),
        (
            [
                made("research", "needs_data"),
                made("analyst", "needs_data"),
                made("research", "needs_data"),
            ],
            "synthesize",
            "synthesize",
        ),
    ],
)
def test_guards(contributions, proposal, expected):
    assert apply_guards(contributions, proposal, 2, SETTINGS) == (expected, "")


def test_guards_stop_after_revisions():
    contributions = [made("research")] + [made("analyst", "error")] * 3
    route, warning = apply_guards(contributions, "analyst", 5, SETTINGS)
    assert route == "synthesize"
    assert "revisiones" in warning


def test_sources_can_be_cited_by_id_path_or_url():
    url = "https://ejemplo.com/cafe-2031_(guia)"
    state = initial_state("precio del café")
    state["contributions"] = [
        {
            "agent": "research",
            "sources": [url, "policies/devoluciones"],
            "tool_results": ["vale 250"],
        }
    ]

    assert check_answer(f"Vale 250 [{url}].", state) == []
    assert check_answer("Vale 250 [policies/devoluciones].", state) == []
    assert "nadie consultó" in str(check_answer(f"Vale 250 [{url}] [https://otra.com/x].", state))
    assert "nadie consultó" in str(check_answer("Vale 250 [policies/inventada].", state))
    assert "no cita ninguna fuente" in str(check_answer("Vale 250.", state))


def test_unsupported_numbers():
    evidence = "486 / 90 * 45 = 243.0; variación 18.5366; total 1571"
    assert unsupported_numbers("Creció 18,54 % (19 %), 243 de 1.571 [RES-AROMA-3]", evidence) == []
    assert unsupported_numbers("Déficit de 103 unidades", evidence) == ["103"]


def test_analyst_is_skipped_only_for_data_only_requests_with_good_research():
    research = [made("research")]
    assert apply_guards(research, "synthesize", 2, SETTINGS, analysis_needed=False) == (
        "synthesize",
        "",
    )
    # Sin esa marca, o con investigación incompleta, el analista sigue siendo obligatorio.
    assert apply_guards(research, "synthesize", 2, SETTINGS)[0] == "analyst"
    weak = [made("research", "needs_data")]
    assert apply_guards(weak, "synthesize", 2, SETTINGS, analysis_needed=False)[0] != "synthesize"
