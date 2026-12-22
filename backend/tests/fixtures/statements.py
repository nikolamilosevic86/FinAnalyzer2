"""Statement fixtures for the Quality pillar tests (P2.3).

``make_statements`` builds a statement-row dict in the shape the EDGAR
sync produces (one row per concept/period), with only the fields the
caller provides — so "missing field" paths are exercisable.
"""

from __future__ import annotations

from typing import Any

# Concept name → (current period value key, prior period value key).
_CONCEPTS = {
    "net_income": "NetIncomeLoss",
    "total_assets": "Assets",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "long_term_debt": "LongTermDebtNoncurrent",
    "current_assets": "AssetsCurrent",
    "current_liabilities": "LiabilitiesCurrent",
    "shares_outstanding": "CommonStockSharesOutstanding",
    "revenue": "Revenues",
    "gross_profit": "GrossProfit",
}


def make_statements(**values: Any) -> dict[str, Any]:
    """Build a statement payload with current + prior period values.

    Args:
        **values: Keyword arguments matching the keys in ``_CONCEPTS``;
            a ``prior_`` prefix denotes the prior-year value.

    Returns:
        A dict mapping concept names to ``{"current": v, "prior": pv}``
        payloads (only for the provided fields).
    """
    payload: dict[str, Any] = {}
    for key, concept in _CONCEPTS.items():
        current = values.get(key)
        prior = values.get(f"prior_{key}")
        if current is None and prior is None:
            continue
        payload[concept] = {"current": current, "prior": prior}
    return payload
