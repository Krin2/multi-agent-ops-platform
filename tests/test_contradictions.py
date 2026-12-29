"""El validador detecta respuestas que dan por faltante un dato que ellas mismas usan."""

import pytest
from langchain_core.messages import HumanMessage

from ops_platform.agents.validator import check_answer, contradictions

BACKED = {"VEN-AROMA", "STK-AROMA", "RES-AROMA-1", "POL-STOCK", "policies/devoluciones-y-garantia"}

# Frase real de la evidencia del recorrido 4: cita datos y a la vez dice que faltan.
EVIDENCE_CASE = (
    "Hay información contradictoria sobre la evaluación de conveniencia: constan ventas oficiales "
    "y reseñas [POL-STOCK] [RES-AROMA-1], pero el análisis indica que esos datos faltan."
)


def topics(answer, available=BACKED):
    return [topic for topic, _ in contradictions(answer, available)]


def test_flags_the_real_contradiction_from_the_evidence():
    assert topics(EVIDENCE_CASE) == ["ventas", "reseñas"]


@pytest.mark.parametrize(
    "answer",
    [
        "Faltan los datos de ventas, así que no puedo calcular el crecimiento.",
        "There is no data on sales, but the stock record is in [STK-AROMA].",
        "No hay datos de stock disponibles.",
    ],
)
def test_flags_missing_claims_when_backing_sources_exist(answer):
    assert contradictions(answer, BACKED)


def test_does_not_flag_when_the_topic_really_has_no_sources():
    assert not contradictions("Faltan datos de ventas.", {"STK-AROMA"})
    assert not contradictions("There are no reviews available.", {"VEN-AROMA"})


@pytest.mark.parametrize(
    "answer",
    [
        "Faltan 103 unidades para cubrir la demanda [POL-STOCK].",  # una cuenta, no un dato ausente
        "No hay datos de ventas del Q1 2026, solo de Q2 y Q3.",  # falta acotada a un período
        "Las ventas crecieron 18.5% [VEN-AROMA].",
        "Missing 40 units to cover the demand.",
    ],
)
def test_ignores_legitimate_uses_of_missing_words(answer):
    assert not contradictions(answer, BACKED)


@pytest.mark.parametrize(("language", "expected"), [("es", "se contradice"), ("en", "contradicts")])
def test_a_contradictory_answer_fails_validation_in_both_languages(language, expected):
    state = {
        "language": language,
        "messages": [HumanMessage("¿Cómo van las ventas?")],
        "contributions": [
            {
                "agent": "research",
                "status": "ok",
                "sources": ["VEN-AROMA"],
                "tool_results": ['[{"id": "VEN-AROMA", "content": "486 410"}]'],
            }
        ],
    }
    answer = "Faltan datos de ventas. Las ventas pasaron de 410 a 486 [VEN-AROMA]."
    assert any(expected in problem for problem in check_answer(answer, state))
