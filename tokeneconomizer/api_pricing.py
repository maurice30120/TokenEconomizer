"""Sourced API reference estimates, separate from vendor-reported dollar charges.

Rates are USD per million tokens, Mistral's global Standard tier. An estimate is
not an invoice: subscriptions, regional inference and other providers can differ.
"""
import math

SOURCE = "https://docs.mistral.ai/inference/pricing"
VERIFIED_ON = "2026-12-06"
MISTRAL_RATES = {
    "deepseek-v4-1-flash-1017": {"input": 0.30, "cache_read": 0.007, "output": 1.20},
}


def estimate(usage, model):
    """An auditable reference estimate, or None without a complete priced breakdown.

    Input is already normalized to fresh tokens. Never infer prices for an alias,
    a missing model, or cache writes (not covered by this published tariff).
    """
    rates = MISTRAL_RATES.get(model)
    if rates is None or usage.get("usage_status", "complete") != "complete":
        return None
    keys = ("input_tokens", "cache_read_input_tokens", "output_tokens")
    values = [usage.get(k) for k in keys]
    if any(type(v) is not int or v < 0 for v in values):
        return None
    if usage.get("cache_creation_input_tokens") != 0:
        return None
    cost = sum(n * rates[k] for n, k in zip(values, ("input", "cache_read", "output"))) / 1e6
    if not math.isfinite(cost):
        return None
    return {"usd": cost, "basis": "mistral_standard_api_reference", "model": model,
            "rates_per_million": dict(rates), "source": SOURCE, "verified_on": VERIFIED_ON}


def summarize(records):
    """Known session subtotal and coverage; overhead is deliberately not included."""
    records = list(records)
    known = []
    for row in records:
        value = row.get("api_cost_estimate")
        usd = value.get("usd") if isinstance(value, dict) else None
        if type(usd) in (int, float) and math.isfinite(usd) and usd >= 0:
            known.append(usd)
    return {"estimated_cost_usd": sum(known) if known else None,
            "estimated_sessions": len(known), "unestimated_sessions": len(records) - len(known),
            "cost_estimate_complete": bool(records) and len(known) == len(records),
            "cost_estimate_scope": "sessions_excluding_plugin_overhead"}
