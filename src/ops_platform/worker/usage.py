"""Consumo de tokens y costo en dólares de un job.

Los tokens salen de los metadatos de uso que reporta cada modelo (`UsageMetadataCallbackHandler`).
Los precios no se inventan ni se fijan en el código: vienen de `LLM_PRICES` (USD por millón de
tokens, por nombre de modelo). Un modelo sin precio suma tokens pero no costo, y queda listado en
`unpriced_models` para que el costo informado nunca parezca más completo de lo que es.
"""

from __future__ import annotations

from collections.abc import Mapping

Prices = Mapping[str, tuple[float, float]]


def summarize(by_model: Mapping[str, Mapping[str, int]], prices: Prices) -> dict:
    """Totales de tokens y costo (USD) a partir del uso por modelo."""
    input_tokens = output_tokens = 0
    cost = 0.0
    priced_any = False
    unpriced: list[str] = []
    for model, usage in by_model.items():
        tokens_in, tokens_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        input_tokens += tokens_in
        output_tokens += tokens_out
        price = prices.get(model)
        if price is None:
            unpriced.append(model)
            continue
        priced_any = True
        cost += tokens_in * price[0] / 1_000_000 + tokens_out * price[1] / 1_000_000
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_usd": round(cost, 6) if priced_any else None,
        "unpriced_models": sorted(unpriced),
    }


def merge(previous: Mapping | None, current: Mapping) -> dict:
    """Suma el consumo de una ejecución al acumulado del job (la reanudación suma al original)."""
    if not previous:
        return dict(current)
    costs = [c for c in (previous.get("cost_usd"), current.get("cost_usd")) if c is not None]
    return {
        "input_tokens": previous["input_tokens"] + current["input_tokens"],
        "output_tokens": previous["output_tokens"] + current["output_tokens"],
        "total_tokens": previous["total_tokens"] + current["total_tokens"],
        "cost_usd": round(sum(costs), 6) if costs else None,
        "unpriced_models": sorted(
            set(previous.get("unpriced_models", [])) | set(current.get("unpriced_models", []))
        ),
    }
